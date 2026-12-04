"""
Global pytest configuration for the unified `tests/` suite.
Provides:
- Pure-NumPy/SoundFile fallback for `librosa` when running on headless/Windows machines.
- Offscreen Qt environment and shared session-scoped `qapp` fixture for GUI tests.
- Canonical path fixture for static read-only test fixtures.
"""

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

TESTS_ROOT = Path(__file__).resolve().parent
REPO_ROOT = TESTS_ROOT.parent
FIXTURES_DIR = TESTS_ROOT / "fixtures"


def _install_librosa_fallback() -> None:
    if "librosa" in sys.modules:
        return
    try:
        import librosa  # noqa: F401
        return
    except ImportError:
        pass

    def _load(path, sr=None, mono=True):
        data, file_sr = sf.read(path, dtype="float32", always_2d=False)
        if mono and data.ndim > 1:
            data = np.mean(data, axis=1)
        return data, int(file_sr)

    def _rms(y=None, S=None, frame_length=2048, hop_length=512, center=True):
        arr = np.asarray(y, dtype=float)
        if center:
            pad = frame_length // 2
            arr = np.pad(arr, (pad, pad), mode="constant")
        if len(arr) < frame_length:
            arr = np.pad(arr, (0, frame_length - len(arr)), mode="constant")
        n_frames = 1 + (len(arr) - frame_length) // hop_length
        frames = np.lib.stride_tricks.sliding_window_view(arr, frame_length)[::hop_length][:n_frames]
        rms_vals = np.sqrt(np.mean(frames ** 2, axis=1))
        return rms_vals.reshape(1, -1)

    def _frames_to_time(frames, sr=48000, hop_length=512):
        return np.asarray(frames, dtype=float) * (float(hop_length) / float(sr))

    sys.modules["librosa"] = SimpleNamespace(
        load=_load,
        frames_to_time=_frames_to_time,
        feature=SimpleNamespace(rms=_rms),
    )


_install_librosa_fallback()


@pytest.fixture(scope="session")
def qapp():
    """Shared offscreen QApplication instance for PySide6 GUI tests."""
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    """Return path to read-only static fixtures directory."""
    return FIXTURES_DIR
