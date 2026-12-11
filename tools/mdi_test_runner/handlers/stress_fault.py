"""
Handlers for Category 4: Performa & Fault (TC-STR-01 .. TC-STR-04).

Mencakup:
- TC-STR-01 (Otomatis): Real-Time Processing Budget (Soak Test 60–120 detik).
- TC-STR-02 (Semi-Manual Exact H0): Fault Handling — Device Audio Tidak Terhubung.
- TC-STR-03 (Assisted Manual): Fault Handling — USB Audio Terlepas Saat Rekam.
- TC-STR-04 (Semi-Manual Reboot): Auto-Start & Recovery mdi_drone.service pasca reboot.
"""

from __future__ import annotations

import time

from ..core.models import CheckMetric, HandlerOutcome
from .base import BaseTestHandler, HandlerContext, register_handler
from .hw_os import evaluate_throttled_delta


@register_handler("TC-STR-01")
class TcStr01Handler(BaseTestHandler):
    ui_mode = "auto"
    service_mode = "stopped"
    needs_config_backup = True

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        soak_sec = int(ctx.params.get("soak_seconds", 90))
        ctx.progress(f"Menjalankan Soak Test {soak_sec} detik & mengukur RTF, RAM RSS, suhu, & throttled...")

        code = r"""
import os, shutil, subprocess, time, io, contextlib
from drone_system.core.config_manager import get_global_config_manager
from drone_system.core.controller import DroneAudioSystem

soak_sec = int(ARGS.get("soak_seconds", 90))
cm = get_global_config_manager()
cm.update({"operation_mode": "OFFLINE"}, source="rest")
cfg = cm.get_config()
chunk_dur = float(cfg.get("chunk_duration_sec", 8.0))

def _read_rss_mb():
    try:
        with open("/proc/self/status", "r", encoding="utf-8") as f:
            for ln in f:
                if ln.startswith("VmRSS:"):
                    return round(int(ln.split()[1]) / 1024.0, 2)
    except Exception:
        pass
    return None

thr_before = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True).stdout.strip()
rss_start = _read_rss_mb()
rss_samples = []

proc_times = []
orig_fn = DroneAudioSystem._process_chunk_bytes

def _timed_process(self, *a, **kw):
    t0 = time.monotonic()
    try:
        return orig_fn(self, *a, **kw)
    finally:
        proc_times.append(round(time.monotonic() - t0, 3))
        r_now = _read_rss_mb()
        if r_now is not None:
            rss_samples.append(r_now)

DroneAudioSystem._process_chunk_bytes = _timed_process

temps = []
buf = io.StringIO()
sess_dir = None
try:
    with contextlib.redirect_stdout(buf):
        sys_obj = DroneAudioSystem()
        cm.apply_to_runtime_objects(detector=sys_obj.detector, processor=sys_obj.processor)
        ok_start, _ = sys_obj.start_recording()
        sess_dir = sys_obj.current_session_dir
        if not ok_start:
            raise RuntimeError("Gagal memulai rekaman soak test")

        t_end = time.monotonic() + soak_sec
        while time.monotonic() < t_end:
            t_out = subprocess.run(["vcgencmd", "measure_temp"], capture_output=True, text=True).stdout.strip()
            if "=" in t_out:
                try:
                    temps.append(float(t_out.split("=")[1].split("'")[0]))
                except Exception:
                    pass
            time.sleep(10.0)

        sys_obj.stop_and_process()
finally:
    DroneAudioSystem._process_chunk_bytes = orig_fn
    if sess_dir and os.path.isdir(sess_dir):
        shutil.rmtree(sess_dir, ignore_errors=True)

rss_end = _read_rss_mb()
thr_after = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True).stdout.strip()
log_txt = buf.getvalue()
drops = log_txt.count("Worker queue is FULL") + log_txt.count("Dropping chunk")

max_proc = max(proc_times) if proc_times else 0.0
avg_proc = (sum(proc_times) / len(proc_times)) if proc_times else 0.0
max_rtf = (max_proc / chunk_dur) if chunk_dur > 0 else 9.9
avg_rtf = (avg_proc / chunk_dur) if chunk_dur > 0 else 9.9
max_temp = round(max(temps), 1) if temps else None
rss_warmup = rss_samples[1] if len(rss_samples) >= 3 else (rss_samples[0] if rss_samples else rss_start)
rss_growth = round(rss_end - rss_warmup, 2) if (rss_warmup is not None and rss_end is not None) else None

print("MDI_JSON:" + json.dumps({
    "chunks_processed": len(proc_times),
    "chunk_dur": chunk_dur,
    "avg_proc_sec": round(avg_proc, 3),
    "max_proc_sec": round(max_proc, 3),
    "avg_rtf": round(avg_rtf, 3),
    "max_rtf": round(max_rtf, 3),
    "queue_drops": drops,
    "max_temp_c": max_temp,
    "thr_before": thr_before,
    "thr_after": thr_after,
    "rss_start_mb": rss_start,
    "rss_warmup_mb": rss_warmup,
    "rss_end_mb": rss_end,
    "rss_growth_mb": rss_growth,
    "log_tail": log_txt[-1000:],
}))
"""
        res = ctx.transport.run_remote_python(
            code,
            timeout=float(soak_sec + 75),
            log_cb=ctx.log,
            args={"soak_seconds": soak_sec},
        )
        if res.exit_code != 0:
            return HandlerOutcome(suggested_status="FAIL", actual_summary=res.combined[:200], raw_log=res.combined)

        d = ctx.transport.extract_json_marker(res.stdout)
        rtf_ok = (d["chunks_processed"] >= 3) and (d["max_rtf"] < 1.0)
        drop_ok = d["queue_drops"] == 0
        max_temp = d.get("max_temp_c")
        temp_ok = (max_temp is not None) and (float(max_temp) < 80.0)
        active_ok, delta_ok, thr_detail = evaluate_throttled_delta(d.get("thr_before", ""), d.get("thr_after", ""))
        thr_ok = active_ok and delta_ok
        rss_growth = d.get("rss_growth_mb")
        ram_ok = (rss_growth is not None) and (float(rss_growth) < 50.0)

        passed = rtf_ok and drop_ok and temp_ok and thr_ok and ram_ok
        temp_disp = f"{max_temp:.1f}°C" if max_temp is not None else "N/A (sensor gagal)"
        ram_base = d.get("rss_warmup_mb", d.get("rss_start_mb"))
        ram_disp = f"{ram_base}->{d.get('rss_end_mb')} MB (+{rss_growth} MB)" if rss_growth is not None else "N/A"
        summary = (
            f"{d['chunks_processed']} chunks ({soak_sec}s): avgRTF={d['avg_rtf']:.2f}, "
            f"maxRTF={d['max_rtf']:.2f}, drops={d['queue_drops']}, "
            f"RAM={ram_disp}, maxTemp={temp_disp}, {thr_detail}"
        )
        metrics = [
            CheckMetric("Real-Time Factor (< 1.0)", f"Avg {d['avg_rtf']:.2f} | Max {d['max_rtf']:.2f}", passed=rtf_ok),
            CheckMetric("Worker Queue Drop", f"{d['queue_drops']} drop", passed=drop_ok),
            CheckMetric("Stabilitas RAM Steady-State (< +50 MB)", ram_disp, passed=ram_ok),
            CheckMetric("Suhu Puncak (< 80°C)", temp_disp, passed=temp_ok),
            CheckMetric("Power / Throttled (Aktif & Delta)", thr_detail, passed=thr_ok),
        ]
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=metrics,
            raw_log=d.get("log_tail", ""),
        )


@register_handler("TC-STR-02")
class TcStr02Handler(BaseTestHandler):
    ui_mode = "semi_missing_device"
    service_mode = "stopped"
    exact_hw = "H0"
    prompt_banner = "PASTIKAN KABEL USB ZOOM H8 SUDAH DICABUT / MATI SEBELUM MENJALANKAN VERIFIKASI!"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        ctx.progress("Memverifikasi Zoom H8 tidak terpasang & menguji fault handling START_REC...")
        code = r"""
import shutil, subprocess, io, contextlib
from fastapi.testclient import TestClient
from drone_system.core.config_manager import get_global_config_manager
from drone_system.core.controller import DroneAudioSystem
from drone_system.config_api import create_app

al_out = subprocess.run(["arecord", "-l"], capture_output=True, text=True).stdout
zoom_present = any(k in al_out.lower() for k in ("zoom", "h8", "h6"))

buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    cm = get_global_config_manager()
    sys_obj = DroneAudioSystem()
    app = create_app(cm, sys_obj)
    client = TestClient(app)

    r_api = client.get("/system/status")
    ok_start, msg_start = sys_obj.start_recording()
    sess_dir = sys_obj.current_session_dir
    _, st_after, _ = sys_obj.get_status()
    zombie_arec = subprocess.run(["pgrep", "-a", "arecord"], capture_output=True, text=True).stdout.strip()
    if sess_dir:
        shutil.rmtree(sess_dir, ignore_errors=True)

print("MDI_JSON:" + json.dumps({
    "zoom_present": zoom_present,
    "api_200": r_api.status_code == 200,
    "ok_start": ok_start,
    "msg_start": msg_start,
    "st_after": st_after,
    "zombie_arec": zombie_arec,
    "log_tail": buf.getvalue()[-600:],
}))
"""
        res = ctx.transport.run_remote_python(code, timeout=25.0, log_cb=ctx.log)
        if res.exit_code != 0:
            return HandlerOutcome(suggested_status="FAIL", actual_summary=res.combined[:200], raw_log=res.combined)

        d = ctx.transport.extract_json_marker(res.stdout)
        if d["zoom_present"]:
            return HandlerOutcome(
                suggested_status="BLOCKED",
                actual_summary="Zoom H8 masih terdeteksi di ALSA! Cabut kabel USB terlebih dahulu untuk menguji TC-STR-02.",
                metrics=[CheckMetric("Precondition Zoom Dicabut", "Masih terhubung!", passed=False)],
            )

        api_ok = bool(d["api_200"])
        graceful_fail = (d["ok_start"] is False) and bool(d["msg_start"])
        idle_ok = d["st_after"] == "IDLE"
        no_zombie = d.get("zombie_arec", "") == ""
        passed = api_ok and graceful_fail and idle_ok and no_zombie

        summary = (
            f"Startup & REST={'OK' if api_ok else 'FAIL'}, "
            f"START_REC=({d['ok_start']}, '{d['msg_start']}'), status={d['st_after']}, "
            f"zombie_arecord={'0' if no_zombie else 'FOUND'}"
        )
        metrics = [
            CheckMetric("Startup & REST API Hidup", "HTTP 200 OK" if api_ok else "Gagal", passed=api_ok),
            CheckMetric("START_REC Gagal Terkelola", f"ok={d['ok_start']} ({d['msg_start']})", passed=graceful_fail),
            CheckMetric("Status IDLE & 0 Zombie", f"{d['st_after']} | arecord={'0' if no_zombie else 'FOUND'}", passed=idle_ok and no_zombie),
        ]
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=metrics,
            raw_log=d.get("log_tail", ""),
        )


@register_handler("TC-STR-03")
class TcStr03Handler(BaseTestHandler):
    """
    Assisted Manual Handler untuk TC-STR-03 (Cabut USB saat sedang RECORDING).
    Mendukung 3 sub-aksi via ctx.params['sub_action']:
      - 'start_harness' : Luncurkan proses background DroneAudioSystem yang merekam & membuka FIFO command.
      - 'monitor_10s'   : Pantau status arecord, CPU % proses harness, & log selama 10 detik setelah USB dicabut.
      - 'stop_harness'  : Kirim STATUS & STOP_REC ke harness untuk membuktikan aplikasi tetap responsif.
    """
    ui_mode = "manual_usb_unplug"
    service_mode = "any"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        action = ctx.params.get("sub_action", "monitor_10s")
        ok, msg = ctx.transport.connect_ssh()
        if not ok:
            return HandlerOutcome(suggested_status="BLOCKED", actual_summary=msg)

        if action == "start_harness":
            was_svc_active = ctx.transport.is_service_active()
            if was_svc_active:
                ctx.transport.set_service_running(False, log_cb=ctx.log)
            ctx.progress("Meluncurkan sesi RECORDING terisolasi di Raspi untuk siap diuji cabut USB...")
            harness_code = r"""
import os, sys, time, json, shutil
sys.path.insert(0, os.getcwd())
from drone_system.core.controller import DroneAudioSystem

work = "/tmp/mdi_test_str03"
os.makedirs(work, exist_ok=True)
cmd_file = os.path.join(work, "cmd.txt")
resp_file = os.path.join(work, "resp.json")

sys_obj = DroneAudioSystem()
ok, msg = sys_obj.start_recording()
sess_dir = sys_obj.current_session_dir
with open(os.path.join(work, "state.json"), "w") as f:
    json.dump({"pid": os.getpid(), "ok": ok, "msg": msg, "sess_dir": sess_dir}, f)

t_limit = time.time() + 180
while time.time() < t_limit:
    if os.path.exists(cmd_file):
        cmd = open(cmd_file).read().strip()
        os.remove(cmd_file)
        if cmd == "STOP_AND_CHECK":
            _, st1, _ = sys_obj.get_status()
            ok_s, msg_s, _ = sys_obj.stop_and_process()
            _, st2, _ = sys_obj.get_status()
            if sess_dir and os.path.isdir(sess_dir):
                shutil.rmtree(sess_dir, ignore_errors=True)
            with open(resp_file, "w") as f:
                json.dump({"st_before_stop": st1, "stop_ok": ok_s, "stop_msg": msg_s, "st_final": st2}, f)
            break
    time.sleep(0.3)
"""
            import base64, shlex
            b64 = base64.b64encode(harness_code.encode("utf-8")).decode("ascii")
            rdir = shlex.quote(ctx.transport.config.remote_dir)
            svc_flag = "1" if was_svc_active else "0"
            cmd = (
                f"rm -rf /tmp/mdi_test_str03 && mkdir -p /tmp/mdi_test_str03 && "
                f"echo '{svc_flag}' > /tmp/mdi_test_str03/svc_was_active.txt && "
                f"echo '{b64}' | base64 -d > /tmp/mdi_test_str03/runner.py && "
                f"PY={rdir}/.venv/bin/python; if [ ! -x \"$PY\" ]; then echo \"VENV_NOT_FOUND:$PY\" >&2; exit 127; fi; "
                f"cd {rdir} && nohup \"$PY\" -u /tmp/mdi_test_str03/runner.py "
                f"> /tmp/mdi_test_str03/harness.log 2>&1 & "
                f"for i in 1 2 3 4 5 6; do [ -f /tmp/mdi_test_str03/state.json ] && break; sleep 0.5; done; "
                f"cat /tmp/mdi_test_str03/state.json 2>/dev/null || echo '{{}}'"
            )
            r = ctx.transport.run_ssh(cmd, timeout=15.0, log_cb=ctx.log)
            return HandlerOutcome(
                suggested_status="FAIL" if r.exit_code != 0 else "NOT RUN",
                actual_summary=f"Harness aktif: {r.stdout.strip()}" if r.exit_code == 0 else r.combined[:200],
                extra={"sub_action": "start_harness", "state_raw": r.stdout.strip()},
            )

        if action == "monitor_10s":
            ctx.progress("Memantau proses arecord & penggunaan CPU selama 10 detik pasca USB dicabut...")
            samples = []
            for sec in range(1, 11):
                ctx.transport.check_abort()
                r = ctx.transport.run_ssh(
                    "PID=$(python3 -c 'import json;print(json.load(open(\"/tmp/mdi_test_str03/state.json\"))[\"pid\"])' 2>/dev/null || echo 0); "
                    "CPU=$(ps -p $PID -o %cpu= 2>/dev/null | tr -d ' ' || echo 0); "
                    "AREC=$(pgrep -c arecord 2>/dev/null || echo 0); "
                    f"echo \"t={sec}s | arecord_procs=$AREC | python_cpu=${{CPU}}%\"",
                    timeout=5.0,
                )
                line = r.stdout.strip()
                samples.append(line)
                ctx.log(f"[Monitor {sec}/10] {line}")
                time.sleep(1.0)

            tail_log = ctx.transport.run_ssh("tail -n 20 /tmp/mdi_test_str03/harness.log 2>/dev/null || true", timeout=5.0).stdout
            ctx.log("--- Tail Harness Log ---\n" + tail_log)
            return HandlerOutcome(
                suggested_status="NOT RUN",
                actual_summary="Monitoring 10s selesai: " + (samples[-1] if samples else ""),
                extra={"sub_action": "monitor_10s", "samples": samples, "tail_log": tail_log},
            )

        # action == 'stop_harness'
        ctx.progress("Mengirim perintah STATUS & STOP_REC ke proses utama untuk menguji responsivitas...")
        svc_was = ctx.transport.run_ssh("cat /tmp/mdi_test_str03/svc_was_active.txt 2>/dev/null || echo 0", timeout=5.0).stdout.strip()
        r = ctx.transport.run_ssh(
            "echo 'STOP_AND_CHECK' > /tmp/mdi_test_str03/cmd.txt && "
            "for i in 1 2 3 4 5 6 7 8; do [ -f /tmp/mdi_test_str03/resp.json ] && break; sleep 0.5; done; "
            "cat /tmp/mdi_test_str03/resp.json 2>/dev/null || echo '{\"timeout\": true}'; "
            "PID=$(python3 -c 'import json;print(json.load(open(\"/tmp/mdi_test_str03/state.json\"))[\"pid\"])' 2>/dev/null || echo ''); "
            "[ -n \"$PID\" ] && kill -9 \"$PID\" 2>/dev/null || true; "
            "rm -rf /tmp/mdi_test_str03",
            timeout=15.0,
            log_cb=ctx.log,
        )
        if svc_was == "1":
            ctx.transport.set_service_running(True, log_cb=ctx.log)
        resp_txt = r.stdout.strip()
        responsive = ("st_final" in resp_txt) and ('"IDLE"' in resp_txt)
        return HandlerOutcome(
            suggested_status="PASS" if responsive else "FAIL",
            actual_summary=f"Respons aplikasi pasca-unplug: {resp_txt}",
            metrics=[
                CheckMetric("Aplikasi Utama Responsif", "Ya (IDLE)" if responsive else "Hang/Timeout", passed=responsive),
            ],
            extra={"sub_action": "stop_harness", "resp": resp_txt, "responsive": responsive},
        )


@register_handler("TC-STR-04")
class TcStr04Handler(BaseTestHandler):
    ui_mode = "semi_reboot"
    service_mode = "any"
    prompt_banner = "RASPBERRY PI AKAN DI-REBOOT (sudo reboot). PASTIKAN AMAN UNTUK REBOOT SEKARANG."

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        ok, msg = ctx.transport.connect_ssh()
        if not ok:
            return HandlerOutcome(suggested_status="BLOCKED", actual_summary=msg)

        ctx.progress("Mengirim sudo reboot & menunggu Raspberry Pi menyala kembali...")
        back_online, boot_sec = ctx.transport.wait_for_reboot(log_cb=ctx.log)
        if not back_online:
            return HandlerOutcome(
                suggested_status="FAIL",
                actual_summary=f"Raspi tidak dapat dihubungi kembali via SSH setelah {boot_sec:.0f}s.",
                metrics=[CheckMetric("SSH Reconnect", "Timeout", passed=False)],
            )

        # Beri waktu beberapa detik agar systemd unit selesai inisialisasi FastAPI
        ctx.progress("Memeriksa status mdi_drone.service, journalctl, dan REST API port 5000...")
        svc = ctx.transport.config.systemd_service
        deadline = time.monotonic() + 150.0
        rest_ok = False
        rest_state = "OFFLINE"
        while time.monotonic() < deadline:
            code, body = ctx.transport.rest_request("GET", "/system/status", timeout=2.5)
            if code == 200 and isinstance(body, dict) and body.get("success"):
                rest_ok = True
                rest_state = "RECORDING" if (body.get("data") or {}).get("is_recording") else "IDLE"
                break
            time.sleep(1.5)

        svc_active = ctx.transport.is_service_active()
        n_restarts_raw = ctx.transport.run_ssh(f"systemctl show -p NRestarts --value {svc} 2>/dev/null || echo 0", timeout=6.0).stdout.strip()
        try:
            n_restarts = int(n_restarts_raw)
        except ValueError:
            n_restarts = 0
        no_restart_loop = n_restarts == 0

        j_res = ctx.transport.run_sudo(
            f"journalctl -u {svc} -n 30 --no-pager",
            timeout=10.0,
            log_cb=ctx.log,
        )
        j_low = j_res.stdout.lower()
        no_fatal = ("traceback" not in j_low) and ("failed with result" not in j_low)

        passed = svc_active and no_restart_loop and no_fatal and rest_ok and (rest_state == "IDLE")
        sdr_svc = (ctx.transport.config.sdr_systemd_service or "").strip()
        sdr_note = ""
        metrics = [
            CheckMetric("Waktu Reboot -> SSH Online", f"{boot_sec:.1f} s", passed=back_online),
            CheckMetric(f"Status {svc}", f"{'active' if svc_active else 'inactive'} (NRestarts={n_restarts})", passed=svc_active and no_restart_loop),
            CheckMetric("Log journalctl Bersih", "Bersih" if no_fatal else "Ada error/traceback", passed=no_fatal),
            CheckMetric("REST Port 5000 Ready", f"200 ({rest_state})" if rest_ok else "Tidak merespons", passed=rest_ok and rest_state == "IDLE"),
        ]
        if sdr_svc:
            sdr_active = ctx.transport.is_service_active(service_name=sdr_svc)
            sdr_note = f", {sdr_svc}={'active' if sdr_active else 'inactive'}"
            metrics.append(CheckMetric(f"Status {sdr_svc}", "active" if sdr_active else "inactive", passed=sdr_active))
            passed = passed and sdr_active

        summary = (
            f"Boot+SSH={boot_sec:.1f}s, {svc}={'active' if svc_active else 'inactive'} (NRestarts={n_restarts})"
            f"{sdr_note}, journal_clean={no_fatal}, REST={'200 ' + rest_state if rest_ok else 'FAIL'}"
        )
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=metrics,
            raw_log=j_res.stdout,
        )
