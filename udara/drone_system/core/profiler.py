"""
Per-chunk processing time profiler (Debugging Mode / Environmental Testing).

Desain:
- Opt-in penuh: ketika ``enabled=False``, mengembalikan no-op timer tanpa alokasi
  atau file I/O.
- Crash-safe: setiap baris di-flush segera ke CSV dengan ``threading.Lock`` dan
  semua error I/O ditangkap agar tidak pernah mengganggu pipeline utama drone.
- Format ``timestamp_local`` dan ``timestamp_utc`` menggunakan ISO-8601
  (``timespec="milliseconds"``) agar sinkron 1:1 dengan ``rpi_environment_logger.py``.
"""

from contextlib import contextmanager
import csv
from datetime import datetime, timezone
import os
import threading
import time
from typing import Iterator, Optional

TIMING_CSV_FIELDS = [
    "timestamp_local",
    "timestamp_utc",
    "chunk_start_utc",
    "session_id",
    "chunk_idx",
    "chunk_offset_sec",
    "chunk_duration_sec",
    "queue_depth",
    "status",
    "operation_mode",
    "filter_method",
    "tdoa_method",
    "num_healthy_mics",
    "num_excluded_mics",
    "event_count",
    "t_io_ms",
    "t_mic_health_ms",
    "t_extract_ms",
    "t_filter_ms",
    "t_detect_ms",
    "t_clip_ms",
    "t_tdoa_ms",
    "t_json_ms",
    "t_tx_ms",
    "t_cleanup_ms",
    "t_proc_total_ms",
    "t_tdoa_per_event_ms",
    "rtf",
]

PROC_STAGE_NAMES = (
    "io",
    "mic_health",
    "extract",
    "filter",
    "detect",
    "clip",
    "tdoa",
    "json",
)


class _NoOpChunkTimer:
    """Zero-overhead no-op timer saat debugging mode nonaktif."""

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        yield

    def finish(self, **kwargs) -> None:
        return None


_NOOP_TIMER = _NoOpChunkTimer()


class _ChunkTimer:
    """Timer per-chunk yang mencatat durasi tiap tahap dan menulis 1 baris CSV."""

    def __init__(self, profiler: "ChunkProfiler", csv_path: str) -> None:
        self._profiler = profiler
        self._csv_path = csv_path
        self._chunk_start_utc = datetime.now(timezone.utc).isoformat(
            timespec="milliseconds"
        )
        self._timings_ms: dict[str, float] = {}
        self._finished = False

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        """Ukur durasi blok tahap ``name`` dalam milidetik."""
        t0 = time.perf_counter()
        try:
            yield
        finally:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self._timings_ms[name] = self._timings_ms.get(name, 0.0) + elapsed_ms

    def finish(
        self,
        *,
        status: str = "OK",
        session_id: str = "",
        chunk_idx: int = 0,
        chunk_offset_sec: float = 0.0,
        chunk_duration_sec: float = 0.0,
        queue_depth: int = 0,
        operation_mode: str = "",
        filter_method: str = "",
        tdoa_method: str = "",
        num_healthy_mics: int = 0,
        num_excluded_mics: int = 0,
        event_count: int = 0,
    ) -> None:
        """Hitung metrik turunan dan tulis 1 baris hasil chunk ke CSV."""
        if self._finished:
            return
        self._finished = True

        now_local = datetime.now().astimezone().isoformat(timespec="milliseconds")
        now_utc = datetime.now(timezone.utc).isoformat(timespec="milliseconds")

        t_proc_total_ms = sum(
            self._timings_ms.get(stage_name, 0.0) for stage_name in PROC_STAGE_NAMES
        )
        t_tdoa_ms = self._timings_ms.get("tdoa", 0.0)
        t_tdoa_per_event_ms = (t_tdoa_ms / event_count) if event_count > 0 else 0.0
        rtf = (
            t_proc_total_ms / (chunk_duration_sec * 1000.0)
            if chunk_duration_sec > 0
            else 0.0
        )

        row = {
            "timestamp_local": now_local,
            "timestamp_utc": now_utc,
            "chunk_start_utc": self._chunk_start_utc,
            "session_id": session_id,
            "chunk_idx": chunk_idx,
            "chunk_offset_sec": round(float(chunk_offset_sec), 3),
            "chunk_duration_sec": round(float(chunk_duration_sec), 3),
            "queue_depth": queue_depth,
            "status": status,
            "operation_mode": operation_mode,
            "filter_method": filter_method,
            "tdoa_method": tdoa_method,
            "num_healthy_mics": num_healthy_mics,
            "num_excluded_mics": num_excluded_mics,
            "event_count": event_count,
            "t_io_ms": round(self._timings_ms.get("io", 0.0), 3),
            "t_mic_health_ms": round(self._timings_ms.get("mic_health", 0.0), 3),
            "t_extract_ms": round(self._timings_ms.get("extract", 0.0), 3),
            "t_filter_ms": round(self._timings_ms.get("filter", 0.0), 3),
            "t_detect_ms": round(self._timings_ms.get("detect", 0.0), 3),
            "t_clip_ms": round(self._timings_ms.get("clip", 0.0), 3),
            "t_tdoa_ms": round(t_tdoa_ms, 3),
            "t_json_ms": round(self._timings_ms.get("json", 0.0), 3),
            "t_tx_ms": round(self._timings_ms.get("tx", 0.0), 3),
            "t_cleanup_ms": round(self._timings_ms.get("cleanup", 0.0), 3),
            "t_proc_total_ms": round(t_proc_total_ms, 3),
            "t_tdoa_per_event_ms": round(t_tdoa_per_event_ms, 3),
            "rtf": round(rtf, 4),
        }
        self._profiler._write_row(self._csv_path, row)


class ChunkProfiler:
    """Thread-safe CSV writer untuk metrik processing time per chunk."""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def start_chunk(
        self, enabled: bool, csv_path: Optional[str]
    ) -> "_ChunkTimer | _NoOpChunkTimer":
        """Mulai timer chunk jika debugging mode aktif, selain itu kembalikan no-op."""
        if not enabled or not csv_path or not str(csv_path).strip():
            return _NOOP_TIMER
        return _ChunkTimer(self, str(csv_path).strip())

    def _write_row(self, csv_path: str, row: dict) -> None:
        """Tulis satu baris ke CSV dengan lock & flush; tangkap OSError agar aman."""
        try:
            parent = os.path.dirname(csv_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with self._lock:
                write_header = (
                    not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0
                )
                with open(
                    csv_path, "a", newline="", encoding="utf-8", buffering=1
                ) as f:
                    writer = csv.DictWriter(f, fieldnames=TIMING_CSV_FIELDS)
                    if write_header:
                        writer.writeheader()
                    writer.writerow(row)
                    f.flush()
        except OSError as exc:
            print(f"[PROFILER] Warning: gagal menulis timing CSV '{csv_path}': {exc}")
