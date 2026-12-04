#!/usr/bin/env python3
"""
Entry Point for MDI Integration Test Runner (Desktop PySide6 App).

Cara menjalankan dari root repository:
    python tools/mdi_test_runner/main.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

# Pastikan package tools.mdi_test_runner dapat diimpor baik dijalankan langsung maupun sebagai modul
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.mdi_test_runner.ui.main_window import TestRunnerMainWindow  # noqa: E402


def _load_theme(app: QApplication) -> None:
    qss_path = REPO_ROOT / "darat" / "ui" / "styles" / "mdi_theme.qss"
    if qss_path.exists():
        try:
            app.setStyleSheet(qss_path.read_text(encoding="utf-8"))
        except OSError:
            pass


def main() -> int:
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    app = QApplication(sys.argv)
    app.setApplicationName("MDI Integration Test Runner")
    _load_theme(app)

    win = TestRunnerMainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
