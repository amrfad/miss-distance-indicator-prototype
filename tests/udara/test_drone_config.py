"""
[UT-CFG-01..10] Unit tests for udara ConfigManager defaults, validation, reset, & schema.
"""

import pytest

from drone_system.core.config_manager import (
    ConfigManager,
    NullStore,
    ReadonlyParamError,
    UnknownParamError,
    ValidationError,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def manager():
    """Isolated in-memory ConfigManager using NullStore."""
    return ConfigManager(store=NullStore())


def test_when_initialized_then_loads_expected_defaults(manager):
    """UT-CFG-01: Initialized ConfigManager exposes default offline/audio parameters."""
    cfg = manager.get_all()
    assert cfg["operation_mode"] == "OFFLINE"
    assert cfg["sample_rate"] == 48000
    assert cfg["detect_ratio"] == 0.20
    assert cfg["min_duration"] == 0.25


def test_when_runtime_params_updated_via_rest_then_no_restart_required(manager):
    """UT-CFG-02: Runtime parameters update immediately without restart flag."""
    res = manager.update({"detect_ratio": 0.25, "filter_ratio": 0.50}, source="rest")
    assert res["requires_restart"] is False
    assert "detect_ratio" in res["updated"]
    assert manager.get_all()["detect_ratio"] == 0.25
    assert manager.get_all()["filter_ratio"] == 0.50


def test_when_ground_only_params_updated_via_rest_then_requires_restart(manager):
    """UT-CFG-03: Ground-only parameters succeed via REST and flag requires_restart."""
    res = manager.update({"operation_mode": "ONLINE", "sample_rate": 44100}, source="rest")
    assert res["requires_restart"] is True
    assert {"operation_mode", "sample_rate"}.issubset(set(res["restart_params"]))
    assert manager.get_all()["operation_mode"] == "ONLINE"
    assert manager.get_all()["sample_rate"] == 44100


def test_when_ground_only_param_updated_via_serial_then_raises_readonly(manager):
    """UT-CFG-04: Serial interface cannot mutate ground-only parameters."""
    with pytest.raises(ReadonlyParamError):
        manager.update({"operation_mode": "ONLINE"}, source="serial")


@pytest.mark.parametrize(
    "invalid_payload",
    [
        {"detect_ratio": 0.5, "filter_ratio": 0.4},
        {"chunk_duration_sec": 5.0, "chunk_overlap_sec": 6.0},
        {"detect_ratio": -0.1},
        {"detect_ratio": 1.1},
        {"filter_ratio": -0.1},
        {"filter_ratio": 1.1},
        {"prop_decrease": -0.1},
        {"prop_decrease": 1.1},
        {"min_duration": 0},
        {"min_duration": -1},
        {"max_gap": 0},
        {"num_mics_h8": 5},
        {"sample_rate": 8000},
        {"hop_length": 500},
        {"hop_length": 0},
        {"hop_length": 1024, "frame_length": 512},
        {"normalization_percentile": 0},
        {"normalization_percentile": 100.1},
        {"active_profile": "H4"},
        {"operation_mode": "TEST"},
    ],
)
def test_when_invalid_param_value_given_then_raises_validation_error(manager, invalid_payload):
    """UT-CFG-05: Boundary & cross-field validation rules reject invalid configurations."""
    with pytest.raises(ValidationError):
        manager.update(invalid_payload, source="rest")


@pytest.mark.parametrize(
    "valid_payload",
    [
        {"num_mics_h8": 4},
        {"num_mics_h8": 6},
        {"sample_rate": 96000},
        {"hop_length": 256},
        {"active_profile": "H6E"},
        {"operation_mode": "ONLINE"},
    ],
)
def test_when_valid_boundary_param_given_then_accepts_update(manager, valid_payload):
    """UT-CFG-06: Valid boundary choices are accepted and reflected in config."""
    manager.update(valid_payload, source="rest")
    cfg = manager.get_all()
    for key, expected in valid_payload.items():
        assert cfg[key] == expected


@pytest.mark.parametrize(
    "scope,expected_restart,expected_detect,expected_mode",
    [
        ("all", True, 0.20, "OFFLINE"),
        ("runtime_only", False, 0.20, "ONLINE"),
        ("ground_only", True, 0.30, "OFFLINE"),
    ],
)
def test_when_reset_called_with_scope_then_resets_expected_subset(
    manager, scope, expected_restart, expected_detect, expected_mode
):
    """UT-CFG-07: Scoped resets restore runtime, ground-only, or all defaults accurately."""
    manager.update({"detect_ratio": 0.30, "operation_mode": "ONLINE"}, source="rest")

    res = manager.reset(scope)
    cfg = manager.get_all()

    assert res["requires_restart"] is expected_restart
    assert cfg["detect_ratio"] == expected_detect
    assert cfg["operation_mode"] == expected_mode


def test_when_schema_requested_then_contains_required_param_metadata(manager):
    """UT-CFG-08: Schema exports parameter definitions with key, label, type, and category."""
    schema = manager.get_schema()
    params = schema["params"]
    assert isinstance(params, list) and len(params) > 0
    assert {"key", "label", "type", "category"}.issubset(params[0].keys())


def test_when_unknown_param_updated_then_raises_unknown_param_error(manager):
    """UT-CFG-09: Unknown configuration keys are rejected explicitly."""
    with pytest.raises(UnknownParamError):
        manager.update({"not_a_real_param": 123})


def test_when_debug_timing_params_updated_via_rest_then_no_restart_required(manager):
    """UT-CFG-10: Debug timing log params default off and update live without restart."""
    defaults = manager.get_all()
    assert defaults["debug_timing_log"] is False
    assert defaults["debug_timing_csv_path"] == ""

    res = manager.update(
        {"debug_timing_log": True, "debug_timing_csv_path": "/tmp/env_test.csv"},
        source="rest",
    )
    assert res["requires_restart"] is False
    assert manager.get_all()["debug_timing_log"] is True
    assert manager.get_all()["debug_timing_csv_path"] == "/tmp/env_test.csv"

    res_empty = manager.update({"debug_timing_csv_path": ""}, source="rest")
    assert res_empty["requires_restart"] is False
    assert manager.get_all()["debug_timing_csv_path"] == ""


def test_when_restart_param_updated_with_same_value_then_no_restart_required(manager):
    """UT-CFG-11: Sending unchanged restart-required key does not trigger requires_restart."""
    current_mode = manager.get("operation_mode")
    res = manager.update({"operation_mode": current_mode}, source="rest")
    assert res["requires_restart"] is False
    assert res["restart_params"] == []
