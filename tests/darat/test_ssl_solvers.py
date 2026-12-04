"""
[UT-SSL-01..15] Unit tests for darat SSL registry, Bucher-Misra, Rotating Multilat, 2D solvers, & output saving.
"""

import json

import numpy as np
import pytest

from darat.localization import ssl_registry
from darat.localization.builtin_ssl import bucher_misra, rotating_multilat
from darat.localization.process_json_tdoa import process_event_tdoa, save_results_to_file
from tests.helpers.tdoa_factories import (
    PROTOTYPE_MIC_POSITIONS,
    build_four_stations_with_ranges,
    build_ideal_tdoa,
)

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def setup_registry():
    ssl_registry.initialize()


class TestSSLRegistry:
    @pytest.mark.parametrize(
        "key",
        ["bucher_misra", "chan_ho", "pivot", "consensus", "rotating_multilat", "rotating_multilat_2d", "chan_ho_2d"],
    )
    def test_when_registry_initialized_then_builtin_method_is_discoverable(self, key):
        """UT-SSL-01: All built-in 3D and 2D SSL solvers register with non-empty display names."""
        entry = ssl_registry.get_method(key)
        assert entry is not None
        assert callable(entry.solve)
        assert isinstance(entry.display_name, str) and len(entry.display_name) > 0

    def test_when_default_key_queried_then_is_bucher_misra(self):
        """UT-SSL-02: Default SSL solver key remains 'bucher_misra'."""
        assert ssl_registry.get_default_key() == "bucher_misra"

    def test_when_unknown_method_queried_then_returns_none(self):
        """UT-SSL-03: Unknown SSL method key returns None instead of raising."""
        assert ssl_registry.get_method("method_yang_tidak_ada_xyz") is None


class TestBucherMisraSolver:
    def test_when_valid_4station_ranges_given_then_recovers_source_position(self):
        """UT-SSL-04: Bucher-Misra 4-station solver recovers synthetic 3D source accurately."""
        source_pos = [2.0, 3.0, 2.0]
        stations, ranges = build_four_stations_with_ranges(source_pos)

        sols = bucher_misra._solve_4station(stations, ranges)

        assert len(sols) >= 1
        errors = [float(np.linalg.norm(np.array(s) - np.array(source_pos))) for s in sols]
        assert min(errors) < 0.05

    @pytest.mark.parametrize(
        "points,eps,expected_sizes",
        [
            ([], 1.0, []),
            ([(1.0, 2.0, 3.0)], 1.0, [1]),
            ([(0.0, 0.0, 0.0), (0.5, 0.0, 0.0)], 1.0, [2]),
            ([(0.0, 0.0, 0.0), (5.0, 0.0, 0.0)], 1.0, [1, 1]),
            ([(10.0, 0.0, 0.0), (0.0, 0.0, 0.0), (0.1, 0.0, 0.0), (0.2, 0.0, 0.0)], 1.0, [3, 1]),
        ],
    )
    def test_when_candidate_solutions_clustered_then_groups_and_sorts_by_size_desc(
        self, points, eps, expected_sizes
    ):
        """UT-SSL-05: Spatial clustering merges within eps, splits beyond eps, and sorts largest first."""
        clusters = bucher_misra._cluster_solutions(points, eps=eps)
        assert [len(c) for c in clusters] == expected_sizes


class TestRotatingMultilat:
    SOURCE_POS = [3.0, 5.0, 4.0]
    BASE_CONFIG = {
        "speed_of_sound": 343.0,
        "multilat_min_mics": 5,
        "multilat_max_norm": 200.0,
        "multilat_aggregate": "median",
    }

    def test_when_ideal_tdoa_given_then_recovers_exact_3d_position(self):
        """UT-SSL-06: 5-Mic LOO Rotating Multilateration achieves <1mm error on ideal TDOA."""
        event_data = {"tdoa": build_ideal_tdoa(self.SOURCE_POS, PROTOTYPE_MIC_POSITIONS)}

        est_pos, n_subsets, _ = rotating_multilat.solve(event_data, PROTOTYPE_MIC_POSITIONS, self.BASE_CONFIG)

        assert est_pos is not None and len(est_pos) == 3
        assert n_subsets == 6  # C(6, 5) = 6
        assert np.linalg.norm(np.array(est_pos) - np.array(self.SOURCE_POS)) < 1e-3

    def test_when_single_pair_has_extreme_outlier_then_median_rejects_outlier(self):
        """UT-SSL-07: Median aggregation across LOO subsets resists a 20ms corrupted TDOA pair."""
        noisy_tdoa = build_ideal_tdoa(self.SOURCE_POS, PROTOTYPE_MIC_POSITIONS)
        noisy_tdoa["mic0-mic1"] += 0.020

        est_pos, _, _ = rotating_multilat.solve({"tdoa": noisy_tdoa}, PROTOTYPE_MIC_POSITIONS, self.BASE_CONFIG)

        assert est_pos is not None
        assert np.linalg.norm(np.array(est_pos) - np.array(self.SOURCE_POS)) < 0.05

    def test_when_gaussian_jitter_50us_added_then_error_stays_bounded(self):
        """UT-SSL-08: Rotating Multilateration remains within 5.0m under 50us Gaussian jitter."""
        rng = np.random.default_rng(42)
        ideal = build_ideal_tdoa(self.SOURCE_POS, PROTOTYPE_MIC_POSITIONS)
        noisy = {k: v + float(rng.normal(0.0, 50e-6)) for k, v in ideal.items()}

        est_pos, _, _ = rotating_multilat.solve({"tdoa": noisy}, PROTOTYPE_MIC_POSITIONS, self.BASE_CONFIG)

        assert est_pos is not None
        assert np.linalg.norm(np.array(est_pos) - np.array(self.SOURCE_POS)) < 5.0

    def test_when_fewer_than_five_mics_provided_then_returns_none(self):
        """UT-SSL-09: Invariant — Rotating Multilateration requires >=5 stations."""
        four_mics = {f"mic{i}": PROTOTYPE_MIC_POSITIONS[f"mic{i}"] for i in range(4)}
        event_data = {"tdoa": build_ideal_tdoa(self.SOURCE_POS, four_mics)}

        est_pos, n_subsets, info = rotating_multilat.solve(event_data, four_mics, self.BASE_CONFIG)

        assert est_pos is None
        assert n_subsets == 0
        assert len(info) > 0


class TestProcessEventPipeline:
    @pytest.mark.parametrize("method,expected_dims", [("rotating_multilat_2d", 2), ("chan_ho_2d", 2)])
    def test_when_2d_ssl_method_invoked_then_returns_2d_xy_estimate(self, method, expected_dims):
        """UT-SSL-10: Built-in 2D SSL algorithms return 2-element [x, y] estimates."""
        source_xy_plane = [3.0, 5.0, 0.0]
        event_data = {"tdoa": build_ideal_tdoa(source_xy_plane, PROTOTYPE_MIC_POSITIONS)}

        pos, _, _ = process_event_tdoa(event_data, PROTOTYPE_MIC_POSITIONS, method=method)

        assert pos is not None
        assert len(pos) == expected_dims

    def test_when_fixture_events_processed_across_methods_then_completes_without_error(self, fixtures_dir):
        """UT-SSL-11: All sample_tdoa.json fixture events process cleanly across built-in & unknown fallback."""
        data = json.loads((fixtures_dir / "sample_tdoa.json").read_text(encoding="utf-8"))
        events = data.get("events", [])
        assert len(events) > 0

        for event in events:
            for method in ("bucher_misra", "chan_ho", "metode_xyz_tidak_ada"):
                pos, cluster_size, info = process_event_tdoa(event, PROTOTYPE_MIC_POSITIONS, method=method)
                assert pos is None or isinstance(pos, (list, tuple))
                assert isinstance(info, list) or info is None

    def test_when_legacy_bucher_misra_symbols_checked_then_absent_from_orchestrator(self):
        """UT-SSL-12: Dead legacy solver symbols stay moved out of process_json_tdoa."""
        import darat.localization.process_json_tdoa as orchestrator

        for dead_symbol in ("bucher_misra_3d", "_cluster_solutions", "BucherMisraError"):
            assert not hasattr(orchestrator, dead_symbol)


class TestSaveResults:
    @pytest.mark.parametrize(
        "event_entry,expected_line",
        [
            (
                {
                    "event_number": 1,
                    "estimated_position": [1.0, 2.0, 3.0],
                    "cluster_size": 5,
                    "clusters_info": ["Cluster 1: 5 solusi, centroid=[1.00, 2.00, 3.00]"],
                },
                "e1 = [1.00, 2.00, 3.00]",
            ),
            (
                {
                    "event_number": 1,
                    "estimated_position": None,
                    "cluster_size": 0,
                    "clusters_info": None,
                },
                "e1 = FAILED",
            ),
            (
                {
                    "event_number": 1,
                    "estimated_position": [4.0, 5.0, 6.0],
                    "cluster_size": None,
                    "clusters_info": None,
                },
                "e1 = [4.00, 5.00, 6.00]",
            ),
        ],
    )
    def test_when_results_saved_then_writes_expected_event_summary(self, tmp_path, event_entry, expected_line):
        """UT-SSL-13: save_results_to_file formats valid, failed, and None-cluster events cleanly."""
        out_path = tmp_path / "results.txt"
        mic_pos = {"mic0": {"x": 0.0, "y": 0.0, "z": 0.0}, "mic1": {"x": 1.0, "y": 0.0, "z": 0.0}}

        save_results_to_file({"session_id": "test", "timestamp": "2025-01-01"}, [event_entry], mic_pos, str(out_path))
        content = out_path.read_text(encoding="utf-8")

        assert "MICROPHONE POSITIONS" in content
        assert "EVENT POSITIONS" in content
        assert expected_line in content
        assert "mic0" in content
