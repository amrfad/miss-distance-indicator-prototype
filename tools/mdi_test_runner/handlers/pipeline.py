"""
Handlers for Category 3: Integrasi Pipeline (TC-INT-01 .. TC-INT-06).

Mencakup:
- TC-INT-01 (Auto-Capable): Continuous Streaming Pipe & Chunking Overlap (20s).
- TC-INT-02 (Otomatis): Pipeline Filtering (spectral_gating, comb_notch, passthrough).
- TC-INT-03 (Semi-Manual 2-Stage): Event Detection — Uji Positif (3 tepukan) & Uji Negatif (10s hening).
- TC-INT-04 (Semi-Manual): Kalkulasi TDOA & Sanity Check Fisika (ECCCT/GCC-PHAT).
- TC-INT-05 (Auto-Capable): Siklus Start–Stop Berulang (Session Lifecycle & Zombie Check).
- TC-INT-06 (Otomatis): Konfigurasi & Status via REST API Port 5000 (GET, PATCH IDLE, 409 RECORDING).
"""

from __future__ import annotations

import math
import time
from typing import Any

from ..core.models import CheckMetric, HandlerOutcome
from .base import BaseTestHandler, HandlerContext, register_handler


@register_handler("TC-INT-01")
class TcInt01Handler(BaseTestHandler):
    ui_mode = "auto"
    service_mode = "stopped"
    needs_config_backup = True

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        ctx.progress("Menjalankan DroneAudioSystem streaming 20 detik (chunk=8s, overlap=2s)...")
        code = r"""
import os, glob, shutil, time, io, contextlib
import soundfile as sf
from drone_system.core.config_manager import get_global_config_manager
from drone_system.core.controller import DroneAudioSystem

cm = get_global_config_manager()
cm.update({
    "operation_mode": "OFFLINE",
    "keep_audio_files": True,
    "chunk_duration_sec": 8.0,
    "chunk_overlap_sec": 2.0,
}, source="rest")

buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    sys_obj = DroneAudioSystem()
    cm.apply_to_runtime_objects(detector=sys_obj.detector, processor=sys_obj.processor)
    ok_start, msg_start = sys_obj.start_recording()
    sess_dir = sys_obj.current_session_dir
    if ok_start:
        time.sleep(20.5)
        ok_stop, msg_stop, _ = sys_obj.stop_and_process()
    else:
        ok_stop, msg_stop = False, "Start failed"

log_txt = buf.getvalue()
chunk_dirs = sorted(glob.glob(os.path.join(sess_dir, "chunks", "chunk_*"))) if sess_dir and os.path.isdir(sess_dir) else []
chunk_durs = []
for cd in chunk_dirs:
    rw = os.path.join(cd, "raw.wav")
    if os.path.exists(rw):
        chunk_durs.append(round(float(sf.info(rw).duration), 2))

queue_full = ("Worker queue is FULL" in log_txt) or ("Dropping chunk" in log_txt)

if sess_dir and os.path.isdir(sess_dir):
    shutil.rmtree(sess_dir, ignore_errors=True)

print("MDI_JSON:" + json.dumps({
    "ok_start": ok_start,
    "ok_stop": ok_stop,
    "chunk_count": len(chunk_dirs),
    "chunk_durs": chunk_durs,
    "queue_full": queue_full,
    "log_tail": log_txt[-1200:],
}))
"""
        res = ctx.transport.run_remote_python(code, timeout=65.0, log_cb=ctx.log)
        if res.exit_code != 0:
            return HandlerOutcome(suggested_status="FAIL", actual_summary=res.combined[:200], raw_log=res.combined)

        d = ctx.transport.extract_json_marker(res.stdout)
        durs = d["chunk_durs"]
        # Window penuh = chunk_duration (8s) + overlap (2s) = ~10.0s, plus chunk sisa di akhir
        full_chunks = [x for x in durs if 9.5 <= x <= 10.5]
        passed = bool(d["ok_start"] and d["ok_stop"] and d["chunk_count"] >= 2 and len(full_chunks) >= 1 and not d["queue_full"])

        summary = (
            f"Start/Stop={'OK' if d['ok_start'] and d['ok_stop'] else 'FAIL'}, "
            f"chunks={d['chunk_count']} (durasi={durs}s), queue_full={d['queue_full']}"
        )
        metrics = [
            CheckMetric("Streaming Pipe 20s", "Stabil" if d["ok_start"] and d["ok_stop"] else "Gagal", passed=d["ok_start"] and d["ok_stop"]),
            CheckMetric("Jumlah Subfolder Chunk", f"{d['chunk_count']} chunk", passed=d["chunk_count"] >= 2),
            CheckMetric("Durasi Window (8s+2s=10s)", f"{durs}", passed=len(full_chunks) >= 1),
            CheckMetric("Bebas Queue Full", "0 drop" if not d["queue_full"] else "Queue FULL!", passed=not d["queue_full"]),
        ]
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=metrics,
            raw_log=d.get("log_tail", ""),
        )


@register_handler("TC-INT-02")
class TcInt02Handler(BaseTestHandler):
    ui_mode = "auto"
    service_mode = "stopped"
    needs_config_backup = True

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        ctx.progress("Menguji filter_channels pada metode spectral_gating, comb_notch, & passthrough...")
        code = r"""
import os, shutil, subprocess
import numpy as np
import soundfile as sf
from drone_system.audio.processor import AudioProcessor
from drone_system.core.config import DEVICE_PROFILES, get_take_indices
from drone_system.core.config_manager import get_global_config_manager
from drone_system.tdoa import filter_registry

cm = get_global_config_manager()
cfg = cm.get_config()
prof_name = cfg.get("device_profile", "H8")
prof = DEVICE_PROFILES.get(prof_name, DEVICE_PROFILES["H8"])
take_idx = list(get_take_indices(prof_name, int(cfg.get("num_mics_h8", 6))))
sr = int(cfg.get("sample_rate", 48000))

# Deteksi ALSA
dev = cfg.get("arecord_device", "hw:2,0")
import re
for ln in subprocess.run(["arecord", "-l"], capture_output=True, text=True).stdout.splitlines():
    if "card " in ln.lower() and ("h8" in ln.lower() or "h6" in ln.lower() or "zoom" in ln.lower()):
        m = re.search(r"card\s+(\d+):.*device\s+(\d+):", ln)
        if m:
            dev = f"hw:{m.group(1)},{m.group(2)}"
            break

work = "/tmp/mdi_test_int02"
shutil.rmtree(work, ignore_errors=True)
os.makedirs(work, exist_ok=True)
raw_wav = os.path.join(work, "raw.wav")

p = subprocess.run(
    ["arecord", "-D", dev, "-f", prof["format"], "-r", str(sr), "-c", str(prof["channels"]), "-d", "6", raw_wav],
    capture_output=True, text=True
)
if p.returncode != 0:
    raise RuntimeError(f"arecord gagal: {p.stderr}")

ap = AudioProcessor(output_format=prof["format"])
orig_files, data, actual_sr, _ = ap.extract_channels(raw_wav, work, sr_override=sr, channel_indices=take_idx)

available = list(filter_registry.list_filters())
target_methods = [m for m in ("spectral_gating", "comb_notch", "passthrough") if m in available]
if not target_methods:
    target_methods = available[:3]

report = {}
for m in target_methods:
    mdir = os.path.join(work, m)
    os.makedirs(mdir, exist_ok=True)
    cm.update({"filter_method": m}, source="rest")
    cm.apply_to_runtime_objects(processor=ap)
    f_files, f_data = ap.filter_channels(data, actual_sr, mdir, channel_indices=take_idx)
    lengths = []
    has_nan = False
    for idx in range(len(take_idx)):
        fp = os.path.join(mdir, f"mic{idx}_filtered.wav")
        if os.path.exists(fp):
            arr, _ = sf.read(fp, dtype="float32")
            lengths.append(int(len(arr)))
            if np.isnan(arr).any() or np.isinf(arr).any():
                has_nan = True
    report[m] = {
        "files_count": len(lengths),
        "expected": len(take_idx),
        "same_length": (len(set(lengths)) == 1) and (lengths[0] == data.shape[0]) if lengths else False,
        "has_nan_inf": has_nan,
    }

shutil.rmtree(work, ignore_errors=True)
print("MDI_JSON:" + json.dumps({"methods": report}))
"""
        res = ctx.transport.run_remote_python(code, timeout=60.0, log_cb=ctx.log)
        if res.exit_code != 0:
            return HandlerOutcome(suggested_status="FAIL", actual_summary=res.combined[:200], raw_log=res.combined)

        methods: dict[str, Any] = ctx.transport.extract_json_marker(res.stdout)["methods"]
        metrics: list[CheckMetric] = []
        all_ok = len(methods) > 0
        parts = []
        for m_name, info in methods.items():
            ok = (info["files_count"] == info["expected"]) and info["same_length"] and (not info["has_nan_inf"])
            all_ok = all_ok and ok
            parts.append(f"{m_name}={'OK' if ok else 'FAIL'}({info['files_count']}ch)")
            metrics.append(
                CheckMetric(
                    f"Filter: {m_name}",
                    f"{info['files_count']}/{info['expected']} WAV | sync={info['same_length']} | NaN={info['has_nan_inf']}",
                    passed=ok,
                )
            )

        return HandlerOutcome(
            suggested_status="PASS" if all_ok else "FAIL",
            actual_summary=", ".join(parts),
            metrics=metrics,
        )


@register_handler("TC-INT-03")
class TcInt03Handler(BaseTestHandler):
    """
    Mendukung stage='positive' (3 tepukan berjarak ~2s) dan stage='negative' (10s hening).
    """
    ui_mode = "semi_pipeline_detect"
    service_mode = "stopped"
    needs_config_backup = True
    record_duration_sec = 10

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        stage = ctx.params.get("stage", "positive")
        dur = 10
        ctx.progress(f"Menjalankan sesi pipeline 10 detik untuk Uji {'Positif (3 Tepukan)' if stage == 'positive' else 'Negatif (Hening)'}...")

        code = r"""
import os, glob, json as _json, shutil, time, io, contextlib
from drone_system.core.config_manager import get_global_config_manager
from drone_system.core.controller import DroneAudioSystem

dur = int(ARGS.get("duration", 10))
cm = get_global_config_manager()
cm.update({"operation_mode": "OFFLINE", "chunk_duration_sec": 10.0, "chunk_overlap_sec": 1.0}, source="rest")

buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    sys_obj = DroneAudioSystem()
    cm.apply_to_runtime_objects(detector=sys_obj.detector, processor=sys_obj.processor)
    ok_start, _ = sys_obj.start_recording()
    sess_dir = sys_obj.current_session_dir
    if ok_start:
        time.sleep(dur)
        sys_obj.stop_and_process()

events_all = []
if sess_dir and os.path.isdir(sess_dir):
    for jf in sorted(glob.glob(os.path.join(sess_dir, "chunks", "chunk_*", "tdoa.json"))):
        data = _json.loads(open(jf, encoding="utf-8").read())
        for ev in data.get("events", []):
            events_all.append({
                "abs_start": ev.get("event_abs_start_sec"),
                "abs_end": ev.get("event_abs_end_sec"),
            })
    shutil.rmtree(sess_dir, ignore_errors=True)

print("MDI_JSON:" + _json.dumps({
    "event_count": len(events_all),
    "events": events_all,
    "log_tail": buf.getvalue()[-1000:],
}))
"""
        res = ctx.transport.run_remote_python(code, timeout=45.0, log_cb=ctx.log, args={"duration": dur})
        if res.exit_code != 0:
            return HandlerOutcome(suggested_status="FAIL", actual_summary=res.combined[:200], raw_log=res.combined)

        d = ctx.transport.extract_json_marker(res.stdout)
        ev_cnt = int(d["event_count"])
        evs = d["events"]

        if stage == "positive":
            ok = ev_cnt == 3
            summary = f"Uji Positif: terdeteksi {ev_cnt} event (target=3) -> {[e['abs_start'] for e in evs]}s"
        else:
            ok = ev_cnt == 0
            summary = f"Uji Negatif (Hening 10s): terdeteksi {ev_cnt} event (target=0)"

        return HandlerOutcome(
            suggested_status="PASS" if ok else "FAIL",
            actual_summary=summary,
            raw_log=d.get("log_tail", ""),
            extra={"stage": stage, "event_count": ev_cnt, "events": evs, "passed": ok},
        )


@register_handler("TC-INT-04")
class TcInt04Handler(BaseTestHandler):
    ui_mode = "semi_tdoa_sanity"
    service_mode = "stopped"
    needs_config_backup = True
    record_duration_sec = 8
    prompt_banner = "BERIKAN 2 TEPUKAN TAJAM DEKAT MIC REFERENSI (~0.5–1 m) SAAT REKAMAN BERJALAN!"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        d_max = float(ctx.params.get("d_max_meters", ctx.transport.config.d_max_meters or 1.5))
        ref_mic = str(ctx.params.get("ref_mic", "mic0"))
        ctx.progress(f"Merekam sesi 8 detik & memvalidasi tdoa.json (d_max={d_max:.2f}m, dekat {ref_mic})...")

        code = r"""
import os, glob, json as _json, shutil, time, io, contextlib
from drone_system.core.config_manager import get_global_config_manager
from drone_system.core.controller import DroneAudioSystem

cm = get_global_config_manager()
cm.update({
    "operation_mode": "OFFLINE",
    "tdoa_method": "eccct",
    "do_closure_tuning": True,
    "chunk_duration_sec": 8.0,
    "chunk_overlap_sec": 1.0,
}, source="rest")

buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    sys_obj = DroneAudioSystem()
    cm.apply_to_runtime_objects(detector=sys_obj.detector, processor=sys_obj.processor)
    ok_start, _ = sys_obj.start_recording()
    sess_dir = sys_obj.current_session_dir
    if ok_start:
        time.sleep(8.0)
        sys_obj.stop_and_process()

json_payloads = []
if sess_dir and os.path.isdir(sess_dir):
    for jf in sorted(glob.glob(os.path.join(sess_dir, "chunks", "chunk_*", "tdoa.json"))):
        json_payloads.append(_json.loads(open(jf, encoding="utf-8").read()))
    shutil.rmtree(sess_dir, ignore_errors=True)

print("MDI_JSON:" + _json.dumps({
    "chunks": json_payloads,
    "log_tail": buf.getvalue()[-1000:],
}))
"""
        res = ctx.transport.run_remote_python(code, timeout=45.0, log_cb=ctx.log)
        if res.exit_code != 0:
            return HandlerOutcome(suggested_status="FAIL", actual_summary=res.combined[:200], raw_log=res.combined)

        d = ctx.transport.extract_json_marker(res.stdout)
        all_events = [ev for ch in d["chunks"] for ev in ch.get("events", [])]
        if not all_events:
            return HandlerOutcome(
                suggested_status="FAIL",
                actual_summary="0 event terdeteksi; berikan tepukan lebih tegas dekat mic referensi.",
                metrics=[CheckMetric("Event Terdeteksi", "0 event", passed=False)],
                raw_log=d.get("log_tail", ""),
            )

        tau_limit = (d_max / 343.0) + 0.0005  # detik
        ev0 = all_events[0]
        tdoa_map: dict[str, float] = ev0.get("tdoa", {})

        pair_count = len(tdoa_map)
        no_nan = all(isinstance(v, (int, float)) and not math.isnan(v) and not math.isinf(v) for v in tdoa_map.values())
        max_abs_tau = max((abs(float(v)) for v in tdoa_map.values()), default=999.0)
        physics_ok = max_abs_tau <= tau_limit

        # Cek konsistensi tanda terhadap ref_mic:
        # Konvensi udara/drone_system/tdoa: tau_{i-j} = t_i - t_j.
        # Jika sumber paling dekat dengan ref_mic (t_ref < t_other):
        #   - Untuk key "{ref_mic}-micY": tau <= +0.0002 (negatif/mendekati 0)
        #   - Untuk key "micX-{ref_mic}": tau >= -0.0002 (positif/mendekati 0)
        sign_checks = []
        for k, val in tdoa_map.items():
            parts = k.split("-")
            if len(parts) != 2:
                continue
            m_a, m_b = parts[0], parts[1]
            if m_a == ref_mic:
                sign_checks.append(float(val) <= 0.00025)
            elif m_b == ref_mic:
                sign_checks.append(float(val) >= -0.00025)

        sign_ok = (sum(sign_checks) >= max(1, len(sign_checks) - 1)) if sign_checks else False
        pairs_ok = pair_count == 15

        passed = pairs_ok and no_nan and physics_ok and sign_ok
        summary = (
            f"Events={len(all_events)}, pairs={pair_count}/15, max|tau|={max_abs_tau*1000:.2f} ms "
            f"(limit {tau_limit*1000:.2f} ms @ d_max={d_max:.2f}m), "
            f"arah_{ref_mic}={sum(sign_checks)}/{len(sign_checks)} cocok"
        )
        metrics = [
            CheckMetric("Pasangan C(6,2)=15 & Valid", f"{pair_count} pasang (NaN={not no_nan})", passed=pairs_ok and no_nan),
            CheckMetric(f"Batas Fisika (<= {tau_limit*1000:.2f} ms)", f"Max {max_abs_tau*1000:.2f} ms", passed=physics_ok),
            CheckMetric(f"Konsistensi Arah ({ref_mic} duluan)", f"{sum(sign_checks)}/{len(sign_checks)} pasang sesuai", passed=sign_ok),
        ]
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=metrics,
            raw_log=d.get("log_tail", ""),
        )


@register_handler("TC-INT-05")
class TcInt05Handler(BaseTestHandler):
    ui_mode = "auto"
    service_mode = "stopped"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        ctx.progress("Menjalankan 2 siklus berurutan STATUS -> START_REC (5s) -> STATUS -> STOP_REC -> cek zombie...")
        code = r"""
import os, shutil, subprocess, time, io, contextlib
from drone_system.core.controller import DroneAudioSystem

buf = io.StringIO()
cycles = []
with contextlib.redirect_stdout(buf):
    sys_obj = DroneAudioSystem()
    for c_idx in range(2):
        _, st_before, _ = sys_obj.get_status()
        ok_start, _ = sys_obj.start_recording()
        sess_dir = sys_obj.current_session_dir
        sess_id = sys_obj.current_session_id
        time.sleep(5.0)
        _, st_mid, _ = sys_obj.get_status()
        ok_stop, _, _ = sys_obj.stop_and_process()
        _, st_after, _ = sys_obj.get_status()
        pgrep_out = subprocess.run(["pgrep", "-a", "arecord"], capture_output=True, text=True).stdout.strip()
        dir_exists = bool(sess_dir and os.path.isdir(sess_dir))
        if dir_exists:
            shutil.rmtree(sess_dir, ignore_errors=True)
        cycles.append({
            "cycle": c_idx + 1,
            "session_id": sess_id,
            "st_before": st_before,
            "ok_start": ok_start,
            "st_mid": st_mid,
            "ok_stop": ok_stop,
            "st_after": st_after,
            "zombie_arecord": pgrep_out,
            "dir_exists": dir_exists,
        })

print("MDI_JSON:" + json.dumps({"cycles": cycles, "log_tail": buf.getvalue()[-800:]}))
"""
        res = ctx.transport.run_remote_python(code, timeout=45.0, log_cb=ctx.log)
        if res.exit_code != 0:
            return HandlerOutcome(suggested_status="FAIL", actual_summary=res.combined[:200], raw_log=res.combined)

        cycles = ctx.transport.extract_json_marker(res.stdout)["cycles"]
        trans_ok = all(
            c["st_before"] == "IDLE"
            and c["ok_start"]
            and str(c["st_mid"]).startswith("RECORDING")
            and c["ok_stop"]
            and c["st_after"] == "IDLE"
            for c in cycles
        )
        no_zombie = all(c["zombie_arecord"] == "" for c in cycles)
        unique_sessions = len({c["session_id"] for c in cycles if c["session_id"]}) == 2 and all(c["dir_exists"] for c in cycles)

        passed = trans_ok and no_zombie and unique_sessions
        summary = (
            f"2 siklus IDLE->RECORDING->IDLE={'OK' if trans_ok else 'FAIL'}, "
            f"zombie_arecord={'0' if no_zombie else 'FOUND'}, "
            f"sessions={[c['session_id'] for c in cycles]}"
        )
        metrics = [
            CheckMetric("Transisi Status 2 Siklus", "IDLE -> RECORDING -> IDLE", passed=trans_ok),
            CheckMetric("Bebas Zombie arecord", "Kosong" if no_zombie else "Ada proses tersisa!", passed=no_zombie),
            CheckMetric("2 Folder Session Unik", "2 session terbentuk" if unique_sessions else "Gagal", passed=unique_sessions),
        ]
        return HandlerOutcome(suggested_status="PASS" if passed else "FAIL", actual_summary=summary, metrics=metrics)


@register_handler("TC-INT-06")
class TcInt06Handler(BaseTestHandler):
    ui_mode = "auto"
    service_mode = "running"
    needs_config_backup = True

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        ctx.progress("Menguji GET /system/status, GET /config, GET /filter-schemas, dan PATCH /config...")
        c_st, b_st = ctx.transport.rest_request("GET", "/system/status", timeout=5.0)
        c_cf, b_cf = ctx.transport.rest_request("GET", "/config", timeout=5.0)
        c_fs, b_fs = ctx.transport.rest_request("GET", "/filter-schemas", timeout=5.0)

        gets_ok = (
            c_st == 200 and isinstance(b_st, dict) and b_st.get("success") is True
            and c_cf == 200 and isinstance(b_cf, dict) and b_cf.get("success") is True
            and c_fs == 200 and isinstance(b_fs, dict) and b_fs.get("success") is True
        )

        # Uji PATCH saat IDLE
        orig_ratio = float(((b_cf.get("data") or {}).get("detect_ratio", 4.0)) if isinstance(b_cf, dict) else 4.0)
        test_ratio = 4.37 if abs(orig_ratio - 4.37) > 0.05 else 4.19
        c_pt, b_pt = ctx.transport.rest_request("PATCH", "/config", json_body={"detect_ratio": test_ratio}, timeout=5.0)

        # Cek persistensi di drone_config_override.json via SSH
        chk_res = ctx.transport.run_ssh(
            f"cat {ctx.transport.config.remote_dir}/drone_system/config/drone_config_override.json 2>/dev/null || true",
            timeout=6.0,
            log_cb=ctx.log,
        )
        patch_idle_ok = (c_pt == 200) and (str(test_ratio) in chk_res.stdout)

        # Kembalikan nilai via REST
        ctx.transport.rest_request("PATCH", "/config", json_body={"detect_ratio": orig_ratio}, timeout=5.0)

        # Jika profil aktif >= H1, uji juga penolakan HTTP 409 DRONE_BUSY saat sedang RECORDING!
        busy_409_ok = True
        busy_note = "Dilewati (H0)"
        if ctx.active_hw in ("H1", "H2"):
            ctx.progress("Menguji penolakan HTTP 409 DRONE_BUSY saat aplikasi sedang RECORDING...")
            with ctx.transport.ensure_service_mode("stopped", log_cb=ctx.log):
                code_409 = r"""
import time
from fastapi.testclient import TestClient
from drone_system.core.config_manager import get_global_config_manager
from drone_system.core.controller import DroneAudioSystem
from drone_system.config_api import create_app
import shutil

cm = get_global_config_manager()
sys_obj = DroneAudioSystem()
app = create_app(cm, sys_obj)
client = TestClient(app)

ok_rec, _ = sys_obj.start_recording()
sess_dir = sys_obj.current_session_dir
status_code = 0
err_code = ""
if ok_rec:
    time.sleep(1.0)
    resp = client.patch("/config", json={"detect_ratio": 5.0})
    status_code = resp.status_code
    err_code = (resp.json().get("error") or {}).get("code", "")
    sys_obj.stop_and_process()
if sess_dir:
    shutil.rmtree(sess_dir, ignore_errors=True)
print("MDI_JSON:" + json.dumps({"ok_rec": ok_rec, "status_code": status_code, "err_code": err_code}))
"""
                r409 = ctx.transport.run_remote_python(code_409, timeout=30.0, log_cb=ctx.log)
                if r409.exit_code == 0:
                    d409 = ctx.transport.extract_json_marker(r409.stdout)
                    busy_409_ok = (d409["status_code"] == 409) and (d409["err_code"] == "DRONE_BUSY")
                    busy_note = f"HTTP {d409['status_code']} ({d409['err_code']})"
                else:
                    busy_409_ok = False
                    busy_note = "Error saat uji 409"

        passed = gets_ok and patch_idle_ok and busy_409_ok
        summary = (
            f"GETs=({c_st},{c_cf},{c_fs}), PATCH_IDLE={c_pt} (persisted={patch_idle_ok}), "
            f"PATCH_RECORDING={busy_note}"
        )
        metrics = [
            CheckMetric("GET /system/status, /config, /filter-schemas", "HTTP 200 OK" if gets_ok else "Gagal", passed=gets_ok),
            CheckMetric("PATCH /config (IDLE + Persist)", f"HTTP {c_pt}" if patch_idle_ok else "Gagal", passed=patch_idle_ok),
            CheckMetric("PATCH saat RECORDING (409)", busy_note, passed=busy_409_ok),
        ]
        return HandlerOutcome(suggested_status="PASS" if passed else "FAIL", actual_summary=summary, metrics=metrics)
