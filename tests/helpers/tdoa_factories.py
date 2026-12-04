"""
TDOA data factories for automated testing.
Provides ideal geometric TDOA calculation and standard prototype mic positions.
"""

import numpy as np

PROTOTYPE_MIC_POSITIONS = {
    "mic0": [-1.58,  0.77,  0.09],
    "mic1": [ 1.60,  0.77,  0.09],
    "mic2": [-0.59, -0.92, -0.07],
    "mic3": [ 0.59, -0.92, -0.05],
    "mic4": [-0.50, -0.11, -0.16],
    "mic5": [ 0.13, -0.01, -0.17],
}


def build_ideal_tdoa(
    source_pos: list[float],
    mic_positions: dict[str, list[float]] = PROTOTYPE_MIC_POSITIONS,
    speed_of_sound: float = 343.0,
) -> dict[str, float]:
    """Generate exact geometric pairwise TDOA for a given 3D source position."""
    src = np.array(source_pos, dtype=float)
    mic_names = sorted(mic_positions.keys())
    mics = np.array([mic_positions[k] for k in mic_names])
    times = np.linalg.norm(mics - src, axis=1) / speed_of_sound

    tdoa = {}
    for i in range(len(mic_names)):
        for j in range(i + 1, len(mic_names)):
            key = f"{mic_names[i]}-{mic_names[j]}"
            tdoa[key] = float(times[i] - times[j])
    return tdoa


def build_four_stations_with_ranges(source_pos: list[float] | None = None) -> tuple[list[list[float]], list[float]]:
    """Generate 4 station coordinates and mathematically consistent ranges from a source point."""
    src = np.array(source_pos or [2.0, 3.0, 2.0], dtype=float)
    stations = [
        [-1.58, 0.77, 0.09],
        [1.60, 0.77, 0.09],
        [-0.59, -0.92, -0.07],
        [0.59, -0.92, -0.05],
    ]
    st_arr = np.array(stations, dtype=float)
    dists = np.linalg.norm(st_arr - src, axis=1)
    ranges = [float(d - dists[0]) for d in dists]
    return stations, ranges
