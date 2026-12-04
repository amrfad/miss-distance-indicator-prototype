"""
[UT-DSP-04..08] Unit tests for udara audio noise filters and filter_registry.
"""

import numpy as np
import pytest

from drone_system.tdoa.builtin_filters.comb_notch import CombNotchFilter
from drone_system.tdoa.builtin_filters.passthrough import PassthroughFilter
from drone_system.tdoa.filter_registry import get_method_class
from tests.helpers.signal_factories import build_sine_wave

pytestmark = pytest.mark.unit
FS = 48000


def test_when_comb_notch_applied_to_mixed_signal_then_attenuates_harmonic_and_preserves_target():
    """UT-DSP-04: CombNotch attenuates engine harmonic (>99%) while preserving passband target."""
    filt = CombNotchFilter(rpm=6000.0, notch_bw=40.0, f_lo=1500.0, f_hi=6000.0)
    _, engine_tone = build_sine_wave(freq=2000.0, duration=0.5, fs=FS)
    _, target_tone = build_sine_wave(freq=3500.0, duration=0.5, fs=FS)
    combined = engine_tone + target_tone

    filtered = filt.apply(combined, FS)
    freqs = np.fft.rfftfreq(len(combined), 1.0 / FS)
    fft_orig = np.abs(np.fft.rfft(combined))
    fft_filt = np.abs(np.fft.rfft(filtered))

    idx_2000 = int(np.argmin(np.abs(freqs - 2000.0)))
    idx_3500 = int(np.argmin(np.abs(freqs - 3500.0)))
    assert fft_filt[idx_2000] < 0.01 * fft_orig[idx_2000]
    assert fft_filt[idx_3500] / fft_orig[idx_3500] == pytest.approx(1.0, abs=0.05)


def test_when_target_tone_in_passband_then_comb_notch_preserves_rms_energy():
    """UT-DSP-05: Pure passband signal retains RMS energy within 5% after CombNotch."""
    filt = CombNotchFilter(rpm=6000.0, notch_bw=40.0, f_lo=1500.0, f_hi=6000.0)
    _, target_tone = build_sine_wave(freq=3500.0, duration=0.5, fs=FS)

    filtered = filt.apply(target_tone, FS)
    orig_rms = float(np.sqrt(np.mean(target_tone**2)))
    filt_rms = float(np.sqrt(np.mean(filtered**2)))

    assert filt_rms == pytest.approx(orig_rms, rel=0.05)


def test_when_multichannel_2d_input_then_comb_notch_preserves_shape_and_dtype():
    """UT-DSP-06: 2D multichannel arrays keep exact shape and dtype through filter."""
    rng = np.random.default_rng(42)
    data_2d = rng.normal(0.0, 1.0, (2400, 6)).astype(np.float32)
    filt = CombNotchFilter(rpm=4000.0)

    filtered = filt.apply(data_2d, FS)

    assert filtered.shape == data_2d.shape
    assert filtered.dtype == data_2d.dtype


def test_when_unknown_filter_requested_then_registry_falls_back_gracefully():
    """UT-DSP-07: Unknown filter key falls back to default filter class without raising."""
    filter_cls = get_method_class("non_existent_custom_filter_xyz")
    assert filter_cls is not None
    assert callable(getattr(filter_cls, "apply", None))


def test_when_passthrough_filter_applied_then_output_matches_input():
    """UT-DSP-08: PassthroughFilter returns signal unaltered."""
    filt = PassthroughFilter()
    signal = np.linspace(-1.0, 1.0, 1000, dtype=float)

    output = filt.apply(signal, FS)

    np.testing.assert_array_equal(output, signal)
