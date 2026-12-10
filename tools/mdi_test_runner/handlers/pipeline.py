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


def compute_max_loop_closure_ms(tdoa_map: dict[str, float]) -> float:
    """
    Hitung galat loop closure maksimum |tau_ij + tau_jk - tau_ik| (ms)
    untuk seluruh triplet stasiun pada kamus TDOA.
    """
    directed: dict[tuple[str, str], float] = {}
    mics: set[str] = set()
    for key, val in tdoa_map.items():
        parts = str(key).split("-")
        if len(parts) != 2:
            continue
        a, b = parts[0].strip(), parts[1].strip()
        fval = float(val)
        directed[(a, b)] = fval
        directed[(b, a)] = -fval
        mics.add(a)
        mics.add(b)

    ordered = sorted(mics)
    max_err_ms = 0.0
    n = len(ordered)
    for i in range(n):
        for j in range(i + 1, n):
            for k in range(j + 1, n):
                mi, mj, mk = ordered[i], ordered[j], ordered[k]
                if (mi, mj) in directed and (mj, mk) in directed and (mi, mk) in directed:
                    err_ms = abs(directed[(mi, mj)] + directed[(mj, mk)] - directed[(mi, mk)]) * 1000.0
                    if err_ms > max_err_ms:
                        max_err_ms = err_ms
    return round(max_err_ms, 4)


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
sess_dir = None
try:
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
finally:
    if sess_dir and os.path.isdir(sess_dir):
        shutil.rmtree(sess_dir, ignore_errors=True)

queue_full = ("Worker queue is FULL" in log_txt) or ("Dropping chunk" in log_txt)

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
    ui_mode = "semi_acoustic"
    service_mode = "stopped"
    needs_config_backup = True
    record_duration_sec = 5
    prompt_banner = "BERIKAN 1–2 TEPUKAN TANGAN NYARING UNTUK MENGUJI PRESERVASI IMPULS PASCA-FILTER!"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        ctx.progress("Merekam 5s impuls [H2] & menguji preservasi impuls pasca spectral_gating, comb_notch, passthrough...")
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
prof = DEVICE_PROFILES.get(profile_name=prof_name, default=DEVICE_PROFILES["H8"]) if False else DEVICE_PROFILES.get(prof_name, DEVICE_PROFILES["H8"])
take_idx = list(get_take_indices(prof_name, int(cfg.get("num_mics_h8", 6))))
sr = int(cfg.get("sample_rate", 48000))
dev = cfg.get("arecord_device", "hw:2,0")

work = "/tmp/mdi_test_int02"
shutil.rmtree(work, ignore_errors=True)
os.makedirs(work, exist_ok=True)

def _calc_snr_db(sig, sample_rate):
    flen = max(1, int(0.05 * sample_rate))
    nf = len(sig) // flen
    if nf < 4:
        return 0.0
    fr = sig[: nf * flen].reshape(nf, flen)
    frms = np.sqrt(np.mean(fr ** 2, axis=1))
    noise = float(np.percentile(frms, 20))
    peak_r = float(np.max(frms))
    return float(20.0 * np.log10(max(peak_r, 1e-12) / max(noise, 1e-12)))

try:
    raw_wav = os.path.join(work, "raw.wav")
    p = subprocess.run(
        ["arecord", "-D", dev, "-f", prof["format"], "-r", str(sr), "-c", str(prof["channels"]), "-d", "5", raw_wav],
        capture_output=True, text=True
    )
    if p.returncode != 0:
        raise RuntimeError(f"arecord gagal: {p.stderr}")

    ap = AudioProcessor(output_format=prof["format"])
    orig_files, data, actual_sr, _ = ap.extract_channels(raw_wav, work, sr_override=sr, channel_indices=take_idx)

    available = list(filter_registry.list_available_methods())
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
        snrs = []
        has_nan = False
        for idx in range(len(take_idx)):
            fp = os.path.join(mdir, f"mic{idx}_filtered.wav")
            if os.path.exists(fp):
                arr, _ = sf.read(fp, dtype="float32")
                lengths.append(int(len(arr)))
                if np.isnan(arr).any() or np.isinf(arr).any():
                    has_nan = True
                else:
                    snrs.append(_calc_snr_db(arr, actual_sr))
        report[m] = {
            "files_count": len(lengths),
            "expected": len(take_idx),
            "same_length": (len(set(lengths)) == 1) and (lengths[0] == data.shape[0]) if lengths else False,
            "has_nan_inf": has_nan,
            "min_snr_db": round(min(snrs), 2) if snrs else 0.0,
        }
finally:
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
            snr_ok = float(info.get("min_snr_db", 0.0)) >= 12.0
            ok = (info["files_count"] == info["expected"]) and info["same_length"] and (not info["has_nan_inf"]) and snr_ok
            all_ok = all_ok and ok
            parts.append(f"{m_name}={'OK' if ok else 'FAIL'}(SNR={info.get('min_snr_db', 0):.1f}dB)")
            metrics.append(
                CheckMetric(
                    f"Filter: {m_name}",
                    f"{info['files_count']}/{info['expected']} WAV | sync={info['same_length']} | minSNR={info.get('min_snr_db', 0):.1f}dB",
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
sess_dir = None
events_all = []
try:
    with contextlib.redirect_stdout(buf):
        sys_obj = DroneAudioSystem()
        cm.apply_to_runtime_objects(detector=sys_obj.detector, processor=sys_obj.processor)
        ok_start, _ = sys_obj.start_recording()
        sess_dir = sys_obj.current_session_dir
        if ok_start:
            time.sleep(dur)
            sys_obj.stop_and_process()

    if sess_dir and os.path.isdir(sess_dir):
        for jf in sorted(glob.glob(os.path.join(sess_dir, "chunks", "chunk_*", "tdoa.json"))):
            data = _json.loads(open(jf, encoding="utf-8").read())
            for ev in data.get("events", []):
                events_all.append({
                    "abs_start": ev.get("event_abs_start_sec"),
                    "abs_end": ev.get("event_abs_end_sec"),
                })
finally:
    if sess_dir and os.path.isdir(sess_dir):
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
            starts = sorted(float(e["abs_start"]) for e in evs if e.get("abs_start") is not None)
            spacings_ok = (len(starts) == 3) and all((starts[i + 1] - starts[i]) >= 0.5 for i in range(2))
            ok = (ev_cnt == 3) and spacings_ok
            summary = f"Uji Positif: terdeteksi {ev_cnt} event (target=3) -> {[round(s, 2) for s in starts]}s"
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
sess_dir = None
json_payloads = []
try:
    with contextlib.redirect_stdout(buf):
        sys_obj = DroneAudioSystem()
        cm.apply_to_runtime_objects(detector=sys_obj.detector, processor=sys_obj.processor)
        ok_start, _ = sys_obj.start_recording()
        sess_dir = sys_obj.current_session_dir
        if ok_start:
            time.sleep(8.0)
            sys_obj.stop_and_process()

    if sess_dir and os.path.isdir(sess_dir):
        for jf in sorted(glob.glob(os.path.join(sess_dir, "chunks", "chunk_*", "tdoa.json"))):
            json_payloads.append(_json.loads(open(jf, encoding="utf-8").read()))
finally:
    if sess_dir and os.path.isdir(sess_dir):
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
        all_pairs_ok = True
        all_no_nan = True
        worst_abs_tau = 0.0
        worst_closure_ms = 0.0
        sign_ok_all = True
        sign_ok_cnt = 0
        sign_total_cnt = 0

        for ev in all_events:
            tdoa_map: dict[str, float] = ev.get("tdoa", {})
            if len(tdoa_map) != 15:
                all_pairs_ok = False
            ev_no_nan = all(isinstance(v, (int, float)) and not math.isnan(v) and not math.isinf(v) for v in tdoa_map.values())
            if not ev_no_nan:
                all_no_nan = False
                continue

            ev_max_tau = max((abs(float(v)) for v in tdoa_map.values()), default=999.0)
            worst_abs_tau = max(worst_abs_tau, ev_max_tau)
            worst_closure_ms = max(worst_closure_ms, compute_max_loop_closure_ms(tdoa_map))

            ev_signs = []
            for k, val in tdoa_map.items():
                parts = k.split("-")
                if len(parts) != 2:
                    continue
                m_a, m_b = parts[0], parts[1]
                if m_a == ref_mic:
                    ev_signs.append(float(val) <= 0.00025)
                elif m_b == ref_mic:
                    ev_signs.append(float(val) >= -0.00025)
            sign_ok_cnt += sum(ev_signs)
            sign_total_cnt += len(ev_signs)
            if not ev_signs or sum(ev_signs) < max(1, len(ev_signs) - 1):
                sign_ok_all = False

        physics_ok = worst_abs_tau <= tau_limit
        closure_ok = worst_closure_ms < 0.5

        passed = all_pairs_ok and all_no_nan and physics_ok and closure_ok and sign_ok_all
        summary = (
            f"Events={len(all_events)}, pairs_15={'OK' if all_pairs_ok else 'MISS'}, "
            f"max|tau|={worst_abs_tau*1000:.2f}ms (<= {tau_limit*1000:.2f}ms), "
            f"maxClosure={worst_closure_ms:.3f}ms (<0.5ms), arah_{ref_mic}={sign_ok_cnt}/{sign_total_cnt}"
        )
        metrics = [
            CheckMetric("Semua Event C(6,2)=15 & Valid", f"{len(all_events)} event", passed=all_pairs_ok and all_no_nan),
            CheckMetric(f"Batas Fisika (<= {tau_limit*1000:.2f} ms)", f"Max {worst_abs_tau*1000:.2f} ms", passed=physics_ok),
            CheckMetric("Loop Closure Error (< 0.5 ms)", f"Max {worst_closure_ms:.3f} ms", passed=closure_ok),
            CheckMetric(f"Konsistensi Arah ({ref_mic} duluan)", f"{sign_ok_cnt}/{sign_total_cnt} pasang", passed=sign_ok_all),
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
    needs_config_backup = True

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        ctx.progress("Menjalankan 2 siklus berurutan STATUS -> START_REC (5s) -> STATUS -> STOP_REC -> cek zombie...")
        code = r"""
import os, shutil, subprocess, time, io, contextlib
from drone_system.core.config_manager import get_global_config_manager
from drone_system.core.controller import DroneAudioSystem

cm = get_global_config_manager()
cm.update({"operation_mode": "OFFLINE"}, source="rest")

buf = io.StringIO()
cycles = []
with contextlib.redirect_stdout(buf):
    sys_obj = DroneAudioSystem()
    for c_idx in range(2):
        sess_dir = None
        try:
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
        finally:
            if sess_dir and os.path.isdir(sess_dir):
                shutil.rmtree(sess_dir, ignore_errors=True)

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


@register_handler("TC-INT-06A")
class TcInt06AHandler(BaseTestHandler):
    ui_mode = "auto"
    service_mode = "running"
    needs_config_backup = True

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        ctx.progress("Menguji live REST API: GET status/config/schemas, PATCH IDLE (runtime+file), & negative 400...")
        c_st, b_st = ctx.transport.rest_request("GET", "/system/status", timeout=5.0)
        c_cf, b_cf = ctx.transport.rest_request("GET", "/config", timeout=5.0)
        c_fs, b_fs = ctx.transport.rest_request("GET", "/filter-schemas", timeout=5.0)

        gets_ok = (
            c_st == 200 and isinstance(b_st, dict) and b_st.get("success") is True
            and c_cf == 200 and isinstance(b_cf, dict) and b_cf.get("success") is True
            and c_fs == 200 and isinstance(b_fs, dict) and b_fs.get("success") is True
        )

        cfg_data = (b_cf.get("data") or {}) if isinstance(b_cf, dict) else {}
        orig_ratio = float(cfg_data.get("detect_ratio", 0.20))
        filter_ratio = float(cfg_data.get("filter_ratio", 0.40))
        upper_bound = min(1.0, filter_ratio)
        cand_a = round(min(upper_bound, 0.25), 2)
        cand_b = round(max(0.05, min(upper_bound, 0.15)), 2)
        test_ratio = cand_a if abs(orig_ratio - cand_a) > 0.02 else cand_b
        c_pt, b_pt = ctx.transport.rest_request("PATCH", "/config", json_body={"detect_ratio": test_ratio}, timeout=5.0)

        # Verifikasi runtime memory via GET /config ulang + JSON parsing pada file override
        c_cf2, b_cf2 = ctx.transport.rest_request("GET", "/config", timeout=5.0)
        runtime_val = float(((b_cf2.get("data") or {}).get("detect_ratio", -1.0)) if isinstance(b_cf2, dict) else -1.0)
        runtime_ok = (c_cf2 == 200) and (abs(runtime_val - test_ratio) < 1e-4)

        chk_res = ctx.transport.run_ssh(
            f"cat {ctx.transport.config.remote_dir}/drone_system/config/drone_config_override.json 2>/dev/null || echo '{{}}'",
            timeout=6.0,
            log_cb=ctx.log,
        )
        file_ok = False
        try:
            import json as _json
            parsed = _json.loads(chk_res.stdout.strip() or "{}")
            file_ok = abs(float(parsed.get("detect_ratio", -1.0)) - test_ratio) < 1e-4
        except Exception:
            file_ok = False

        patch_idle_ok = (c_pt == 200) and runtime_ok and file_ok

        # Restore nilai awal via REST
        ctx.transport.rest_request("PATCH", "/config", json_body={"detect_ratio": orig_ratio}, timeout=5.0)

        # Negative test: payload invalid harus ditolak HTTP 400 VALIDATION_ERROR
        c_bad, b_bad = ctx.transport.rest_request("PATCH", "/config", json_body={"detect_ratio": -5.0}, timeout=5.0)
        neg_ok = (c_bad == 400) and isinstance(b_bad, dict) and (b_bad.get("success") is False)

        passed = gets_ok and patch_idle_ok and neg_ok
        summary = (
            f"GETs=({c_st},{c_cf},{c_fs}), PATCH_IDLE={c_pt} "
            f"(runtime={runtime_ok}, file={file_ok}), PATCH_INVALID={c_bad}"
        )
        metrics = [
            CheckMetric("GET /system/status, /config, /filter-schemas", "HTTP 200 OK" if gets_ok else "Gagal", passed=gets_ok),
            CheckMetric("PATCH /config (Runtime + JSON File)", f"HTTP {c_pt}" if patch_idle_ok else "Gagal", passed=patch_idle_ok),
            CheckMetric("Negative PATCH Invalid (400)", f"HTTP {c_bad}", passed=neg_ok),
        ]
        return HandlerOutcome(suggested_status="PASS" if passed else "FAIL", actual_summary=summary, metrics=metrics)


@register_handler("TC-INT-06B")
class TcInt06BHandler(BaseTestHandler):
    ui_mode = "auto"
    service_mode = "stopped"
    needs_config_backup = True

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        ctx.progress("Menjalankan live uvicorn HTTP server & DroneAudioSystem RECORDING untuk menguji HTTP 409 DRONE_BUSY...")
        code = r"""
import json as _json, shutil, socket, threading, time, urllib.error, urllib.request
import uvicorn
from drone_system.core.config_manager import get_global_config_manager
from drone_system.core.controller import DroneAudioSystem
from drone_system.config_api import create_app

with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]

cm = get_global_config_manager()
cm.update({"operation_mode": "OFFLINE"}, source="rest")
sys_obj = DroneAudioSystem()
app = create_app(cm, sys_obj)

srv_cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
server = uvicorn.Server(srv_cfg)
t = threading.Thread(target=server.run, daemon=True)
t.start()

deadline = time.monotonic() + 8.0
while not server.started and time.monotonic() < deadline:
    time.sleep(0.1)

sess_dir = None
status_code = 0
err_code = ""
ok_rec = False
try:
    ok_rec, _ = sys_obj.start_recording()
    sess_dir = sys_obj.current_session_dir
    if ok_rec:
        time.sleep(1.5)
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/config",
            data=_json.dumps({"detect_ratio": 0.25}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="PATCH",
        )
        try:
            with urllib.request.urlopen(req, timeout=5.0) as resp:
                status_code = resp.status
        except urllib.error.HTTPError as he:
            status_code = he.code
            body = _json.loads(he.read().decode("utf-8"))
            err_code = (body.get("error") or {}).get("code", "")
finally:
    if ok_rec:
        sys_obj.stop_and_process()
    server.should_exit = True
    t.join(timeout=3.0)
    if sess_dir:
        shutil.rmtree(sess_dir, ignore_errors=True)

print("MDI_JSON:" + _json.dumps({"ok_rec": ok_rec, "status_code": status_code, "err_code": err_code}))
"""
        res = ctx.transport.run_remote_python(code, timeout=35.0, log_cb=ctx.log)
        if res.exit_code != 0:
            return HandlerOutcome(suggested_status="FAIL", actual_summary=res.combined[:200], raw_log=res.combined)

        d = ctx.transport.extract_json_marker(res.stdout)
        ok = bool(d["ok_rec"]) and (d["status_code"] == 409) and (d["err_code"] == "DRONE_BUSY")
        summary = f"RECORDING={d['ok_rec']} -> Live HTTP PATCH={d['status_code']} ({d['err_code']})"
        return HandlerOutcome(
            suggested_status="PASS" if ok else "FAIL",
            actual_summary=summary,
            metrics=[
                CheckMetric("Live HTTP PATCH saat RECORDING", f"HTTP {d['status_code']} ({d['err_code']})", passed=ok),
            ],
        )
