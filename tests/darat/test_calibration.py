"""
[UT-SSL-14..20] Unit tests for darat microphone array geometric calibration engine.
"""

import json

import numpy as np
import pytest

from darat.localization.calibration_engine import (
    CalibrationSession,
    TDOA_PAIRS,
    compute_tdoa_residuals,
    pack_params,
    parse_tdoa_json,
    run_calibration,
    unpack_params,
)

pytestmark = pytest.mark.unit

GT_MICS = np.array(
    [
        [-1.58, 0.77, 0.09],
        [1.60, 0.77, 0.09],
        [-0.59, -0.92, -0.07],
        [0.59, -0.92, -0.05],
        [-0.50, -0.11, -0.16],
        [0.13, -0.01, -0.17],
    ],
    dtype=float,
)
SPEED_OF_SOUND = 343.0


def _synthetic_tdoa_map(source_pos: np.ndarray) -> dict[str, float]:
    return {
        f"mic{i}-mic{j}": float(
            (np.linalg.norm(source_pos - GT_MICS[i]) - np.linalg.norm(source_pos - GT_MICS[j]))
            / SPEED_OF_SOUND
        )
        for i, j in TDOA_PAIRS
    }


def test_when_pack_and_unpack_free18_called_then_roundtrips_all_coordinates():
    """UT-SSL-14: free_18 parameter packing preserves all 6x3 mic coordinates."""
    packed = pack_params(GT_MICS, mode="free_18")
    assert len(packed) == 18
    unpacked = unpack_params(packed, mode="free_18")
    np.testing.assert_allclose(unpacked, GT_MICS, atol=1e-12)


def test_when_pack_and_unpack_pin15_called_then_pins_mic1_to_origin():
    """UT-SSL-15: pin_origin_15 parameter packing reduces to 15 DOF with mic1 at origin."""
    packed = pack_params(GT_MICS, mode="pin_origin_15")
    assert len(packed) == 15
    unpacked = unpack_params(packed, mode="pin_origin_15")
    assert unpacked.shape == (6, 3)
    np.testing.assert_allclose(unpacked[1], [0.0, 0.0, 0.0])


def test_when_ground_truth_evaluated_then_tdoa_residuals_are_zero():
    """UT-SSL-16: Exact synthetic observations yield zero TDOA residual at ground-truth mic positions."""
    sources = [
        np.array([-3.75, 0.37, -0.47]),
        np.array([2.50, 1.80, 0.60]),
        np.array([0.00, -2.50, 1.00]),
        np.array([-1.50, 3.00, -1.20]),
    ]
    obs_list = [{"source_pos": s, "tdoa_median": _synthetic_tdoa_map(s)} for s in sources]

    residuals = compute_tdoa_residuals(
        pack_params(GT_MICS, mode="free_18"),
        obs_list,
        speed_of_sound=SPEED_OF_SOUND,
        mode="free_18",
    )

    np.testing.assert_allclose(residuals, 0.0, atol=1e-10)


def test_when_calibration_run_with_10cm_initial_error_then_converges_within_2cm():
    """UT-SSL-17: Least-squares calibration converges from 10cm perturbed initial guess to <2cm error."""
    rng = np.random.default_rng(123)
    sessions = []
    for idx in range(12):
        src = np.array([rng.uniform(-5, 5), rng.uniform(-5, 5), rng.uniform(-2, 3)])
        sessions.append(
            CalibrationSession(
                session_id=f"syn_{idx}",
                file_path=f"dummy_{idx}.json",
                source_pos=src,
                tdoa_median=_synthetic_tdoa_map(src),
                n_events=5,
            )
        )
    x0_noisy = GT_MICS + rng.normal(0.0, 0.10, size=GT_MICS.shape)

    res = run_calibration(
        sessions=sessions,
        initial_mic_positions=x0_noisy,
        speed_of_sound=SPEED_OF_SOUND,
        mode="free_18",
        loss="linear",
    )

    assert res.converged is True
    assert res.rms_residual_ms < 0.05
    np.testing.assert_allclose(res.mic_positions_array, GT_MICS, atol=0.02)


def test_when_sample_tdoa_fixture_parsed_then_computes_median_across_events(fixtures_dir):
    """UT-SSL-18: parse_tdoa_json parses all 15 pairs and computes exact per-pair median."""
    fixture_path = fixtures_dir / "sample_tdoa.json"
    src = np.array([1.5, -2.0, 0.5])

    sess = parse_tdoa_json(str(fixture_path), src)

    assert sess.session_id == "test_session_20250101_000000_abc123"
    assert sess.is_valid is True
    assert sess.n_events == 2
    assert len(sess.tdoa_median) == 15
    np.testing.assert_allclose(sess.source_pos, src)
    assert sess.tdoa_median["mic0-mic1"] == pytest.approx(float(np.median([-0.00215, 0.00310])), abs=1e-6)


def test_when_zero_events_json_parsed_then_marked_invalid(tmp_path):
    """UT-SSL-19: Empty events list produces an invalid CalibrationSession with empty TDOA map."""
    empty_json = tmp_path / "empty.json"
    empty_json.write_text(json.dumps({"session_id": "empty_sess", "events": []}), encoding="utf-8")

    sess = parse_tdoa_json(str(empty_json), [0.0, 0.0, 0.0])

    assert sess.session_id == "empty_sess"
    assert sess.n_events == 0
    assert sess.is_valid is False
    assert len(sess.tdoa_median) == 0


def test_when_calibration_called_with_only_invalid_sessions_then_raises_value_error():
    """UT-SSL-20: run_calibration rejects sessions containing zero valid observations."""
    sess = CalibrationSession(
        session_id="invalid",
        file_path="foo.json",
        source_pos=np.array([0, 0, 0]),
        tdoa_median={},
        n_events=0,
    )
    with pytest.raises(ValueError):
        run_calibration([sess])
