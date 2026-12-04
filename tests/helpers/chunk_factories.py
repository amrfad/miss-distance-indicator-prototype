"""
Chunk & Session JSON data factories for session_merger and json_receiver tests.
"""

import json
import os
from typing import Any


def build_event_dict(
    event_number: int = 1,
    session_id: str = "sess_01",
    start_sec: float = 1.0,
    end_sec: float = 1.5,
    tdoa: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Build a single TDOA event dictionary."""
    return {
        "event_number": event_number,
        "session_id": session_id,
        "event_abs_start_sec": start_sec,
        "event_abs_end_sec": end_sec,
        "tdoa": tdoa or {"mic0-mic1": 0.001},
    }


def build_chunk_dict(
    chunk_filename: str,
    events: list[dict[str, Any]],
    chunk_offset: float = 0.0,
    session_id: str = "sess_01",
) -> dict[str, Any]:
    """Build a complete chunk JSON dictionary."""
    return {
        "session_id": session_id,
        "chunk_filename": chunk_filename,
        "timestamp": "2026-09-06 10:00:00",
        "chunk_offset_sec": chunk_offset,
        "chunk_duration_sec": 5.0,
        "sample_rate": 48000,
        "device_profile": "H8",
        "format": "S24_3LE",
        "channels": 12,
        "num_mics": 6,
        "num_tdoa_pairs": 15,
        "event_count": len(events),
        "events": events,
    }


def write_chunk_file(
    directory: str,
    filename: str,
    events: list[dict[str, Any]],
    chunk_offset: float = 0.0,
    session_id: str = "sess_01",
) -> str:
    """Write a chunk dictionary to disk as JSON and return its path."""
    data = build_chunk_dict(filename, events, chunk_offset, session_id)
    path = os.path.join(directory, filename)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return path
