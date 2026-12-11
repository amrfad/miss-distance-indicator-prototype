"""
Automated Handlers for Category 1: Hardware & OS (TC-HW-01 .. TC-HW-04).
"""

from __future__ import annotations

from collections import Counter
import re
from typing import Optional

from ..core.models import CheckMetric, HandlerOutcome
from .base import BaseTestHandler, HandlerContext, register_handler


def parse_throttled_flags(raw_str: str) -> Optional[int]:
    """Parse output 'throttled=0x50000' dari vcgencmd get_throttled menjadi integer."""
    if not raw_str:
        return None
    m = re.search(r"0x([0-9a-fA-F]+)", raw_str.strip())
    if not m:
        return None
    return int(m.group(1), 16)


def evaluate_throttled_delta(before_raw: str, after_raw: str) -> tuple[bool, bool, str]:
    """
    Evaluasi status undervoltage/throttling tanpa false-fail akibat sticky bit boot lama.

    Returns:
        (active_ok, delta_ok, detail_text)
    """
    b_val = parse_throttled_flags(before_raw)
    a_val = parse_throttled_flags(after_raw)
    if b_val is None or a_val is None:
        return False, False, f"Gagal parse vcgencmd (before={before_raw!r}, after={after_raw!r})"

    active_now = (a_val & 0xF) != 0
    new_bits = a_val & (~b_val)
    active_ok = not active_now
    delta_ok = new_bits == 0
    detail = (
        f"before=0x{b_val:x}, after=0x{a_val:x}, "
        f"active_bits=0x{a_val & 0xF:x}, new_bits=0x{new_bits:x}"
    )
    return active_ok, delta_ok, detail


def _detect_alsa_device_and_profile(ctx: HandlerContext) -> dict:
    """Helper remote untuk membaca config aktif + mendeteksi card Zoom H8/H6E di arecord -l."""
    code = r"""
import subprocess
from drone_system.core.config import DEVICE_PROFILES
from drone_system.core.config_manager import get_global_config_manager

cfg = get_global_config_manager().get_config()
cfg_dev = cfg.get("arecord_device", "hw:2,0")
profile_name = cfg.get("device_profile", "H8")
prof = DEVICE_PROFILES.get(profile_name, DEVICE_PROFILES["H8"])

lsusb_out = subprocess.run(["lsusb"], capture_output=True, text=True).stdout
arecord_out = subprocess.run(["arecord", "-l"], capture_output=True, text=True).stdout

detected_hw = None
for line in arecord_out.splitlines():
    low = line.lower()
    if "card " in low and ("h8" in low or "h6" in low or "zoom" in low):
        # contoh: card 2: H8 [ZOOM H8], device 0: USB Audio [USB Audio]
        import re
        m = re.search(r"card\s+(\d+):.*device\s+(\d+):", line)
        if m:
            detected_hw = f"hw:{m.group(1)},{m.group(2)}"
            break

print("MDI_JSON:" + json.dumps({
    "cfg_device": cfg_dev,
    "detected_hw": detected_hw,
    "profile_name": profile_name,
    "channels": prof["channels"],
    "format": prof["format"],
    "sample_rate": cfg.get("sample_rate", 48000),
    "lsusb": lsusb_out.strip(),
    "arecord_l": arecord_out.strip(),
}))
"""
    res = ctx.transport.run_remote_python(code, timeout=15.0, log_cb=ctx.log)
    if res.exit_code != 0:
        raise RuntimeError(f"Gagal membaca info perangkat dari Raspi:\n{res.combined}")
    return ctx.transport.extract_json_marker(res.stdout)


@register_handler("TC-HW-01")
class TcHw01Handler(BaseTestHandler):
    ui_mode = "auto"
    service_mode = "any"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        ctx.progress("Mengambil baseline dmesg & memeriksa lsusb, arecord -l, serta kecocokan arecord_device...")
        dmesg_cmd = "dmesg -T 2>/dev/null | grep -iE 'usb.*disconnect|reset high-speed usb|device descriptor read' || true"
        before_res = ctx.transport.run_ssh(dmesg_cmd, timeout=8.0)
        before_lines = [ln.strip() for ln in before_res.stdout.splitlines() if ln.strip()]

        info = _detect_alsa_device_and_profile(ctx)

        lsusb_txt = info["lsusb"]
        cfg_dev = info["cfg_device"]
        det_hw = info["detected_hw"]

        zoom_in_usb = any(k in lsusb_txt.lower() for k in ("zoom", "1686:"))
        zoom_in_alsa = det_hw is not None
        hw_matches_cfg = (det_hw == cfg_dev) if det_hw else False

        after_res = ctx.transport.run_ssh(dmesg_cmd, timeout=10.0, log_cb=ctx.log)
        after_lines = [ln.strip() for ln in after_res.stdout.splitlines() if ln.strip()]
        usb_err_lines = list((Counter(after_lines) - Counter(before_lines)).elements())
        no_new_usb_err = len(usb_err_lines) == 0

        metrics = [
            CheckMetric("USB Zoom Terdeteksi", "Ya" if zoom_in_usb else "Tidak", passed=zoom_in_usb),
            CheckMetric("ALSA Card/Device", det_hw or "Tidak ditemukan", passed=zoom_in_alsa),
            CheckMetric("Config arecord_device", f"{cfg_dev} ({'Cocok' if hw_matches_cfg else 'Berbeda'})", passed=hw_matches_cfg),
            CheckMetric("Log dmesg USB Baru Bersih", "Bersih" if no_new_usb_err else f"{len(usb_err_lines)} baru", passed=no_new_usb_err),
        ]

        passed = zoom_in_usb and zoom_in_alsa and hw_matches_cfg and no_new_usb_err
        if before_lines and no_new_usb_err:
            ctx.log(f"[TC-HW-01] Catatan: terdapat {len(before_lines)} warning dmesg historis sebelum tes (diabaikan).")
        if usb_err_lines:
            ctx.log("[TC-HW-01] dmesg USB warnings BARU selama tes:\n" + "\n".join(usb_err_lines[:10]))
        summary = (
            f"lsusb={'OK' if zoom_in_usb else 'MISS'}, ALSA={det_hw or 'NONE'}, "
            f"config={cfg_dev} ({'cocok' if hw_matches_cfg else 'MISMATCH'}), "
            f"dmesg_new_warn={len(usb_err_lines)} (hist={len(before_lines)})"
        )
        ctx.log(f"[TC-HW-01] {summary}")
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=metrics,
        )


@register_handler("TC-HW-02")
class TcHw02Handler(BaseTestHandler):
    ui_mode = "auto"
    service_mode = "stopped"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        ctx.progress("Mengecek proses arecord aktif & dump hw-params ALSA...")
        pgrep_res = ctx.transport.run_ssh("pgrep -a arecord || true", timeout=6.0, log_cb=ctx.log)
        no_busy_proc = len(pgrep_res.stdout.strip()) == 0

        info = _detect_alsa_device_and_profile(ctx)
        # Gunakan arecord_device dari config secara ketat agar bug config tidak tertutupi auto-detect
        dev = info["cfg_device"]
        exp_fmt = info["format"]
        exp_ch = str(info["channels"])
        exp_sr = str(info["sample_rate"])

        cmd = f"arecord -D {dev} --dump-hw-params -f {exp_fmt} -r {exp_sr} -c {exp_ch} -d 1 /dev/null"
        dump_res = ctx.transport.run_ssh(cmd, timeout=12.0, log_cb=ctx.log)
        combined = dump_res.combined

        not_busy_err = ("device or resource busy" not in combined.lower()) and ("no such file" not in combined.lower())
        fmt_ok = exp_fmt in combined
        ch_ok = bool(re.search(rf"CHANNELS:\s*(\[.*?\b{exp_ch}\b.*?\]|{exp_ch}\b)", combined))
        sr_ok = bool(re.search(rf"RATE:\s*(\[.*?\b{exp_sr}\b.*?\]|{exp_sr}\b)", combined))

        passed = no_busy_proc and not_busy_err and fmt_ok and ch_ok and sr_ok and (dump_res.exit_code == 0)
        summary = (
            f"Device={dev}, Profile={info['profile_name']} ({exp_fmt}/{exp_ch}ch/{exp_sr}Hz) -> "
            f"exit={dump_res.exit_code}, fmt={'OK' if fmt_ok else 'FAIL'}, "
            f"ch={'OK' if ch_ok else 'FAIL'}, rate={'OK' if sr_ok else 'FAIL'}"
        )
        metrics = [
            CheckMetric("pgrep arecord Kosong", "Kosong" if no_busy_proc else "Ada proses!", passed=no_busy_proc),
            CheckMetric("Format Didukung", exp_fmt, passed=fmt_ok),
            CheckMetric("Jumlah Channel", f"{exp_ch} ch", passed=ch_ok),
            CheckMetric("Sample Rate", f"{exp_sr} Hz", passed=sr_ok),
            CheckMetric("Bebas Device Busy", "OK" if not_busy_err else "Error Busy/Missing", passed=not_busy_err),
        ]
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=metrics,
        )


@register_handler("TC-HW-03")
class TcHw03Handler(BaseTestHandler):
    ui_mode = "auto"
    service_mode = "stopped"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        info = _detect_alsa_device_and_profile(ctx)
        dev = info["cfg_device"]
        fmt = info["format"]
        ch = info["channels"]
        sr = info["sample_rate"]

        ctx.progress("Mengecek vcgencmd get_throttled (idle)...")
        thr_before = ctx.transport.run_ssh("vcgencmd get_throttled", timeout=6.0, log_cb=ctx.log).stdout.strip()

        ctx.progress(f"Merekam beban penuh 10 detik pada {dev} ({ch}ch, {fmt}, {sr}Hz)...")
        rec_cmd = f"arecord -D {dev} -f {fmt} -r {sr} -c {ch} -d 10 /tmp/power_test.wav"
        try:
            rec_res = ctx.transport.run_ssh(rec_cmd, timeout=22.0, log_cb=ctx.log)

            ctx.progress("Mengecek ulang vcgencmd get_throttled & dmesg undervoltage...")
            thr_after = ctx.transport.run_ssh("vcgencmd get_throttled", timeout=6.0, log_cb=ctx.log).stdout.strip()
            dmesg_uv = ctx.transport.run_ssh(
                "dmesg 2>/dev/null | tail -n 100 | grep -i 'under-voltage' || true",
                timeout=6.0,
                log_cb=ctx.log,
            ).stdout.strip()
        finally:
            ctx.transport.run_ssh("rm -f /tmp/power_test.wav", timeout=5.0)

        rec_comb = rec_res.combined.lower()
        no_xrun = ("overrun" not in rec_comb) and ("underrun" not in rec_comb) and (rec_res.exit_code == 0)
        active_ok, delta_ok, thr_detail = evaluate_throttled_delta(thr_before, thr_after)
        uv_ok = len(dmesg_uv) == 0

        passed = active_ok and delta_ok and uv_ok and no_xrun
        summary = (
            f"{thr_detail}, 10s_rec={'OK' if no_xrun else 'ERR/XRUN'}, "
            f"dmesg_uv={'0' if uv_ok else 'DETECTED'}"
        )
        metrics = [
            CheckMetric("Throttled Aktif Saat Ini", thr_after or "N/A", passed=active_ok),
            CheckMetric("Delta Throttled Selama 10s", "Tidak ada bit baru" if delta_ok else thr_detail, passed=delta_ok),
            CheckMetric("Rekam 10s Bebas XRUN", "OK" if no_xrun else "Error/Overrun", passed=no_xrun),
            CheckMetric("dmesg Under-voltage", "Bersih" if uv_ok else "Terdeteksi!", passed=uv_ok),
        ]
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=metrics,
        )


@register_handler("TC-HW-04")
class TcHw04Handler(BaseTestHandler):
    ui_mode = "auto"
    service_mode = "any"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        ctx.progress("Memeriksa sisa storage, suhu CPU, dependensi Python, & izin tulis...")
        code = r"""
import importlib, os, shutil, subprocess, sys

stat = shutil.disk_usage(".")
free_gb = stat.free / (1024 ** 3)

temp_out = subprocess.run(["vcgencmd", "measure_temp"], capture_output=True, text=True).stdout.strip()
# format: temp=51.0'C
temp_c = None
if "=" in temp_out:
    try:
        temp_c = float(temp_out.split("=")[1].split("'")[0])
    except Exception:
        temp_c = None

arecord_path = shutil.which("arecord") or ""

required_mods = ("numpy", "scipy", "soundfile", "librosa", "noisereduce", "fastapi", "serial")
missing_mods = []
for mod in required_mods:
    try:
        importlib.import_module(mod)
    except Exception as exc:
        missing_mods.append(f"{mod} ({exc})")

deps_ok = len(missing_mods) == 0
deps_err = "; ".join(missing_mods)

write_ok = False
write_err = ""
try:
    os.makedirs("drone_recordings", exist_ok=True)
    probe_file = os.path.join("drone_recordings", ".mdi_write_probe")
    with open(probe_file, "w", encoding="utf-8") as f:
        f.write("ok")
    os.remove(probe_file)
    write_ok = True
except Exception as exc:
    write_err = str(exc)

print("MDI_JSON:" + json.dumps({
    "python_exe": sys.executable,
    "free_gb": round(free_gb, 2),
    "temp_raw": temp_out,
    "temp_c": temp_c,
    "arecord_path": arecord_path,
    "deps_ok": deps_ok,
    "deps_err": deps_err,
    "write_ok": write_ok,
    "write_err": write_err,
}))
"""
        res = ctx.transport.run_remote_python(code, timeout=15.0, log_cb=ctx.log)
        if res.exit_code != 0:
            ctx.log(f"[TC-HW-04 ERROR] {res.combined}")
            return HandlerOutcome(
                suggested_status="FAIL",
                actual_summary=f"Gagal eksekusi probe: {res.combined[:200]}",
                raw_log=res.combined,
            )

        data = ctx.transport.extract_json_marker(res.stdout)
        free_gb = float(data["free_gb"])
        temp_c = data["temp_c"]
        storage_ok = free_gb >= 2.0
        temp_ok = (temp_c is not None) and (temp_c < 65.0)
        bin_deps_ok = bool(data["arecord_path"]) and bool(data["deps_ok"])
        write_ok = bool(data["write_ok"])

        ctx.log(f"[TC-HW-04] python={data.get('python_exe', '?')}")
        ctx.log(f"[TC-HW-04] arecord={data['arecord_path'] or 'NOT FOUND'}")
        if not data["deps_ok"]:
            ctx.log(f"[TC-HW-04] Missing Python deps: {data['deps_err']}")
        if not write_ok:
            ctx.log(f"[TC-HW-04] Write probe error: {data['write_err']}")

        passed = storage_ok and temp_ok and bin_deps_ok and write_ok
        temp_disp = f"{temp_c:.1f}°C" if temp_c is not None else (data["temp_raw"] or "N/A")
        summary = (
            f"Free={free_gb:.2f} GB, Temp={temp_disp}, "
            f"arecord={'OK' if data['arecord_path'] else 'MISS'}, "
            f"deps={'DEPS_OK' if data['deps_ok'] else data['deps_err']}, "
            f"write={'OK' if write_ok else data['write_err']}"
        )
        ctx.log(f"[TC-HW-04] {summary}")
        deps_val = "DEPS_OK (7/7)" if bin_deps_ok else (data["deps_err"] or "arecord missing")
        metrics = [
            CheckMetric("Sisa Storage (>= 2 GB)", f"{free_gb:.2f} GB", passed=storage_ok),
            CheckMetric("Suhu CPU Idle (< 65°C)", temp_disp, passed=temp_ok),
            CheckMetric("arecord & 7 Python Deps", deps_val[:60], passed=bin_deps_ok),
            CheckMetric("Izin Tulis drone_recordings/", "OK" if write_ok else "Gagal", passed=write_ok),
        ]
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=metrics,
        )


@register_handler("TC-HW-05")
class TcHw05Handler(BaseTestHandler):
    ui_mode = "auto"
    service_mode = "running"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        ctx.progress("Memanggil POST /diagnostics/run pada REST API port 5000...")
        code, body = ctx.transport.rest_request("POST", "/diagnostics/run", timeout=15.0)
        if code == 404:
            msg = "Endpoint POST /diagnostics/run belum tersedia di service Raspi aktif (HTTP 404)."
            ctx.log(f"[TC-HW-05] {msg}")
            return HandlerOutcome(
                suggested_status="SKIPPED",
                actual_summary=msg,
                metrics=[CheckMetric("POST /diagnostics/run", "404 Not Found (SKIPPED)", passed=None)],
            )

        if code != 200 or not isinstance(body, dict) or not body.get("success"):
            msg = f"HTTP {code}: {body}"
            ctx.log(f"[TC-HW-05] Gagal: {msg}")
            return HandlerOutcome(
                suggested_status="FAIL",
                actual_summary=msg[:200],
                metrics=[CheckMetric("POST /diagnostics/run", f"HTTP {code}", passed=False)],
            )

        data = body.get("data") or {}
        checks = data.get("checks") or []
        metrics: list[CheckMetric] = []
        all_ok = True
        for chk in checks:
            cid = str(chk.get("id", "?"))
            st = str(chk.get("status", "")).upper()
            ok = st in ("PASS", "OK", "WARN", "SKIP")
            if st in ("FAIL", "ERROR"):
                all_ok = False
            metrics.append(CheckMetric(f"{cid}: {chk.get('name', cid)}", st or "?", passed=ok))
            ctx.log(f"  [{cid}] {st} - {chk.get('message', '')}")

        summary = f"HTTP 200 | {len(checks)} checks | overall_ok={all_ok}"
        return HandlerOutcome(
            suggested_status="PASS" if all_ok and len(checks) > 0 else "FAIL",
            actual_summary=summary,
            metrics=metrics or [CheckMetric("Diagnostics Checks", "0 checks", passed=False)],
        )
