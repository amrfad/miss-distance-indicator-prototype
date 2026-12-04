"""
Handlers for Phase 6: Integrasi E2E & Transceiver (TC-E2E-01 .. TC-E2E-05).

Menguji pipeline penuh dari Subsistem Udara (mode ONLINE) hingga Subsistem Darat
melalui link transceiver SIYI (Serial UART) maupun SDR (sdr-mdi / USRP B210).
"""

from __future__ import annotations

import json
import math
import os
import tempfile
import threading
import time
from typing import Any, Optional

from ..core.models import CheckMetric, ConnectionConfig, HandlerOutcome
from .base import BaseTestHandler, HandlerContext, register_handler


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
    """Jalankan 1 sesi ONLINE via SdrBridge & tangkap JSON di Darat."""
    from darat.ui.services.sdr_bridge import SdrBridge

    bridge = SdrBridge()
    saved_paths: list[str] = []
    rx_event = threading.Event()
    bridge.message_received.connect(lambda m: ctx.log(f"[SDR] {m}"))

    def _on_json(path: str) -> None:
        saved_paths.append(path)
        rx_event.set()

    bridge.json_saved.connect(_on_json)
    ok_conn, port_name = bridge.connect_auto()
    if not ok_conn:
        raise RuntimeError("Gagal terhubung ke SDR Ground daemon (SdrBridge)")
    ctx.log(f"[SDR] Terhubung ke {port_name}")

    try:
        bridge.send_command("START_REC")
        time.sleep(float(duration_sec))
        bridge.send_command("STOP_REC")
        rx_event.wait(timeout=15.0)
        time.sleep(0.5)
        payloads: list[dict[str, Any]] = []
        for p in saved_paths:
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    payloads.append(json.load(f))
        return list(saved_paths), payloads
    finally:
        bridge.disconnect()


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
            air_res = ctx.transport.run_ssh(
                "uhd_find_devices 2>&1 || hackrf_info 2>&1 || true",
                timeout=10.0,
                log_cb=ctx.log,
            )
            air_ok = ("serial" in air_res.stdout.lower()) or ("found" in air_res.stdout.lower())
            air_disp = "USRP/SDR terdeteksi" if air_ok else "Tidak ditemukan"

            from darat.ui.services.sdr_bridge import SdrBridge
            g_py = SdrBridge._detect_radioconda_python()
            gnd_ok = g_py is not None
            gnd_disp = f"Radioconda OK ({os.path.basename(g_py)})" if g_py else "Radioconda/SDR env tidak ditemukan"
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
        ctx.progress(f"Mengaktifkan mode ONLINE & menguji STATUS -> START_REC -> STATUS -> STOP_REC via {link_type}...")
        ctx.transport.rest_request("PATCH", "/config", json_body={"operation_mode": "ONLINE"}, timeout=5.0)

        if link_type == "SDR":
            return HandlerOutcome(
                suggested_status="SKIPPED",
                actual_summary="Gunakan TC-E2E-03 untuk verifikasi command cycle penuh pada mode SDR.",
                metrics=[CheckMetric("Remote Command SDR", "Dialihkan ke TC-E2E-03", passed=None)],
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
        ctx.progress(f"Mengaktifkan mode ONLINE & menangkap paket TDOA via {link_type}...")
        ctx.transport.rest_request("PATCH", "/config", json_body={"operation_mode": "ONLINE"}, timeout=5.0)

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
        ctx.progress(f"Menjalankan Full E2E ({link_type}) & memproses lokalisasi di Darat...")
        ctx.transport.rest_request("PATCH", "/config", json_body={"operation_mode": "ONLINE"}, timeout=5.0)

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
    ui_mode = "manual_generic"
    service_mode = "any"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        return HandlerOutcome(
            suggested_status="NOT RUN",
            actual_summary="",
            raw_log=(
                "Manual E2E Resilience Test:\n"
                "1. Jalankan perekaman ONLINE.\n"
                "2. Cabut/matikan transceiver sisi Darat sementara 5 detik.\n"
                "3. Sambungkan kembali dan pastikan Udara tetap responsif terhadap perintah STATUS/STOP_REC."
            ),
        )
