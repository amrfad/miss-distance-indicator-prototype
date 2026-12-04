"""
Handlers for Category 2: Mikrofon & Channel (TC-MIC-01 .. TC-MIC-05).

Mencakup:
- TC-MIC-01 (Otomatis): Perekaman 5s & ekstraksi 6 channel mono WAV.
- TC-MIC-02 (Semi-Manual Acoustic): Uji Hening (Dead Mic, Noise Floor, DC Offset, & Hum 50Hz).
- TC-MIC-03 (Semi-Manual Tap Wizard): Verifikasi mapping fisik mic0..mic5 satu per satu.
- TC-MIC-04 (Semi-Manual Acoustic): Uji Dynamic Range & Anti-Clipping (tepukan di 2s & 4s).
- TC-MIC-05 (Semi-Manual Acoustic): Sinkronisasi waktu antar-channel (1 tepukan di tengah).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from ..core.models import CheckMetric, HandlerOutcome, MicChannelStat
from .base import BaseTestHandler, HandlerContext, register_handler


def compute_envelope_lag_ms(
    ref_sig: np.ndarray,
    target_sig: np.ndarray,
    sr: int,
    max_lag_ms: float = 25.0,
) -> float:
    """
    Hitung lag waktu kedatangan amplop (rectified envelope) target_sig relatif terhadap ref_sig (ms).
    Positif berarti target_sig datang lebih lambat daripada ref_sig.
    """
    if sr <= 0 or len(ref_sig) == 0 or len(target_sig) == 0:
        return 0.0
    n = min(len(ref_sig), len(target_sig))
    env_ref = np.abs(ref_sig[:n].astype(np.float64))
    env_tgt = np.abs(target_sig[:n].astype(np.float64))
    env_ref -= np.mean(env_ref)
    env_tgt -= np.mean(env_tgt)
    if np.all(env_ref == 0.0) or np.all(env_tgt == 0.0):
        return 0.0

    nfft = 1 << (2 * n - 1).bit_length()
    cc = np.fft.irfft(np.fft.rfft(env_tgt, n=nfft) * np.conj(np.fft.rfft(env_ref, n=nfft)), n=nfft)
    max_lag_samples = min(n - 1, max(1, int(round((max_lag_ms / 1000.0) * sr))))

    # Lag positif = target tertinggal di indeks 0..max_lag_samples; lag negatif di akhir array
    pos_part = cc[: max_lag_samples + 1]
    neg_part = cc[-max_lag_samples:]
    candidates = np.concatenate([neg_part, pos_part])
    best_idx = int(np.argmax(candidates))
    lag_samples = best_idx - max_lag_samples
    return round(float(lag_samples * 1000.0 / sr), 3)


REMOTE_CAPTURE_AND_ANALYZE_SCRIPT = r"""
import os, shutil, subprocess
import numpy as np
import soundfile as sf
from drone_system.audio.processor import AudioProcessor
from drone_system.core.config import DEVICE_PROFILES, get_take_indices
from drone_system.core.config_manager import get_global_config_manager

duration = int(ARGS.get("duration", 5))
work_dir = ARGS.get("work_dir", "/tmp/mdi_test_mic")
cleanup = bool(ARGS.get("cleanup", True))

shutil.rmtree(work_dir, ignore_errors=True)
os.makedirs(work_dir, exist_ok=True)

def _envelope_lag_ms(ref_sig, tgt_sig, sr, max_lag_ms=25.0):
    n = min(len(ref_sig), len(tgt_sig))
    if sr <= 0 or n == 0:
        return 0.0
    e_ref = np.abs(ref_sig[:n].astype(np.float64))
    e_tgt = np.abs(tgt_sig[:n].astype(np.float64))
    e_ref -= np.mean(e_ref)
    e_tgt -= np.mean(e_tgt)
    if np.all(e_ref == 0.0) or np.all(e_tgt == 0.0):
        return 0.0
    nfft = 1 << (2 * n - 1).bit_length()
    cc = np.fft.irfft(np.fft.rfft(e_tgt, n=nfft) * np.conj(np.fft.rfft(e_ref, n=nfft)), n=nfft)
    max_s = min(n - 1, max(1, int(round((max_lag_ms / 1000.0) * sr))))
    cand = np.concatenate([cc[-max_s:], cc[: max_s + 1]])
    lag_s = int(np.argmax(cand)) - max_s
    return round(float(lag_s * 1000.0 / sr), 3)

try:
    cfg = get_global_config_manager().get_config()
    profile_name = cfg.get("device_profile", "H8")
    prof = DEVICE_PROFILES.get(profile_name, DEVICE_PROFILES["H8"])
    num_mics_h8 = int(cfg.get("num_mics_h8", 6))
    take_indices = list(get_take_indices(profile_name, num_mics_h8=num_mics_h8))

    # Gunakan arecord_device dari config secara ketat (tanpa silent override)
    dev = cfg.get("arecord_device", "hw:2,0")

    raw_wav = os.path.join(work_dir, "raw.wav")
    sr = int(cfg.get("sample_rate", 48000))
    fmt = prof["format"]
    ch = int(prof["channels"])
    bytes_per_sample = {"S16_LE": 2, "S24_3LE": 3, "S32_LE": 4}.get(fmt, 3)
    expected_raw_bytes = int(sr * ch * bytes_per_sample * duration)

    cmd = ["arecord", "-D", dev, "-f", fmt, "-r", str(sr), "-c", str(ch), "-d", str(duration), raw_wav]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"arecord gagal ({proc.returncode}): {proc.stderr.strip()}")

    raw_size = os.path.getsize(raw_wav) if os.path.exists(raw_wav) else 0
    ap = AudioProcessor(output_format=fmt)
    orig_files, data, actual_sr, actual_dur = ap.extract_channels(
        raw_wav, work_dir, sr_override=sr, channel_indices=take_indices
    )

    channels_report = []
    ref_sig = None
    for idx, ch_phys in enumerate(take_indices):
        mic_name = f"mic{idx}"
        fpath = os.path.join(work_dir, f"{mic_name}_original.wav")
        exists = os.path.exists(fpath)
        info = sf.info(fpath) if exists else None
        sig, _ = sf.read(fpath, dtype="float32") if exists else (np.zeros(1, dtype=np.float32), sr)
        if idx == 0:
            ref_sig = sig

        rms = float(np.sqrt(np.mean(sig ** 2)))
        rms_db = float(20.0 * np.log10(max(rms, 1e-12)))
        peak = float(np.max(np.abs(sig)))
        dc = float(np.mean(sig))
        clipped_samples = int(np.sum(np.abs(sig) >= 0.99))

        # Estimasi noise floor & frame RMS puncak (50ms) untuk hitung SNR RMS-to-RMS dan jumlah impuls
        frame_len = max(1, int(0.05 * actual_sr))
        n_frames = len(sig) // frame_len
        if n_frames >= 4:
            frames = sig[: n_frames * frame_len].reshape(n_frames, frame_len)
            f_rms = np.sqrt(np.mean(frames ** 2, axis=1))
            noise_rms = float(np.percentile(f_rms, 20))
            peak_frame_rms = float(np.max(f_rms))
            imp_thresh = max(noise_rms * 4.0, 0.008)
            imp_count = 0
            last_imp = -100
            for fi, fv in enumerate(f_rms):
                if fv >= imp_thresh and (fi - last_imp) >= 10:
                    imp_count += 1
                    last_imp = fi
        else:
            noise_rms = rms
            peak_frame_rms = rms
            imp_count = 0
        snr_db = float(20.0 * np.log10(max(peak_frame_rms, 1e-12) / max(noise_rms, 1e-12)))

        # Cek rasio energi 50Hz & 100Hz (power-line hum) relatif terhadap total spektrum
        spectrum = np.abs(np.fft.rfft(sig - dc)) ** 2
        freqs = np.fft.rfftfreq(len(sig), d=1.0 / actual_sr)
        total_pow = float(np.sum(spectrum)) + 1e-20
        hum_mask = ((freqs >= 48.0) & (freqs <= 52.0)) | ((freqs >= 98.0) & (freqs <= 102.0))
        hum_pow = float(np.sum(spectrum[hum_mask]))
        hum_ratio_db = float(10.0 * np.log10(max(hum_pow / total_pow, 1e-12)))

        lag_ms = _envelope_lag_ms(ref_sig, sig, actual_sr) if ref_sig is not None else 0.0

        channels_report.append({
            "mic_name": mic_name,
            "ch_idx": int(ch_phys),
            "exists": exists,
            "wav_channels": info.channels if info else 0,
            "wav_sr": info.samplerate if info else 0,
            "wav_subtype": info.subtype if info else "",
            "wav_duration": round(float(info.duration), 3) if info else 0.0,
            "rms": rms,
            "rms_dbfs": round(rms_db, 2),
            "peak": round(peak, 5),
            "dc_offset": round(dc, 6),
            "clipped_samples": clipped_samples,
            "snr_db": round(snr_db, 2),
            "impulse_count": imp_count,
            "hum_ratio_db": round(hum_ratio_db, 2),
            "arrival_ms": lag_ms,
        })
finally:
    if cleanup:
        shutil.rmtree(work_dir, ignore_errors=True)

print("MDI_JSON:" + json.dumps({
    "device": dev,
    "profile": profile_name,
    "format": fmt,
    "raw_size_bytes": raw_size,
    "expected_raw_bytes": expected_raw_bytes,
    "raw_size_mb": round(raw_size / (1024 * 1024), 2),
    "expected_mics": len(take_indices),
    "extracted_count": len(orig_files),
    "sample_rate": actual_sr,
    "duration": round(float(actual_dur), 3),
    "channels": channels_report,
}))
"""


def _build_mic_stats(ch_list: list[dict[str, Any]], statuses: dict[str, str] | None = None) -> list[MicChannelStat]:
    out: list[MicChannelStat] = []
    for c in ch_list:
        mname = c["mic_name"]
        out.append(
            MicChannelStat(
                mic_name=mname,
                ch_idx=c["ch_idx"],
                rms_dbfs=c["rms_dbfs"],
                peak=c["peak"],
                dc_offset=c["dc_offset"],
                snr_db=c.get("snr_db"),
                hum_ratio_db=c.get("hum_ratio_db"),
                arrival_ms=c.get("arrival_ms"),
                status=(statuses or {}).get(mname, "OK"),
            )
        )
    return out


@register_handler("TC-MIC-01")
class TcMic01Handler(BaseTestHandler):
    ui_mode = "auto"
    service_mode = "stopped"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        ctx.progress("Merekam 5 detik multi-channel & mengekstrak ke mic0..mic5 WAV...")
        res = ctx.transport.run_remote_python(
            REMOTE_CAPTURE_AND_ANALYZE_SCRIPT,
            timeout=30.0,
            log_cb=ctx.log,
            args={"duration": 5, "work_dir": "/tmp/t_mic01", "cleanup": True},
        )
        if res.exit_code != 0:
            return HandlerOutcome(
                suggested_status="FAIL",
                actual_summary=f"Ekstraksi gagal: {res.combined[:200]}",
                raw_log=res.combined,
            )

        d = ctx.transport.extract_json_marker(res.stdout)
        chs = d["channels"]
        exp_n = d["expected_mics"]
        exp_subtype = {"S16_LE": "PCM_16", "S24_3LE": "PCM_24", "S32_LE": "PCM_32"}.get(d.get("format", "S24_3LE"), "PCM_24")
        raw_ok = d["raw_size_bytes"] >= (0.80 * d["expected_raw_bytes"])
        count_ok = len(chs) == exp_n and all(c["exists"] for c in chs)
        mono_sr_ok = all(
            c["wav_channels"] == 1 and c["wav_sr"] == d["sample_rate"] and c["wav_subtype"] == exp_subtype
            for c in chs
        )
        dur_ok = all(abs(c["wav_duration"] - 5.0) <= 0.15 for c in chs)

        passed = raw_ok and count_ok and mono_sr_ok and dur_ok
        subtypes = sorted({c["wav_subtype"] for c in chs})
        summary = (
            f"raw.wav={d['raw_size_mb']:.2f} MB, files={len(chs)}/{exp_n}, "
            f"mono/{d['sample_rate']}Hz/{','.join(subtypes)} (exp {exp_subtype}), dur={d['duration']:.2f}s"
        )
        metrics = [
            CheckMetric("Ukuran raw.wav (>=80% teoritis)", f"{d['raw_size_mb']:.2f} MB", passed=raw_ok),
            CheckMetric("Jumlah File WAV", f"{len(chs)}/{exp_n} file", passed=count_ok),
            CheckMetric(f"Mono / {d['sample_rate']}Hz / {exp_subtype}", f"1ch @ {','.join(subtypes)}", passed=mono_sr_ok),
            CheckMetric("Durasi Rekaman (5.0 ±0.15s)", f"{d['duration']:.2f} s", passed=dur_ok),
        ]
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=metrics,
            mic_stats=_build_mic_stats(chs),
        )


@register_handler("TC-MIC-02")
class TcMic02Handler(BaseTestHandler):
    ui_mode = "semi_acoustic"
    service_mode = "stopped"
    record_duration_sec = 5
    prompt_banner = "JAGA RUANGAN TETAP HENING SELAMA 5 DETIK PEREKAMAN!"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        ctx.progress("Merekam 5 detik kondisi hening & menganalisis noise floor / dead mic / DC / hum...")
        res = ctx.transport.run_remote_python(
            REMOTE_CAPTURE_AND_ANALYZE_SCRIPT,
            timeout=25.0,
            log_cb=ctx.log,
            args={"duration": 5, "work_dir": "/tmp/mdi_test_mic02", "cleanup": True},
        )
        if res.exit_code != 0:
            return HandlerOutcome(suggested_status="FAIL", actual_summary=res.combined[:200], raw_log=res.combined)

        d = ctx.transport.extract_json_marker(res.stdout)
        chs = d["channels"]

        # Deteksi dead/unplugged mic konsisten dengan diagnostics CHK-06 (rms <= 1e-5 atau <= -85 dBFS)
        rms_dbs = [c["rms_dbfs"] for c in chs]
        live_dbs = [v for v in rms_dbs if v > -85.0]
        median_db = float(sorted(live_dbs)[len(live_dbs) // 2]) if live_dbs else -100.0

        st_map: dict[str, str] = {}
        dead_mics: list[str] = []
        for c in chs:
            is_dead = (c["rms"] <= 1e-5) or (c["rms_dbfs"] <= -85.0) or ((median_db - c["rms_dbfs"]) > 20.0)
            if is_dead:
                dead_mics.append(c["mic_name"])
                st_map[c["mic_name"]] = "FAIL"
            elif c["peak"] >= 0.5 or abs(c["dc_offset"]) >= 0.01 or c["hum_ratio_db"] > -6.0:
                st_map[c["mic_name"]] = "WARN"
            else:
                st_map[c["mic_name"]] = "OK"

        no_dead = len(dead_mics) == 0
        no_clip = all(c["peak"] < 0.5 for c in chs)
        dc_ok = all(abs(c["dc_offset"]) < 0.01 for c in chs)
        spread_db = max(rms_dbs) - min(rms_dbs) if rms_dbs else 0.0
        spread_ok = spread_db <= 12.0
        max_hum_db = max((c["hum_ratio_db"] for c in chs), default=-99.0)
        hum_ok = max_hum_db < -6.0  # Hum 50/100Hz tidak mendominasi (>25% daya total)

        passed = no_dead and no_clip and dc_ok and spread_ok and hum_ok
        summary = (
            f"Dead={dead_mics or 'None'}, RMS=[{min(rms_dbs):.1f}..{max(rms_dbs):.1f} dBFS] "
            f"(spread {spread_db:.1f} dB), max|DC|={max(abs(c['dc_offset']) for c in chs):.5f}, "
            f"maxHumRatio={max_hum_db:.1f} dB"
        )
        metrics = [
            CheckMetric("Dead / Unplugged Mic", "0 mic mati" if no_dead else f"Mati: {', '.join(dead_mics)}", passed=no_dead),
            CheckMetric("Spread Noise Floor (<=12 dB)", f"{spread_db:.1f} dB", passed=spread_ok),
            CheckMetric("Peak Saat Hening (<0.5)", f"{max(c['peak'] for c in chs):.4f}", passed=no_clip),
            CheckMetric("DC Offset (|DC| < 0.01)", f"{max(abs(c['dc_offset']) for c in chs):.5f}", passed=dc_ok),
            CheckMetric("Bebas Dominasi Hum 50Hz", f"{max_hum_db:.1f} dB rel", passed=hum_ok),
        ]
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=metrics,
            mic_stats=_build_mic_stats(chs, st_map),
        )


@register_handler("TC-MIC-03")
class TcMic03Handler(BaseTestHandler):
    """
    Mendukung eksekusi per-mic (params={'target_mic_idx': k}) untuk 6-Step Tap Wizard!
    """
    ui_mode = "semi_tap_wizard"
    service_mode = "stopped"
    record_duration_sec = 3

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        target_idx = int(ctx.params.get("target_mic_idx", 0))
        target_name = f"mic{target_idx}"
        ctx.progress(f"Merekam 3 detik untuk ketukan pada {target_name}...")
        res = ctx.transport.run_remote_python(
            REMOTE_CAPTURE_AND_ANALYZE_SCRIPT,
            timeout=20.0,
            log_cb=ctx.log,
            args={"duration": 3, "work_dir": f"/tmp/mdi_tap_{target_idx}", "cleanup": True},
        )
        if res.exit_code != 0:
            return HandlerOutcome(suggested_status="FAIL", actual_summary=res.combined[:200], raw_log=res.combined)

        d = ctx.transport.extract_json_marker(res.stdout)
        chs = d["channels"]
        # Cari channel dengan peak tertinggi
        sorted_by_peak = sorted(chs, key=lambda x: x["peak"], reverse=True)
        winner = sorted_by_peak[0]
        runner_up = sorted_by_peak[1] if len(sorted_by_peak) > 1 else winner
        ratio_db = 20.0 * (
            __import__("math").log10(max(winner["peak"], 1e-9) / max(runner_up["peak"], 1e-9))
        )

        matched = (winner["mic_name"] == target_name) and (winner["peak"] > 0.01) and (ratio_db >= 4.0)
        st_map = {
            c["mic_name"]: ("OK" if c["mic_name"] == winner["mic_name"] and matched else ("FAIL" if c["mic_name"] == target_name and not matched else "OK"))
            for c in chs
        }
        summary = (
            f"Tap {target_name} -> Peak tertinggi di {winner['mic_name']} (ch{winner['ch_idx']}, "
            f"peak={winner['peak']:.3f}, margin +{ratio_db:.1f} dB vs {runner_up['mic_name']})"
        )
        return HandlerOutcome(
            suggested_status="PASS" if matched else "FAIL",
            actual_summary=summary,
            mic_stats=_build_mic_stats(chs, st_map),
            extra={
                "target_mic_idx": target_idx,
                "target_mic": target_name,
                "detected_mic": winner["mic_name"],
                "detected_ch": winner["ch_idx"],
                "peak": winner["peak"],
                "margin_db": round(ratio_db, 2),
                "matched": matched,
            },
        )


@register_handler("TC-MIC-04")
class TcMic04Handler(BaseTestHandler):
    ui_mode = "semi_acoustic"
    service_mode = "stopped"
    record_duration_sec = 5
    prompt_banner = "BERIKAN TEPUKAN TANGAN KERAS (~1 m DARI ARRAY) PADA DETIK KE-2 DAN KE-4!"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        ctx.progress("Merekam 5 detik uji impuls keras (Dynamic Range & Anti-Clipping)...")
        res = ctx.transport.run_remote_python(
            REMOTE_CAPTURE_AND_ANALYZE_SCRIPT,
            timeout=25.0,
            log_cb=ctx.log,
            args={"duration": 5, "work_dir": "/tmp/mdi_test_mic04", "cleanup": True},
        )
        if res.exit_code != 0:
            return HandlerOutcome(suggested_status="FAIL", actual_summary=res.combined[:200], raw_log=res.combined)

        d = ctx.transport.extract_json_marker(res.stdout)
        chs = d["channels"]

        snrs = [c["snr_db"] for c in chs]
        peaks = [c["peak"] for c in chs]
        clips = [c["clipped_samples"] for c in chs]
        impulses = [c.get("impulse_count", 0) for c in chs]
        peak_dbs = [20.0 * math.log10(max(p, 1e-9)) for p in peaks]
        gain_spread_db = max(peak_dbs) - min(peak_dbs) if peak_dbs else 0.0

        snr_ok = all(s >= 15.0 for s in snrs)
        impulses_ok = all(ic >= 2 for ic in impulses)
        no_clip = all(p < 0.99 and cl == 0 for p, cl in zip(peaks, clips))
        balance_ok = gain_spread_db <= 10.0

        st_map = {}
        for c in chs:
            if c["clipped_samples"] > 0 or c["peak"] >= 0.99 or c["snr_db"] < 15.0 or c.get("impulse_count", 0) < 2:
                st_map[c["mic_name"]] = "FAIL"
            else:
                st_map[c["mic_name"]] = "OK"

        passed = snr_ok and impulses_ok and no_clip and balance_ok
        summary = (
            f"MinSNR={min(snrs):.1f} dB (RMS), MinImpuls={min(impulses)}/2, "
            f"MaxPeak={max(peaks):.4f}, ClippedSamples={sum(clips)}, PeakSpread={gain_spread_db:.1f} dB"
        )
        metrics = [
            CheckMetric("SNR Impuls RMS (>= 15 dB)", f"Min {min(snrs):.1f} dB", passed=snr_ok),
            CheckMetric("2 Tepukan Terdeteksi", f"Min {min(impulses)} impuls", passed=impulses_ok),
            CheckMetric("Bebas Hard Clipping (<0.99)", f"Max Peak {max(peaks):.4f} ({sum(clips)} sat)", passed=no_clip),
            CheckMetric("Keseimbangan Gain Peak", f"Spread {gain_spread_db:.1f} dB", passed=balance_ok),
        ]
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=metrics,
            mic_stats=_build_mic_stats(chs, st_map),
        )


@register_handler("TC-MIC-05")
class TcMic05Handler(BaseTestHandler):
    ui_mode = "semi_acoustic"
    service_mode = "stopped"
    record_duration_sec = 5
    prompt_banner = "BERIKAN 1 TEPUKAN TAJAM TEPAT DI TITIK TENGAH ARRAY (JARAK SIMETRIS KE SEMUA MIC)!"

    def run(self, ctx: HandlerContext) -> HandlerOutcome:
        ctx.progress("Merekam 5 detik & menghitung selisih indeks sample puncak antar-channel...")
        res = ctx.transport.run_remote_python(
            REMOTE_CAPTURE_AND_ANALYZE_SCRIPT,
            timeout=25.0,
            log_cb=ctx.log,
            args={"duration": 5, "work_dir": "/tmp/mdi_test_mic05", "cleanup": True},
        )
        if res.exit_code != 0:
            return HandlerOutcome(suggested_status="FAIL", actual_summary=res.combined[:200], raw_log=res.combined)

        d = ctx.transport.extract_json_marker(res.stdout)
        chs = d["channels"]

        arrivals = [c["arrival_ms"] for c in chs]
        peaks = [c["peak"] for c in chs]
        impulse_present = min(peaks) > 0.015
        delta_ms = (max(arrivals) - min(arrivals)) if arrivals else 999.0

        # Toleransi posisi tangan di tengah ±2.5 ms berbasis envelope cross-correlation relatif ke mic0
        sync_tight = delta_ms <= 2.5
        passed = impulse_present and sync_tight

        summary = (
            f"Envelope lag spread={delta_ms:.2f} ms (min={min(arrivals):+.2f} ms, max={max(arrivals):+.2f} ms), "
            f"MinPeak={min(peaks):.3f}"
        )
        metrics = [
            CheckMetric("Impuls Terdeteksi di 6 Ch", f"Min Peak {min(peaks):.3f}", passed=impulse_present),
            CheckMetric("Sinkronisasi Amplop (<= 2.5 ms)", f"{delta_ms:.2f} ms", passed=sync_tight),
        ]
        return HandlerOutcome(
            suggested_status="PASS" if passed else "FAIL",
            actual_summary=summary,
            metrics=metrics,
            mic_stats=_build_mic_stats(chs),
        )
