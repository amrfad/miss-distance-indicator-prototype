"""
Domain models for MDI Integration Test Runner.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field, asdict
from typing import Any, Optional


HW_LEVELS = {
    "H0": 0,
    "H1": 1,
    "H2": 2,
    "H3": 3,
}

HW_DESCRIPTIONS = {
    "H0": "H0 — Raspi Only (Tanpa Zoom H8)",
    "H1": "H1 — Raspi + Zoom H8 (Tanpa Mic)",
    "H2": "H2 — Raspi + Zoom H8 + 6 Mic Lengkap",
    "H3": "H3 — Full E2E: Raspi + Zoom H8 + 6 Mic + Transceiver (SIYI/SDR)",
}

VALID_STATUSES = ("NOT RUN", "PASS", "FAIL", "BLOCKED", "SKIPPED")


def normalize_hw(hw: str) -> str:
    val = (hw or "H0").strip().upper()
    for key in ("H0", "H1", "H2", "H3"):
        if val.startswith(key):
            return key
    return "H0"


def check_hw_compatibility(
    active_hw: str,
    min_hw: str,
    exact_hw: Optional[str] = None,
) -> tuple[bool, str]:
    """
    Periksa apakah profil hardware aktif memenuhi syarat test case.

    Returns:
        (compatible, reason_if_not)
    """
    act = normalize_hw(active_hw)
    req = normalize_hw(min_hw)

    if exact_hw:
        ex = normalize_hw(exact_hw)
        if act != ex:
            return (
                False,
                f"Test ini wajib dijalankan pada kondisi tepat {ex} (aktif saat ini: {act}).",
            )
        return True, ""

    if HW_LEVELS.get(act, 0) < HW_LEVELS.get(req, 0):
        return (
            False,
            f"Test ini membutuhkan minimal {req}, sedangkan profil aktif saat ini {act}.",
        )
    return True, ""


def split_numbered_lines(text: str) -> list[str]:
    """Pecah teks multiline dari sel Excel menjadi daftar poin bersih."""
    if not text:
        return []
    raw_lines = [ln.strip() for ln in str(text).splitlines() if ln.strip()]
    if not raw_lines:
        return []

    merged: list[str] = []
    numbered_re = re.compile(r"^(\d+[\.\)]|[a-zA-Z][\.\)]|[-•])\s+")
    for ln in raw_lines:
        if numbered_re.match(ln) or not merged:
            merged.append(ln)
        else:
            merged[-1] = f"{merged[-1]}\n   {ln}"
    return merged


@dataclass
class CheckMetric:
    """Satu indikator metrik terukur untuk ditampilkan pada kartu hasil."""
    label: str
    value: str
    passed: Optional[bool] = None
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MicChannelStat:
    """Statistik per-channel mikrofon (mic0..mic5) untuk 6-Channel Mic Meter."""
    mic_name: str
    ch_idx: int
    rms_dbfs: float = -100.0
    peak: float = 0.0
    dc_offset: float = 0.0
    snr_db: Optional[float] = None
    hum_ratio_db: Optional[float] = None
    arrival_ms: Optional[float] = None
    status: str = "OK"  # "OK" | "WARN" | "FAIL"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class HandlerOutcome:
    """Hasil eksekusi dari test handler (otomatis maupun semi-manual)."""
    suggested_status: str = "PASS"  # PASS | FAIL | BLOCKED | SKIPPED
    actual_summary: str = ""
    metrics: list[CheckMetric] = field(default_factory=list)
    mic_stats: list[MicChannelStat] = field(default_factory=list)
    raw_log: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class TestCaseSpec:
    """Representasi satu baris Test Case dari Excel (Source of Truth)."""
    __test__ = False

    tc_id: str
    category: str
    name: str
    priority: str
    excel_type: str       # "Otomatis" | "Semi-Manual" | "Manual"
    min_hw: str           # "H0" | "H1" | "H2"
    preconditions: str
    steps: str
    expected: str
    actual: str = ""
    status: str = "NOT RUN"
    notes: str = ""
    excel_row: int = 0

    def precondition_items(self) -> list[str]:
        return split_numbered_lines(self.preconditions)

    def step_items(self) -> list[str]:
        return split_numbered_lines(self.steps)

    def expected_items(self) -> list[str]:
        return split_numbered_lines(self.expected)

    def normalized_min_hw(self) -> str:
        return normalize_hw(self.min_hw)


@dataclass
class ConnectionConfig:
    """Konfigurasi koneksi ke Raspberry Pi (Subsistem Udara)."""
    host: str = "raspberrypi"
    ssh_port: int = 22
    username: str = "pi"
    password: str = field(default_factory=lambda: os.environ.get("MDI_TEST_SSH_PASS", ""))
    remote_dir: str = "/home/pi/Documents/mdi-drone/udara"
    rest_port: int = 5000
    systemd_service: str = "mdi_drone_non_gpl.service"
    sdr_systemd_service: str = "sdr_non_gpl.service"
    d_max_meters: float = 1.50
    link_type: str = "SIYI"          # "SIYI" | "SDR"
    ground_serial_port: str = ""     # kosong = auto-detect USB serial port
    ground_baudrate: int = 230400

    @property
    def rest_base_url(self) -> str:
        return f"http://{self.host}:{self.rest_port}"

    def to_safe_dict(self) -> dict[str, Any]:
        """Serialisasi tanpa password agar aman disimpan ke disk."""
        return {
            "host": self.host,
            "ssh_port": self.ssh_port,
            "username": self.username,
            "remote_dir": self.remote_dir,
            "rest_port": self.rest_port,
            "systemd_service": self.systemd_service,
            "sdr_systemd_service": self.sdr_systemd_service,
            "d_max_meters": self.d_max_meters,
            "link_type": self.link_type,
            "ground_serial_port": self.ground_serial_port,
            "ground_baudrate": self.ground_baudrate,
        }

    @classmethod
    def from_safe_dict(cls, data: dict[str, Any]) -> "ConnectionConfig":
        cfg = cls()
        for key in (
            "host",
            "ssh_port",
            "username",
            "remote_dir",
            "rest_port",
            "systemd_service",
            "sdr_systemd_service",
            "d_max_meters",
            "link_type",
            "ground_serial_port",
            "ground_baudrate",
        ):
            if key in data and data[key] is not None:
                setattr(cfg, key, data[key])
        return cfg
