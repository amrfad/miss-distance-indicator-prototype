"""
Automated Handlers for Category 1: Hardware & OS (TC-HW-01 .. TC-HW-04).
"""

from __future__ import annotations

import re

from ..core.models import CheckMetric, HandlerOutcome
from .base import BaseTestHandler, HandlerContext, register_handler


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
        ctx.progress("Memeriksa lsusb, arecord -l, dmesg, dan kecocokan arecord_device...")
        info = _detect_alsa_device_and_profile(ctx)

        lsusb_txt = info["lsusb"]
        arecord_txt = info["arecord_l"]
        cfg_dev = info["cfg_device"]
        det_hw = info["detected_hw"]

        zoom_in_usb = any(k in lsusb_txt.lower() for k in ("zoom", "1686:"))
        zoom_in_alsa = det_hw is not None
        hw_matches_cfg = (det_hw == cfg_dev) if det_hw else False

        dmesg_res = ctx.transport.run_ssh(
            "dmesg -T 2>/dev/null | tail -n 120 | grep -iE 'usb.*disconnect|reset high-speed usb|device descriptor read' || true",
            timeout=10.0,
            log_cb=ctx.log,
        )
        usb_err_lines = [ln.strip() for ln in dmesg_res.stdout.splitlines() if ln.strip()]
        no_recent_usb_err = len(usb_err_lines) == 0

        metrics = [
            CheckMetric("USB Zoom Terdeteksi", "Ya" if zoom_in_usb else "Tidak", passed=zoom_in_usb),
            CheckMetric("ALSA Card/Device", det_hw or "Tidak ditemukan", passed=zoom_in_alsa),
            CheckMetric("Config arecord_device", f"{cfg_dev} ({'Cocok' if hw_matches_cfg else 'Berbeda'})", passed=hw_matches_cfg),
            CheckMetric("Log dmesg USB Bersih", "Bersih" if no_recent_usb_err else f"{len(usb_err_lines)} warning", passed=no_recent_usb_err),
        ]

        passed = zoom_in_usb and zoom_in_alsa and hw_matches_cfg
        summary = (
            f"lsusb={'OK' if zoom_in_usb else 'MISS'}, ALSA={det_hw or 'NONE'}, "
            f"config={cfg_dev} ({'cocok' if hw_matches_cfg else 'MISMATCH'}), "
            f"dmesg_usb_warn={len(usb_err_lines)}"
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
        dev = info["detected_hw"] or info["cfg_device"]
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
        dev = info["detected_hw"] or info["cfg_device"]
        fmt = info["format"]
        ch = info["channels"]
        sr = info["sample_rate"]

        ctx.progress("Mengecek vcgencmd get_throttled (idle)...")
        thr_before = ctx.transport.run_ssh("vcgencmd get_throttled", timeout=6.0, log_cb=ctx.log).stdout.strip()

        ctx.progress(f"Merekam beban penuh 10 detik pada {dev} ({ch}ch, {fmt}, {sr}Hz)...")
        rec_cmd = f"arecord -D {dev} -f {fmt} -r {sr} -c {ch} -d 10 /tmp/power_test.wav"
        rec_res = ctx.transport.run_ssh(rec_cmd, timeout=22.0, log_cb=ctx.log)

        ctx.progress("Mengecek ulang vcgencmd get_throttled & dmesg undervoltage...")
        thr_after = ctx.transport.run_ssh("vcgencmd get_throttled", timeout=6.0, log_cb=ctx.log).stdout.strip()
        dmesg_uv = ctx.transport.run_ssh(
            "dmesg 2>/dev/null | tail -n 100 | grep -i 'under-voltage' || true",
            timeout=6.0,
            log_cb=ctx.log,
        ).stdout.strip()
        ctx.transport.run_ssh("rm -f /tmp/power_test.wav", timeout=5.0)

        rec_comb = rec_res.combined.lower()
        no_xrun = ("overrun" not in rec_comb) and ("underrun" not in rec_comb) and (rec_res.exit_code == 0)
        thr_ok = (thr_before.endswith("0x0")) and (thr_after.endswith("0x0"))
        uv_ok = len(dmesg_uv) == 0

        passed = thr_ok and uv_ok and no_xrun
        summary = (
            f"Idle={thr_before}, Post-10s={thr_after}, "
            f"10s_rec={'OK' if no_xrun else 'ERR/XRUN'}, dmesg_uv={'0' if uv_ok else 'DETECTED'}"
        )
        metrics = [
            CheckMetric("Throttled (Idle)", thr_before or "N/A", passed=thr_before.endswith("0x0")),
            CheckMetric("Throttled (Beban 10s)", thr_after or "N/A", passed=thr_after.endswith("0x0")),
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
import os, shutil, subprocess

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

deps_ok = False
deps_err = ""
try:
    import numpy, scipy, soundfile, fastapi
    deps_ok = True
except Exception as exc:
    deps_err = str(exc)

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

        passed = storage_ok and temp_ok and bin_deps_ok and write_ok
        temp_disp = f"{temp_c:.1f}°C" if temp_c is not None else (data["temp_raw"] or "N/A")
        summary = (
            f"Free={free_gb:.2f} GB, Temp={temp_disp}, "
            f"arecord={'OK' if data['arecord_path'] else 'MISS'}, "
            f"deps={'DEPS_OK' if data['deps_ok'] else data['deps_err']}, "
            f"write={'OK' if write_ok else data['write_err']}"
        )
        metrics = [
            CheckMetric("Sisa Storage (>= 2 GB)", f"{free_gb:.2f} GB", passed=storage_ok),
            CheckMetric("Suhu CPU Idle (< 65°C)", temp_disp, passed=temp_ok),
            CheckMetric("arecord & Python Deps", "DEPS_OK" if bin_deps_ok else "Missing", passed=bin_deps_ok),
            CheckMetric("Izin Tulis drone_recordings/", "OK" if write_ok else "Gagal", passed=write_ok),
        ]
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=metrics,
        )
