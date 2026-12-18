"""
[UT-IO-10..13] Unit tests for udara ChunkProfiler (per-chunk timing CSV logger).
"""

import csv
from datetime import datetime
import time

import pytest

from drone_system.core.profiler import (
    TIMING_CSV_FIELDS,
    ChunkProfiler,
    _NoOpChunkTimer,
)

pytestmark = pytest.mark.unit


def test_when_disabled_then_returns_noop_and_creates_no_file(tmp_path):
    """UT-IO-10: Disabled ChunkProfiler returns no-op timer and performs no file I/O."""
    csv_path = tmp_path / "should_not_exist.csv"
    profiler = ChunkProfiler()

    timer = profiler.start_chunk(enabled=False, csv_path=str(csv_path))
    assert isinstance(timer, _NoOpChunkTimer)

    with timer.stage("filter"):
        pass
    timer.finish(status="OK", chunk_duration_sec=5.0, event_count=2)

    assert not csv_path.exists()


def test_when_enabled_then_writes_header_once_and_computes_exact_metrics(
    tmp_path, monkeypatch
):
    """UT-IO-11: Enabled profiler writes exact header once, ISO timestamps, and arithmetic."""
    # Deterministic monotonic clock sequence (seconds) for two chunks:
    # Chunk 0 stages: io=10ms, mic_health=5ms, extract=15ms, filter=100ms,
    #                 detect=20ms, clip=10ms, tdoa=40ms, json=5ms, tx=50ms, cleanup=2ms
    # t_proc_total_ms = 10+5+15+100+20+10+40+5 = 205.0 ms (excludes tx & cleanup)
    # event_count = 2 -> t_tdoa_per_event_ms = 20.0 ms
    # chunk_duration_sec = 5.0 -> rtf = 205.0 / 5000.0 = 0.041
    ticks = iter([
        0.000, 0.010,  # io: 10ms
        0.010, 0.015,  # mic_health: 5ms
        0.015, 0.030,  # extract: 15ms
        0.030, 0.130,  # filter: 100ms
        0.130, 0.150,  # detect: 20ms
        0.150, 0.160,  # clip: 10ms
        0.160, 0.200,  # tdoa: 40ms
        0.200, 0.205,  # json: 5ms
        0.205, 0.255,  # tx: 50ms
        0.255, 0.257,  # cleanup: 2ms
        # Chunk 1: event_count=0 guard, filter=50ms, chunk_duration_sec=2.0 -> rtf=0.025
        1.000, 1.050,  # filter: 50ms
    ])
    monkeypatch.setattr(time, "perf_counter", lambda: next(ticks))

    csv_path = tmp_path / "nested" / "chunk_timing.csv"
    profiler = ChunkProfiler()

    t0 = profiler.start_chunk(enabled=True, csv_path=str(csv_path))
    for stage_name in (
        "io", "mic_health", "extract", "filter", "detect",
        "clip", "tdoa", "json", "tx", "cleanup",
    ):
        with t0.stage(stage_name):
            pass
    t0.finish(
        status="OK",
        session_id="sess_01",
        chunk_idx=0,
        chunk_offset_sec=0.0,
        chunk_duration_sec=5.0,
        queue_depth=1,
        operation_mode="SDR",
        filter_method="spectral_gating",
        tdoa_method="eccct",
        num_healthy_mics=6,
        num_excluded_mics=0,
        event_count=2,
    )

    t1 = profiler.start_chunk(enabled=True, csv_path=str(csv_path))
    with t1.stage("filter"):
        pass
    t1.finish(
        status="OK",
        session_id="sess_01",
        chunk_idx=1,
        chunk_offset_sec=5.0,
        chunk_duration_sec=2.0,
        queue_depth=0,
        operation_mode="SDR",
        filter_method="spectral_gating",
        tdoa_method="eccct",
        num_healthy_mics=5,
        num_excluded_mics=1,
        event_count=0,
    )

    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))

    # 1 header + 2 data rows (no duplicate header on append)
    assert len(rows) == 3
    assert rows[0] == TIMING_CSV_FIELDS

    with open(csv_path, "r", encoding="utf-8", newline="") as f:
        dict_rows = list(csv.DictReader(f))

    r0, r1 = dict_rows[0], dict_rows[1]
    # Validate ISO-8601 millisecond timestamps matching rpi_environment_logger.py
    for field in ("timestamp_local", "timestamp_utc", "chunk_start_utc"):
        parsed = datetime.fromisoformat(r0[field])
        assert parsed.tzinfo is not None

    assert float(r0["t_tx_ms"]) == pytest.approx(50.0, abs=1e-3)
    assert float(r0["t_cleanup_ms"]) == pytest.approx(2.0, abs=1e-3)
    assert float(r0["t_proc_total_ms"]) == pytest.approx(205.0, abs=1e-3)
    assert float(r0["t_tdoa_per_event_ms"]) == pytest.approx(20.0, abs=1e-3)
    assert float(r0["rtf"]) == pytest.approx(0.041, abs=1e-4)

    assert float(r1["t_proc_total_ms"]) == pytest.approx(50.0, abs=1e-3)
    assert float(r1["t_tdoa_per_event_ms"]) == pytest.approx(0.0, abs=1e-3)
    assert float(r1["rtf"]) == pytest.approx(0.025, abs=1e-4)


def test_when_csv_path_is_directory_then_io_error_is_swallowed(tmp_path):
    """UT-IO-12: Unwritable CSV target never raises into drone processing pipeline."""
    profiler = ChunkProfiler()
    timer = profiler.start_chunk(enabled=True, csv_path=str(tmp_path))
    with timer.stage("io"):
        pass
    # tmp_path is a directory -> open(..., "a") raises IsADirectoryError/PermissionError (OSError)
    timer.finish(status="OK", chunk_duration_sec=1.0)
