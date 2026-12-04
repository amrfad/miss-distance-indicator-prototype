"""
Session Persistence & Local Settings Store.

Mendukung:
1. Auto-save setiap hasil eksekusi TC ke JSON agar sesi pengujian yang terpotong
   (mis. hari ini uji H0/H1, besok lanjut H2 atau setelah Raspi reboot) bisa di-resume.
2. Menyimpan log mentah tiap TC ke folder runs/logs/ sebagai audit trail.
3. Menyimpan preferensi lokal non-sensitif (tanpa password SSH).
4. Export laporan ringkas berformat Markdown.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from .models import ConnectionConfig, TestCaseSpec


RUNNER_ROOT = Path(__file__).resolve().parent.parent
SETTINGS_FILE = RUNNER_ROOT / ".local_settings.json"
RUNS_DIR = RUNNER_ROOT / "runs"
LATEST_SESSION_FILE = RUNS_DIR / "latest_session.json"
LOGS_DIR = RUNS_DIR / "logs"


class SessionStore:
    """Pengelola penyimpanan sesi pengujian dan pengaturan lokal."""

    def __init__(self, base_dir: Path | None = None):
        self.root = base_dir or RUNNER_ROOT
        self.settings_path = self.root / ".local_settings.json"
        self.runs_dir = self.root / "runs"
        self.latest_session_path = self.runs_dir / "latest_session.json"
        self.logs_dir = self.runs_dir / "logs"
        self.logs_dir.mkdir(parents=True, exist_ok=True)

    # ── Settings (non-sensitive) ──────────────────────────────────────

    def load_settings(self) -> dict[str, Any]:
        if not self.settings_path.exists():
            return {}
        try:
            return json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def save_settings(
        self,
        conn: ConnectionConfig,
        excel_path: str,
        active_hw: str,
    ) -> None:
        payload = {
            "connection": conn.to_safe_dict(),
            "excel_path": excel_path,
            "active_hw": active_hw,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }
        try:
            self.settings_path.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError:
            pass

    # ── Session Results & Logs ────────────────────────────────────────

    def save_session(
        self,
        excel_path: str,
        active_hw: str,
        specs: list[TestCaseSpec],
    ) -> Path:
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "saved_at": datetime.now().isoformat(timespec="seconds"),
            "excel_path": os.path.abspath(excel_path),
            "active_hw": active_hw,
            "results": {
                sp.tc_id: {
                    "status": sp.status,
                    "actual": sp.actual,
                    "notes": sp.notes,
                }
                for sp in specs
            },
        }
        self.latest_session_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return self.latest_session_path

    def has_saved_session(self) -> bool:
        return self.latest_session_path.exists()

    def load_session(self) -> dict[str, Any]:
        if not self.latest_session_path.exists():
            return {}
        try:
            return json.loads(self.latest_session_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def apply_session_to_specs(self, specs: list[TestCaseSpec], session_data: dict[str, Any]) -> int:
        """Terapkan status, actual, dan notes tersimpan ke list TestCaseSpec. Return jumlah TC yang di-restore."""
        results = session_data.get("results", {})
        if not isinstance(results, dict):
            return 0

        restored = 0
        for sp in specs:
            saved = results.get(sp.tc_id)
            if not isinstance(saved, dict):
                continue
            st = str(saved.get("status", "NOT RUN")).upper()
            if st != "NOT RUN" or saved.get("actual") or saved.get("notes"):
                sp.status = st
                sp.actual = str(saved.get("actual", ""))
                sp.notes = str(saved.get("notes", ""))
                restored += 1
        return restored

    def save_tc_log(self, tc_id: str, raw_log: str) -> Path:
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        safe_name = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in tc_id)
        log_path = self.logs_dir / f"{safe_name}.log"
        header = f"=== {tc_id} @ {datetime.now().isoformat(timespec='seconds')} ===\n"
        log_path.write_text(header + (raw_log or ""), encoding="utf-8")
        return log_path

    def read_tc_log(self, tc_id: str) -> str:
        safe_name = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in tc_id)
        log_path = self.logs_dir / f"{safe_name}.log"
        if not log_path.exists():
            return ""
        try:
            return log_path.read_text(encoding="utf-8")
        except OSError:
            return ""

    # ── Markdown Summary Export ───────────────────────────────────────

    @staticmethod
    def export_markdown_report(
        target_md_path: str,
        excel_path: str,
        active_hw: str,
        conn: ConnectionConfig,
        specs: list[TestCaseSpec],
    ) -> str:
        counts: dict[str, int] = {}
        for sp in specs:
            counts[sp.status] = counts.get(sp.status, 0) + 1

        lines = [
            "# Laporan Pengujian Integrasi Subsistem Udara (MDI)",
            "",
            f"- **Waktu Export:** `{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}`",
            f"- **Target Host:** `{conn.username}@{conn.host}` (`{conn.remote_dir}`)",
            f"- **Profil Hardware:** `{active_hw}`",
            f"- **Sumber Workbook:** `{os.path.basename(excel_path)}`",
            f"- **Ringkasan:** Total `{len(specs)}` | PASS `{counts.get('PASS', 0)}` | "
            f"FAIL `{counts.get('FAIL', 0)}` | BLOCKED `{counts.get('BLOCKED', 0)}` | "
            f"SKIPPED `{counts.get('SKIPPED', 0)}` | NOT RUN `{counts.get('NOT RUN', 0)}`",
            "",
            "| ID | Kategori | Nama Test Case | Tipe | HW | Status | Actual Result | Catatan |",
            "| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :--- |",
        ]

        for sp in specs:
            act_clean = (sp.actual or "-").replace("\n", "<br>").replace("|", "\\|")
            note_clean = (sp.notes or "-").replace("\n", "<br>").replace("|", "\\|")
            lines.append(
                f"| `{sp.tc_id}` | {sp.category} | {sp.name} | {sp.excel_type} | "
                f"`{sp.min_hw}` | **{sp.status}** | {act_clean} | {note_clean} |"
            )

        Path(target_md_path).write_text("\n".join(lines) + "\n", encoding="utf-8")
        return target_md_path
