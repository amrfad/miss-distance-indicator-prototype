"""
[UT-TDOA-05..12] Unit tests for udara ECCCT envelope TDOA & closure tuning.
"""

import numpy as np
import pytest

from drone_system.core.config_manager import get_global_config_manager
from drone_system.tdoa.eccct import (
    boxcar_smooth,
    closure_tune,
    cross_correlation_envelope_tdoa,
    extract_envelope_curves,
)
from drone_system.tdoa.tdoa import calculate_all_tdoa, calculate_all_tdoa_eccct
from tests.helpers.signal_factories import build_gaussian_pulse

pytestmark = pytest.mark.unit
FS = 48000


@pytest.fixture(autouse=True)
def reset_global_config():
    cm = get_global_config_manager()
    cm.update({"tdoa_method": "eccct"}, source="rest")
    yield
    cm.update({"tdoa_method": "eccct"}, source="rest")


def test_when_constant_signal_smoothed_then_boxcar_preserves_length_and_dc_value():
    """UT-TDOA-05: Boxcar smoother preserves length and steady-state unit amplitude."""
    x = np.ones(100)
    smoothed = boxcar_smooth(x, width_s=0.002, fs=FS)
    assert len(smoothed) == 100
    assert smoothed[50] == pytest.approx(1.0, abs=1e-5)


def test_when_multichannel_pulse_extracted_then_envelope_decimates_and_normalizes():
    """UT-TDOA-06: Envelope extraction decimates by `dec`, normalizes <=1.0, preserves channel order."""
    n_samples, n_channels, dec = 4800, 6, 10
    signals = np.zeros((n_samples, n_channels))
    signals[1000:1500, 0] = 1.0
    signals[1020:1520, 1] = 0.8

    env = extract_envelope_curves(signals, fs=FS, smooth_ms=2.0, dec=dec)

    expected_len = len(signals[::dec, 0])
    assert env.shape == (n_channels, expected_len)
    assert np.max(env) <= 1.000001
    assert np.max(env[0]) > np.max(env[1])


def test_when_subbin_delay_given_to_eccct_then_estimates_accurately():
    """UT-TDOA-07: Parabolic sub-bin refinement recovers fractional decimated delay."""
    dec = 10
    delay_dec_samples = 5.25
    expected_tau = -delay_dec_samples * dec / FS
    e1 = build_gaussian_pulse(delay_samples=0.0, length=400)
    e2 = build_gaussian_pulse(delay_samples=delay_dec_samples, length=400)

    tau, _ = cross_correlation_envelope_tdoa(e1, e2, fs=FS, dec=dec)

    assert tau == pytest.approx(expected_tau, abs=0.5 * dec / FS)


@pytest.mark.parametrize(
    "num_mics,noisy_tdoa",
    [
        (3, {(0, 1): 0.0010, (0, 2): 0.0040, (1, 2): 0.0020}),
        (
            4,
            {
                (0, 1): 0.0010,
                (0, 2): 0.0040,
                (1, 2): 0.0020,
                (0, 3): 0.0015,
                (1, 3): 0.0005,
                (2, 3): -0.0015,
            },
        ),
    ],
)
def test_when_inconsistent_tdoa_given_to_closure_tune_then_residual_decreases(num_mics, noisy_tdoa):
    """UT-TDOA-08: Closure tuning suppresses loop-closure triangle inconsistency."""
    _, r0, r1 = closure_tune(noisy_tdoa, num_mics=num_mics, max_iter=50)
    assert r1 <= r0
    assert r1 < 1e-4


@pytest.mark.parametrize(
    "total_cols,active_indices,expected_pairs",
    [
        (4, [0, 1, 2, 3], 6),
        (8, [2, 3, 4, 5, 6, 7], 15),
    ],
)
def test_when_eccct_pairwise_called_then_returns_c_n_2_pairs(total_cols, active_indices, expected_pairs):
    """UT-TDOA-09: calculate_all_tdoa_eccct produces C(N,2) formatted mic pairs."""
    rng = np.random.default_rng(42)
    data = rng.normal(0.0, 0.1, (2400, total_cols))

    results = calculate_all_tdoa_eccct(data, FS, channel_indices=active_indices)

    assert len(results) == expected_pairs
    assert "mic0-mic1" in results


def test_when_config_method_is_eccct_then_calculate_all_tdoa_routes_to_eccct():
    """UT-TDOA-10: Default tdoa_method='eccct' routes calculate_all_tdoa through ECCCT."""
    rng = np.random.default_rng(42)
    data = rng.normal(0.0, 0.1, (2400, 6))

    results = calculate_all_tdoa(data, FS)

    assert len(results) == 15
    assert "mic4-mic5" in results
