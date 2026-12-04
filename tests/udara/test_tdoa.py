"""
[UT-TDOA-01..07] Unit tests for udara GCC-PHAT, cross-correlation, and pairwise TDOA.
"""

import numpy as np
import pytest

from drone_system.core.config_manager import get_global_config_manager
from drone_system.tdoa.tdoa import (
    calculate_all_tdoa,
    calculate_cross_correlation,
    calculate_tdoa_gcc_phat,
)
from tests.helpers.signal_factories import build_constant_multichannel, build_delayed_signals

pytestmark = pytest.mark.unit
FS = 48000


@pytest.fixture(autouse=True)
def reset_tdoa_method():
    cm = get_global_config_manager()
    cm.update({"tdoa_method": "gcc_phat"}, source="rest")
    yield
    cm.update({"tdoa_method": "eccct"}, source="rest")


def _make_signed_delay_pair(delay_samples: int, length: int = 4800) -> tuple[np.ndarray, np.ndarray]:
    if delay_samples >= 0:
        return build_delayed_signals(delay_samples=delay_samples, length=length, seed=42)
    s2, s1 = build_delayed_signals(delay_samples=-delay_samples, length=length, seed=42)
    return s1, s2


@pytest.mark.parametrize("delay_samples", [0, 12, 48, -24])
def test_when_known_sample_delay_given_then_gcc_phat_recovers_signed_tdoa(delay_samples):
    """UT-TDOA-01: GCC-PHAT recovers positive, negative, and zero lag with <=3 sample tolerance."""
    sig1, sig2 = _make_signed_delay_pair(delay_samples)
    expected = -delay_samples / FS

    tau = calculate_tdoa_gcc_phat(sig1, sig2, FS)

    assert tau == pytest.approx(expected, abs=3 / FS)


@pytest.mark.parametrize("delay_samples", [0, 16, -16])
def test_when_known_sample_delay_given_then_cross_correlation_recovers_signed_tdoa(delay_samples):
    """UT-TDOA-02: Time-domain cross-correlation matches GCC-PHAT sign convention."""
    sig1, sig2 = _make_signed_delay_pair(delay_samples, length=2400)
    expected = -delay_samples / FS

    tau = calculate_cross_correlation(sig1, sig2, FS)

    assert tau == pytest.approx(expected, abs=3 / FS)


@pytest.mark.parametrize(
    "total_cols,channel_indices,expected_pairs",
    [
        (8, [4, 5, 6, 7], 6),
        (10, [4, 5, 6, 7, 8, 9], 15),
    ],
)
def test_when_channels_provided_then_calculates_c_n_2_pairs_with_mic_keys(
    total_cols, channel_indices, expected_pairs
):
    """UT-TDOA-03: calculate_all_tdoa generates C(n,2) pairs keyed as mic{i}-mic{j}."""
    rng = np.random.default_rng(42)
    data = rng.normal(0.0, 0.2, (2400, total_cols))

    results = calculate_all_tdoa(data, FS, channel_indices=channel_indices)

    assert len(results) == expected_pairs
    assert "mic0-mic1" in results
    assert all(
        k.startswith("mic") and len(k.split("-")) == 2 and isinstance(v, float)
        for k, v in results.items()
    )


def test_when_all_channels_silent_then_all_pairwise_tdoa_are_zero():
    """UT-TDOA-04: Zero-energy multichannel input returns 0.0 for every pair without NaN."""
    silent_data = build_constant_multichannel(value=0.0, length=4800, n_channels=4)

    results = calculate_all_tdoa(silent_data, FS, channel_indices=[0, 1, 2, 3])

    assert len(results) == 6
    assert all(v == 0.0 for v in results.values())
