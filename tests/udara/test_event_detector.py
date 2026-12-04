"""
[UT-DSP-09..14] Black-box unit tests for udara EventDetector using real WAV inputs.
"""

from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from drone_system.audio.detector import EventDetector
from drone_system.core.config_manager import get_global_config_manager

pytestmark = pytest.mark.unit
FS = 48000


@pytest.fixture(autouse=True)
def reset_detector_config():
    cm = get_global_config_manager()
    cm.reset("all")
    yield
    cm.reset("all")


def _write_multimic_burst_wavs(
    folder: Path,
    duration_sec: float,
    bursts: list[tuple[float, float, float]],
    n_mics: int = 2,
    noise_amp: float = 0.002,
) -> None:
    """Write deterministic *_filtered.wav channel files containing amplitude bursts."""
    rng = np.random.default_rng(123)
    n_samples = int(duration_sec * FS)
    t = np.arange(n_samples) / FS
    carrier = np.sin(2 * np.pi * 1500.0 * t)

    for ch in range(n_mics):
        sig = rng.normal(0.0, noise_amp, n_samples)
        for start_s, end_s, amp in bursts:
            s_idx = int(start_s * FS)
            e_idx = min(n_samples, int(end_s * FS))
            sig[s_idx:e_idx] += amp * carrier[s_idx:e_idx]
        sf.write(str(folder / f"mic{ch}_filtered.wav"), sig.astype(np.float32), FS)


def test_when_empty_folder_scanned_then_returns_empty_list(tmp_path):
    """UT-DSP-09: Empty recording folder produces no events."""
    detector = EventDetector()
    assert detector.detect_events(str(tmp_path)) == []


def test_when_valid_burst_after_ignore_time_then_detects_exact_window(tmp_path):
    """UT-DSP-10: Single burst after ignore_time is detected within accurate time bounds."""
    _write_multimic_burst_wavs(tmp_path, duration_sec=2.5, bursts=[(1.0, 1.5, 0.8)])
    detector = EventDetector()
    detector.update_parameters(ignore_time=0.5, min_duration=0.25)

    events = detector.detect_events(str(tmp_path))

    assert len(events) == 1
    assert events[0][0] == pytest.approx(1.0, abs=0.05)
    assert events[0][1] == pytest.approx(1.5, abs=0.05)


def test_when_burst_occurs_inside_ignore_time_then_ignored(tmp_path):
    """UT-DSP-11: Energy solely inside initial ignore_time window is suppressed."""
    _write_multimic_burst_wavs(
        tmp_path,
        duration_sec=2.5,
        bursts=[(0.05, 0.35, 0.9), (1.20, 1.60, 0.9)],
    )
    detector = EventDetector()
    detector.update_parameters(ignore_time=0.5, min_duration=0.20)

    events = detector.detect_events(str(tmp_path))

    assert len(events) == 1
    assert events[0][0] >= 1.1


def test_when_two_bursts_closer_than_max_gap_then_merged_into_one(tmp_path):
    """UT-DSP-12: Two adjacent bursts separated by < max_gap fuse into one event."""
    _write_multimic_burst_wavs(
        tmp_path,
        duration_sec=2.5,
        bursts=[(0.80, 1.00, 0.8), (1.05, 1.30, 0.8)],
    )
    detector = EventDetector()
    detector.update_parameters(ignore_time=0.3, max_gap=0.15, min_duration=0.20)

    events = detector.detect_events(str(tmp_path))

    assert len(events) == 1
    assert events[0][0] == pytest.approx(0.80, abs=0.05)
    assert events[0][1] == pytest.approx(1.30, abs=0.05)


def test_when_two_bursts_further_than_max_gap_then_kept_separate(tmp_path):
    """UT-DSP-13: Two bursts separated by > max_gap remain distinct events."""
    _write_multimic_burst_wavs(
        tmp_path,
        duration_sec=3.0,
        bursts=[(0.70, 1.05, 0.8), (1.60, 1.95, 0.8)],
    )
    detector = EventDetector()
    detector.update_parameters(ignore_time=0.3, max_gap=0.10, min_duration=0.20)

    events = detector.detect_events(str(tmp_path))

    assert len(events) == 2
    assert events[0][1] < events[1][0]


def test_when_short_or_weak_spike_alongside_main_burst_then_filtered_out(tmp_path):
    """UT-DSP-14: Sub-min_duration spike and sub-filter_ratio burst are both rejected."""
    _write_multimic_burst_wavs(
        tmp_path,
        duration_sec=3.0,
        bursts=[
            (0.60, 0.65, 0.9),  # 0.05s: terlalu singkat (< min_duration 0.25s)
            (1.10, 1.45, 0.25), # terlalu lemah (< filter_ratio 0.50 terhadap 0.9)
            (2.00, 2.40, 0.9),  # valid
        ],
    )
    detector = EventDetector()
    detector.update_parameters(
        ignore_time=0.3, min_duration=0.25, detect_ratio=0.15, filter_ratio=0.50
    )

    events = detector.detect_events(str(tmp_path))

    assert len(events) == 1
    assert events[0][0] == pytest.approx(2.00, abs=0.05)
