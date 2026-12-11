"""
Handlers for Phase 6: Integrasi E2E & Transceiver (TC-E2E-01 .. TC-E2E-05).

Menguji pipeline penuh dari Subsistem Udara (mode ONLINE) hingga Subsistem Darat
melalui link transceiver SIYI (Serial UART) maupun SDR (sdr-mdi / USRP B210).
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any, Optional

from ..core.models import CheckMetric, ConnectionConfig, HandlerOutcome
from .base import BaseTestHandler, HandlerContext, register_handler


def parse_uhd_devices_output(output: str) -> tuple[bool, str]:
    """Parse output uhd_find_devices / hackrf_info secara akurat (hindari false-pass 'Found' di 'No UHD Devices Found')."""
    txt = (output or "").strip()
    low = txt.lower()
    if not txt or "no uhd devices found" in low or "no hackrf boards found" in low:
        return False, "Tidak ada perangkat USRP/SDR terdeteksi"

    has_device = ("serial:" in low) or ("type:" in low) or ("found hackrf" in low)
    if not has_device:
        return False, f"Output tidak menunjukkan device SDR: {txt[:120]}"

    m_type = re.search(r"type:\s*([^\r\n]+)", txt, re.IGNORECASE)
    m_ser = re.search(r"serial:\s*([^\r\n]+)", txt, re.IGNORECASE)
    dev_type = m_type.group(1).strip() if m_type else "USRP/SDR"
    dev_ser = m_ser.group(1).strip() if m_ser else "-"
    return True, f"{dev_type} (serial={dev_ser})"


def _probe_ground_sdr(log_cb) -> tuple[bool, str]:
    """Jalankan uhd_find_devices.exe di Darat memakai environment Radioconda untuk verifikasi USRP B210."""
    from darat.ui.services.sdr_bridge import SdrBridge

    g_py = SdrBridge._detect_radioconda_python()
    exe_path: Optional[str] = None
    env = os.environ.copy()

    if g_py:
        rc_root = os.path.dirname(os.path.abspath(g_py))
        lib_bin = os.path.join(rc_root, "Library", "bin")
        mingw_bin = os.path.join(rc_root, "Library", "mingw-w64", "bin")
        scripts_dir = os.path.join(rc_root, "Scripts")
        env["PATH"] = f"{rc_root};{lib_bin};{mingw_bin};{scripts_dir};" + env.get("PATH", "")
        cand = os.path.join(lib_bin, "uhd_find_devices.exe" if os.name == "nt" else "uhd_find_devices")
        if os.path.isfile(cand):
            exe_path = cand

    if not exe_path:
        exe_path = shutil.which("uhd_find_devices", path=env.get("PATH"))

    if not exe_path:
        return False, "uhd_find_devices tidak ditemukan di Radioconda/PATH"

    try:
        proc = subprocess.run(
            [exe_path],
            capture_output=True,
            text=True,
            timeout=10.0,
            env=env,
        )
        combined = f"{proc.stdout or ''}\n{proc.stderr or ''}".strip()
        if log_cb and combined:
            log_cb(f"[Ground UHD] {combined}")
        return parse_uhd_devices_output(combined)
    except Exception as exc:
        return False, f"Gagal menjalankan uhd_find_devices: {exc}"


def _probe_ground_siyi(cfg: ConnectionConfig) -> tuple[bool, str]:
    """Periksa ketersediaan port serial SIYI di sisi Darat (tanpa Bluetooth)."""
    try:
        import serial.tools.list_ports
        from darat.io.serial_manager import is_bluetooth_port, is_usb_port
    except Exception as exc:
        return False, f"Import darat serial gagal: {exc}"

    ports = [p for p in serial.tools.list_ports.comports() if not is_bluetooth_port(p)]
    if cfg.ground_serial_port:
        matched = [p for p in ports if p.device.upper() == cfg.ground_serial_port.upper()]
        if matched:
            return True, f"{matched[0].device} ({matched[0].description})"
        return False, f"Port {cfg.ground_serial_port} tidak ditemukan (tersedia: {[p.device for p in ports]})"

    usb_ports = [p for p in ports if is_usb_port(p)]
    if usb_ports:
        return True, f"Auto-detect: {usb_ports[0].device} ({usb_ports[0].description})"
    return False, "Tidak ada USB serial port non-Bluetooth di Darat"


def _open_siyi_ground(cfg: ConnectionConfig, log_cb) -> tuple[Any, str]:
    """Buka koneksi SerialManager di Darat untuk link SIYI."""
    from darat.io.serial_manager import SerialManager

    sm = SerialManager(baud_rate=int(cfg.ground_baudrate))
    sm.on_connection_status = lambda m: log_cb(f"[Ground Serial] {m}")
    if cfg.ground_serial_port:
        ok = sm.connect_to_port(cfg.ground_serial_port)
        port_label = cfg.ground_serial_port
    else:
        ok = sm.detect_and_connect()
        port_label = sm.serial_port.port if sm.serial_port else "auto"
    if not ok:
        raise RuntimeError(f"Gagal membuka port serial SIYI Darat ({port_label})")
    return sm, port_label


def _send_siyi_and_wait(sm: Any, cmd: str, match_tokens: tuple[str, ...], timeout: float = 6.0) -> tuple[bool, str]:
    """Kirim command teks lewat SIYI SerialManager dan tunggu balasan dengan threading.Event."""
    ev = threading.Event()
    matched_line = ""
    prev_cb = sm.on_message_received

    def _on_msg(msg: str) -> None:
        nonlocal matched_line
        if prev_cb:
            prev_cb(msg)
        up = str(msg).upper()
        if any(tok.upper() in up for tok in match_tokens):
            matched_line = str(msg).strip()
            ev.set()

    sm.on_message_received = _on_msg
    try:
        if not sm.send_command(cmd):
            return False, f"Gagal mengirim {cmd}"
        ev.wait(timeout=timeout)
        return ev.is_set(), matched_line
    finally:
        sm.on_message_received = prev_cb


def _capture_e2e_tdoa_via_siyi(ctx: HandlerContext, duration_sec: int) -> tuple[list[str], list[dict[str, Any]]]:
    """Jalankan 1 sesi ONLINE via SIYI (START_REC -> tunggu -> STOP_REC) & tangkap JSON di Darat."""
    from darat.core.file_transfer import FileTransferManager
    from darat.io.json_receiver import JsonReceiver

    sm, _ = _open_siyi_ground(ctx.transport.config, ctx.log)
    saved_paths: list[str] = []
    rx_event = threading.Event()

    with tempfile.TemporaryDirectory(prefix="mdi_e2e_") as tmp_dir:
        ftm = FileTransferManager(lambda m: ctx.log(f"[FTM] {m}"), save_directory=tmp_dir)
        sm.on_data_received = ftm.handle_received_data
        rx = JsonReceiver(sm, ftm, lambda m: ctx.log(f"[JsonRx] {m}"), save_directory=tmp_dir)

        def _on_saved(path: str) -> None:
            saved_paths.append(path)
            rx_event.set()

        rx_thread = threading.Thread(
            target=rx.receive_json,
            kwargs={"on_saved": _on_saved, "continuous": True},
            daemon=True,
        )
        rx_thread.start()
        try:
            ok_s, resp_s = _send_siyi_and_wait(sm, "START_REC", ("OK:", "RECORDING"), timeout=6.0)
            ctx.log(f"[E2E] START_REC -> ok={ok_s} ({resp_s})")
            if not ok_s:
                raise RuntimeError(f"START_REC via SIYI gagal: {resp_s or 'timeout'}")

            time.sleep(float(duration_sec))

            ok_p, resp_p = _send_siyi_and_wait(sm, "STOP_REC", ("OK:", "IDLE", "STOPPED"), timeout=10.0)
            ctx.log(f"[E2E] STOP_REC -> ok={ok_p} ({resp_p})")

            # Tunggu paket JSON [START]..[END] selesai diterima di Darat
            rx_event.wait(timeout=12.0)
            time.sleep(0.5)

            payloads: list[dict[str, Any]] = []
            for p in saved_paths:
                if os.path.exists(p):
                    with open(p, encoding="utf-8") as f:
                        payloads.append(json.load(f))
            return list(saved_paths), payloads
        finally:
            rx.stop_continuous()
            rx_thread.join(timeout=3.0)
            sm.disconnect()


def _capture_e2e_tdoa_via_sdr(ctx: HandlerContext, duration_sec: int) -> tuple[list[str], list[dict[str, Any]]]:
    """Jalankan 1 sesi SDR via SdrBridge & tangkap JSON di Darat."""
    from PySide6.QtCore import Qt
    from darat.ui.services.sdr_bridge import SdrBridge

    bridge = SdrBridge()
    saved_paths: list[str] = []
    rx_event = threading.Event()
    bridge.message_received.connect(lambda m: ctx.log(f"[SDR] {m}"), Qt.ConnectionType.DirectConnection)

    def _on_json(path: str) -> None:
        saved_paths.append(path)
        rx_event.set()

    bridge.json_saved.connect(_on_json, Qt.ConnectionType.DirectConnection)
    ok_conn, port_name = bridge.connect_auto()
    if not ok_conn:
        raise RuntimeError("Gagal terhubung ke SDR Ground daemon (SdrBridge)")
    ctx.log(f"[SDR] Terhubung ke {port_name}")

    try:
        bridge.send_command("START_REC")
        _wait_rest_recording(ctx, True, timeout=8.0)
        time.sleep(float(duration_sec))
        bridge.send_command("STOP_REC")
        rx_event.wait(timeout=20.0)
        time.sleep(0.5)
        payloads: list[dict[str, Any]] = []
        for p in saved_paths:
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    payloads.append(json.load(f))
        return list(saved_paths), payloads
    finally:
        bridge.disconnect()


def _ensure_air_operation_mode(ctx: HandlerContext, target_mode: str) -> None:
    """Pastikan service utama & SDR (bila mode SDR) aktif dengan operation_mode yang diminta."""
    code, body = ctx.transport.rest_request("GET", "/system/status", timeout=5.0)
    cur_mode = ((body.get("data") or {}).get("operation_mode") if isinstance(body, dict) else None)
    if not (code == 200 and str(cur_mode).upper() == target_mode.upper()):
        ctx.log(f"[E2E] Mengubah operation_mode {cur_mode} -> {target_mode} & restart {ctx.transport.config.systemd_service}...")
        p_code, p_body = ctx.transport.rest_request("PATCH", "/config", json_body={"operation_mode": target_mode}, timeout=5.0)
        if p_code != 200:
            raise RuntimeError(f"Gagal PATCH operation_mode={target_mode}: HTTP {p_code} {p_body}")
        ctx.transport.set_service_running(False, log_cb=ctx.log)
        ctx.transport.set_service_running(True, log_cb=ctx.log)

    sdr_svc = (ctx.transport.config.sdr_systemd_service or "").strip()
    if target_mode.upper() == "SDR" and sdr_svc:
        if not ctx.transport.is_service_active(service_name=sdr_svc):
            ctx.transport.set_service_running(True, log_cb=ctx.log, service_name=sdr_svc, wait_rest=False)


def _wait_rest_recording(ctx: HandlerContext, expected: bool, timeout: float = 10.0) -> bool:
    """Poll GET /system/status hingga is_recording == expected atau timeout."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        ctx.transport.check_abort()
        code, body = ctx.transport.rest_request("GET", "/system/status", timeout=3.0)
        if code == 200 and isinstance(body, dict):
            is_rec = bool((body.get("data") or {}).get("is_recording", False))
            if is_rec is expected:
                return True
        time.sleep(0.5)
    return False


@register_handler("TC-E2E-01")
class TcE2e01Handler(BaseTestHandler):
    ui_mode = "auto"
    service_mode = "any"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        link_type = ctx.transport.config.link_type.upper()
        ctx.progress(f"Memeriksa perangkat transceiver {link_type} di sisi Udara & Darat...")

        ok, msg = ctx.transport.connect_ssh()
        if not ok:
            return HandlerOutcome(suggested_status="BLOCKED", actual_summary=msg)

        if link_type == "SDR":
            sdr_svc = (ctx.transport.config.sdr_systemd_service or "").strip()
            if sdr_svc:
                with ctx.transport.ensure_service_mode("stopped", log_cb=ctx.log, service_name=sdr_svc, wait_rest=False):
                    air_res = ctx.transport.run_ssh(
                        "uhd_find_devices 2>&1 || hackrf_info 2>&1 || true",
                        timeout=10.0,
                        log_cb=ctx.log,
                    )
            else:
                air_res = ctx.transport.run_ssh(
                    "uhd_find_devices 2>&1 || hackrf_info 2>&1 || true",
                    timeout=10.0,
                    log_cb=ctx.log,
                )
            air_ok, air_disp = parse_uhd_devices_output(air_res.combined)
            gnd_ok, gnd_disp = _probe_ground_sdr(ctx.log)
        else:
            air_res = ctx.transport.run_ssh(
                "ls -1 /dev/ttyUSB* /dev/ttyACM* /dev/ttyAMA* 2>/dev/null || true",
                timeout=6.0,
                log_cb=ctx.log,
            )
            air_ports = [ln.strip() for ln in air_res.stdout.splitlines() if ln.strip()]
            air_ok = len(air_ports) > 0
            air_disp = ", ".join(air_ports) if air_ok else "Tidak ada port serial"

            gnd_ok, gnd_disp = _probe_ground_siyi(ctx.transport.config)

        passed = air_ok and gnd_ok
        summary = f"Link={link_type} | Udara={air_disp} | Darat={gnd_disp}"
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=[
                CheckMetric(f"Transceiver Udara ({link_type})", air_disp, passed=air_ok),
                CheckMetric(f"Transceiver Darat ({link_type})", gnd_disp, passed=gnd_ok),
            ],
        )


@register_handler("TC-E2E-02")
class TcE2e02Handler(BaseTestHandler):
    ui_mode = "auto"
    service_mode = "running"
    needs_config_backup = True

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        link_type = ctx.transport.config.link_type.upper()
        target_mode = "SDR" if link_type == "SDR" else "ONLINE"
        ctx.progress(f"Mengaktifkan mode {target_mode} & menguji STATUS -> START_REC -> STATUS -> STOP_REC via {link_type}...")
        _ensure_air_operation_mode(ctx, target_mode)

        if link_type == "SDR":
            from PySide6.QtCore import Qt
            from darat.ui.services.sdr_bridge import SdrBridge

            bridge = SdrBridge()
            bridge.message_received.connect(lambda m: ctx.log(f"[SDR] {m}"), Qt.ConnectionType.DirectConnection)
            ok_conn, port_name = bridge.connect_auto()
            if not ok_conn:
                return HandlerOutcome(
                    suggested_status="FAIL",
                    actual_summary="Gagal terhubung ke SDR Ground daemon (SdrBridge).",
                    metrics=[CheckMetric("Koneksi SdrBridge", "Gagal", passed=False)],
                )
            try:
                idle_init = _wait_rest_recording(ctx, False, timeout=4.0)
                ok1 = bridge.send_command("STATUS")
                ok2 = bridge.send_command("START_REC")
                rec_active = _wait_rest_recording(ctx, True, timeout=10.0)
                ok3 = bridge.send_command("STATUS")
                ok4 = bridge.send_command("STOP_REC")
                idle_after = _wait_rest_recording(ctx, False, timeout=12.0)
            finally:
                bridge.disconnect()

            passed = idle_init and ok1 and ok2 and rec_active and ok3 and ok4 and idle_after
            summary = (
                f"SDR ({port_name}): IDLE_init={idle_init}, START_RF={ok2}->REC={rec_active}, "
                f"STOP_RF={ok4}->IDLE={idle_after}"
            )
            return HandlerOutcome(
                suggested_status="PASS" if passed else "FAIL",
                actual_summary=summary,
                metrics=[
                    CheckMetric("Status Awal & STATUS RF", f"IDLE={idle_init}, tx={ok1}", passed=idle_init and ok1),
                    CheckMetric("START_REC via SDR -> RECORDING", f"tx={ok2}, raspi_rec={rec_active}", passed=ok2 and rec_active),
                    CheckMetric("STOP_REC via SDR -> IDLE", f"tx={ok4}, raspi_idle={idle_after}", passed=ok3 and ok4 and idle_after),
                ],
            )

        sm, port_lbl = _open_siyi_ground(ctx.transport.config, ctx.log)
        try:
            ok1, r1 = _send_siyi_and_wait(sm, "STATUS", ("IDLE", "STATUS", "OK:"), timeout=6.0)
            ok2, r2 = _send_siyi_and_wait(sm, "START_REC", ("OK:", "RECORDING"), timeout=6.0)
            time.sleep(1.5)
            ok3, r3 = _send_siyi_and_wait(sm, "STATUS", ("RECORDING",), timeout=6.0)
            ok4, r4 = _send_siyi_and_wait(sm, "STOP_REC", ("OK:", "IDLE", "STOPPED"), timeout=10.0)
        finally:
            sm.disconnect()

        passed = ok1 and ok2 and ok3 and ok4
        summary = f"SIYI ({port_lbl}): STATUS1={ok1}, START={ok2}, STATUS2={ok3}, STOP={ok4}"
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=[
                CheckMetric("STATUS Awal (IDLE)", r1 or "Timeout", passed=ok1),
                CheckMetric("START_REC via SIYI", r2 or "Timeout", passed=ok2),
                CheckMetric("STATUS Saat Rekam", r3 or "Timeout", passed=ok3),
                CheckMetric("STOP_REC via SIYI", r4 or "Timeout", passed=ok4),
            ],
        )


@register_handler("TC-E2E-03")
class TcE2e03Handler(BaseTestHandler):
    ui_mode = "semi_acoustic"
    service_mode = "running"
    needs_config_backup = True
    record_duration_sec = 8
    prompt_banner = "BERIKAN 2 TEPUKAN TAJAM DEKAT MIC0 UNTUK MENGUJI TRANSMISI TDOA UDARA -> DARAT!"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        link_type = ctx.transport.config.link_type.upper()
        target_mode = "SDR" if link_type == "SDR" else "ONLINE"
        ctx.progress(f"Mengaktifkan mode {target_mode} & menangkap paket TDOA via {link_type}...")
        _ensure_air_operation_mode(ctx, target_mode)

        if link_type == "SDR":
            paths, payloads = _capture_e2e_tdoa_via_sdr(ctx, self.record_duration_sec)
        else:
            paths, payloads = _capture_e2e_tdoa_via_siyi(ctx, self.record_duration_sec)

        events = [ev for pl in payloads for ev in pl.get("events", [])]
        pairs_ok = bool(events) and all(len(ev.get("tdoa", {})) == 15 for ev in events)
        no_nan = bool(events) and all(
            isinstance(v, (int, float)) and math.isfinite(float(v))
            for ev in events
            for v in ev.get("tdoa", {}).values()
        )
        passed = len(payloads) >= 1 and len(events) >= 1 and pairs_ok and no_nan
        summary = f"Link={link_type} | Files={len(paths)}, Events={len(events)}, 15_pairs={pairs_ok}, finite={no_nan}"
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=[
                CheckMetric("Paket JSON Diterima Darat", f"{len(payloads)} file", passed=len(payloads) >= 1),
                CheckMetric("Event & 15 Pasang TDOA", f"{len(events)} event (15ch={pairs_ok})", passed=len(events) >= 1 and pairs_ok),
                CheckMetric("Integritas Angka (Non-NaN)", "Valid" if no_nan else "Ada NaN/Inf", passed=no_nan),
            ],
        )


@register_handler("TC-E2E-04")
class TcE2e04Handler(BaseTestHandler):
    ui_mode = "semi_acoustic"
    service_mode = "running"
    needs_config_backup = True
    record_duration_sec = 8
    prompt_banner = "BERIKAN 2 TEPUKAN TAJAM UNTUK MENGUJI FULL PIPELINE HINGGA LOKALISASI 3D/2D DI DARAT!"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        from darat.core.config import MIC_POSITIONS
        from darat.localization.process_json_tdoa import process_event_tdoa

        link_type = ctx.transport.config.link_type.upper()
        target_mode = "SDR" if link_type == "SDR" else "ONLINE"
        ctx.progress(f"Menjalankan Full E2E ({link_type}, mode={target_mode}) & memproses lokalisasi di Darat...")
        _ensure_air_operation_mode(ctx, target_mode)

        if link_type == "SDR":
            _, payloads = _capture_e2e_tdoa_via_sdr(ctx, self.record_duration_sec)
        else:
            _, payloads = _capture_e2e_tdoa_via_siyi(ctx, self.record_duration_sec)

        events = [ev for pl in payloads for ev in pl.get("events", [])]
        if not events:
            return HandlerOutcome(
                suggested_status="FAIL",
                actual_summary="0 event diterima di Darat melalui transceiver.",
                metrics=[CheckMetric("Event Diterima Darat", "0 event", passed=False)],
            )

        solved_coords: list[list[float]] = []
        for ev in events:
            res_pos, _csize, _msgs = process_event_tdoa(ev, MIC_POSITIONS)
            if res_pos is not None and len(res_pos) >= 2 and all(math.isfinite(float(v)) for v in res_pos):
                solved_coords.append([round(float(v), 3) for v in res_pos])

        passed = len(solved_coords) >= 1
        summary = f"Events={len(events)} -> Terlokalisasi={len(solved_coords)} (contoh={solved_coords[0] if solved_coords else 'None'})"
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=[
                CheckMetric("Event TDOA Diterima", f"{len(events)} event", passed=True),
                CheckMetric("Output Lokalisasi Valid", f"{len(solved_coords)} titik", passed=passed),
            ],
        )


@register_handler("TC-E2E-05")
class TcE2e05Handler(BaseTestHandler):
    ui_mode = "auto"
    service_mode = "running"
    needs_config_backup = True

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        link_type = ctx.transport.config.link_type.upper()
        target_mode = "SDR" if link_type == "SDR" else "ONLINE"
        svc = ctx.transport.config.systemd_service
        ctx.progress(f"Mengaktifkan mode {target_mode} & menguji command RESTART via {link_type}...")
        _ensure_air_operation_mode(ctx, target_mode)

        pid_before = ctx.transport.run_ssh(
            f"systemctl show -p MainPID --value {svc} 2>/dev/null || echo 0",
            timeout=6.0,
        ).stdout.strip()

        tx_ok = False
        tx_note = ""
        if link_type == "SDR":
            from PySide6.QtCore import Qt
            from darat.ui.services.sdr_bridge import SdrBridge

            bridge = SdrBridge()
            bridge.message_received.connect(lambda m: ctx.log(f"[SDR] {m}"), Qt.ConnectionType.DirectConnection)
            ok_conn, _ = bridge.connect_auto()
            if not ok_conn:
                return HandlerOutcome(
                    suggested_status="FAIL",
                    actual_summary="Gagal terhubung ke SDR Ground daemon (SdrBridge).",
                    metrics=[CheckMetric("Koneksi SdrBridge", "Gagal", passed=False)],
                )
            try:
                tx_ok = bridge.send_command("RESTART")
                tx_note = "Sent RESTART via SdrBridge" if tx_ok else "RESTART belum didukung over RF SDR"
            finally:
                bridge.disconnect()
        else:
            sm, port_lbl = _open_siyi_ground(ctx.transport.config, ctx.log)
            try:
                tx_ok, resp = _send_siyi_and_wait(sm, "RESTART", ("OK:", "RESTART"), timeout=6.0)
                tx_note = resp or f"SIYI {port_lbl} timeout"
            finally:
                sm.disconnect()

        restarted_ok = False
        idle_after = False
        pid_after = pid_before
        if tx_ok:
            deadline = time.monotonic() + 25.0
            while time.monotonic() < deadline:
                ctx.transport.check_abort()
                pid_now = ctx.transport.run_ssh(
                    f"systemctl show -p MainPID --value {svc} 2>/dev/null || echo 0",
                    timeout=5.0,
                ).stdout.strip()
                if pid_now not in ("", "0", pid_before):
                    pid_after = pid_now
                    restarted_ok = True
                    break
                time.sleep(1.0)
            idle_after = _wait_rest_recording(ctx, False, timeout=12.0)

        passed = tx_ok and restarted_ok and idle_after
        summary = f"Link={link_type} | TX_RESTART={tx_ok} ({tx_note}) | PID {pid_before}->{pid_after} | IDLE={idle_after}"
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=[
                CheckMetric(f"Kirim RESTART via {link_type}", tx_note, passed=tx_ok),
                CheckMetric("Service Restart (PID Baru)", f"{pid_before} -> {pid_after}", passed=restarted_ok),
                CheckMetric("REST /system/status IDLE", "OK" if idle_after else "Belum/Gagal", passed=idle_after),
            ],
        )
