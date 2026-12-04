"""
[UT-CFG-10..15] Unit tests for darat GroundConfigManager defaults, PATCH merge, validation, & reset.
"""

import numpy as np
import pytest

from darat.core.config_manager import GroundConfigManager, NullStore, ValidationError

pytestmark = pytest.mark.unit


@pytest.fixture
def ground_manager():
    """Isolated GroundConfigManager using in-memory NullStore."""
    return GroundConfigManager(store=NullStore())


def test_when_initialized_then_loads_defaults_and_numpy_mic_positions(ground_manager):
    """UT-CFG-10: Defaults include baud_rate, speed_of_sound, 6 mics dict, and numpy conversion."""
    cfg = ground_manager.get_all()
    assert cfg["baud_rate"] == 230400
    assert cfg["speed_of_sound"] == 343.0
    assert len(cfg["mic_positions"]) == 6
    assert {"x", "y", "z"}.issubset(cfg["mic_positions"]["mic0"].keys())

    numpy_mics = ground_manager.get_mic_positions_numpy()
    assert isinstance(numpy_mics["mic0"], np.ndarray)


def test_when_scalar_params_updated_then_persists_in_memory(ground_manager):
    """UT-CFG-11: Scalar parameter updates persist and appear in returned updated keys."""
    res = ground_manager.update({"speed_of_sound": 340.5, "cluster_eps": 1.5})

    assert "speed_of_sound" in res["updated"]
    assert "cluster_eps" in res["updated"]
    cfg = ground_manager.get_all()
    assert cfg["speed_of_sound"] == 340.5
    assert cfg["cluster_eps"] == 1.5


def test_when_partial_mic_positions_updated_then_patch_merges_without_dropping_others(ground_manager):
    """UT-CFG-12: Partial mic_positions update preserves untouched microphones."""
    changes = {
        "mic_positions": {
            "mic0": {"x": 10.0, "y": 0.0, "z": 0.0},
            "mic1": {"x": -10.0, "y": 0.0, "z": 0.0},
        }
    }

    res = ground_manager.update(changes)
    cfg = ground_manager.get_all()

    assert "mic_positions.mic0" in res["updated"]
    assert "mic_positions.mic1" in res["updated"]
    assert cfg["mic_positions"]["mic0"]["x"] == 10.0
    assert cfg["mic_positions"]["mic1"]["x"] == -10.0
    assert "mic2" in cfg["mic_positions"] and "mic5" in cfg["mic_positions"]


def test_when_reset_called_then_restores_default_values(ground_manager):
    """UT-CFG-13: Reset restores modified parameters back to defaults."""
    ground_manager.update({"speed_of_sound": 300.0})
    ground_manager.reset()
    assert ground_manager.get_all()["speed_of_sound"] == 343.0


def test_when_schema_requested_then_exports_parameter_definitions(ground_manager):
    """UT-CFG-14: Schema exposes parameter metadata list with key and label."""
    schema = ground_manager.get_schema()
    params = schema["params"]
    assert isinstance(params, list) and len(params) > 0
    assert {"key", "label"}.issubset(params[0].keys())


def test_when_mic_position_missing_coordinate_then_raises_validation_error(ground_manager):
    """UT-CFG-15: Incomplete mic coordinates raise ValidationError."""
    with pytest.raises(ValidationError) as exc_info:
        ground_manager.update({"mic_positions": {"mic0": {"x": 10.0, "y": 0.0}}})
    assert "missing field" in str(exc_info.value).lower()
