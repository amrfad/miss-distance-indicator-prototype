"""
Signal data factories for automated testing.
Provides clean, deterministic synthetic signals without complex branching.
"""

import numpy as np

FS_DEFAULT = 48000


def build_impulse_signal(
    length: int = 4800, impulse_index: int = 1000, amplitude: float = 1.0
) -> np.ndarray:
    """Create a 1D signal with a single impulse."""
    sig = np.zeros(length, dtype=float)
    sig[impulse_index] = amplitude
    return sig


def build_delayed_signals(
    delay_samples: int, length: int = 4800, seed: int = 42
) -> tuple[np.ndarray, np.ndarray]:
    """
    Create a pair of signals where sig2 is sig1 delayed by delay_samples.
    Uses positive delay only for predictable flat logic.
    """
    rng = np.random.default_rng(seed)
    noise = rng.normal(0.0, 1.0, length)
    sig1 = noise.copy()
    sig2 = np.zeros(length, dtype=float)
    sig2[delay_samples:] = noise[: length - delay_samples]
    return sig1, sig2


def build_constant_multichannel(
    value: float = 0.0, length: int = 4800, n_channels: int = 4
) -> np.ndarray:
    """Create a 2D multichannel array with a constant value."""
    return np.full((length, n_channels), value, dtype=float)


def build_gaussian_pulse(
    delay_samples: float = 0.0, length: int = 400, sigma: float = 15.0
) -> np.ndarray:
    """Create a 1D Gaussian pulse centered at delay_samples."""
    t = np.arange(-length // 2, length // 2, dtype=float)
    return np.exp(-0.5 * ((t - delay_samples) / sigma) ** 2)


def build_sine_wave(
    freq: float, duration: float = 0.5, fs: int = FS_DEFAULT
) -> tuple[np.ndarray, np.ndarray]:
    """Generate time array and sine wave of specific frequency."""
    n_samples = int(duration * fs)
    t = np.linspace(0, duration, n_samples, endpoint=False)
    sig = np.sin(2 * np.pi * freq * t)
    return t, sig
