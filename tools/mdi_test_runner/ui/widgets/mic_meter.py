"""
6-Channel Mic Meter & Check Metrics Grid Widgets.
Dirancang selaras dengan gaya visual System Check pada Ground Station (mdi_theme.qss).
"""

from __future__ import annotations

from datetime import datetime
from typing import Iterable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from ...core.models import CheckMetric, MicChannelStat


STATUS_PILL_STYLES = {
    "OK": "background-color: #dcfce7; color: #166534; border: 1px solid #86efac; border-radius: 5px; padding: 2px 10px; font-weight: 700;",
    "PASS": "background-color: #dcfce7; color: #166534; border: 1px solid #86efac; border-radius: 5px; padding: 2px 10px; font-weight: 700;",
    "WARN": "background-color: #fef3c7; color: #92400e; border: 1px solid #fde68a; border-radius: 5px; padding: 2px 10px; font-weight: 700;",
    "BLOCKED": "background-color: #fef3c7; color: #92400e; border: 1px solid #fde68a; border-radius: 5px; padding: 2px 10px; font-weight: 700;",
    "FAIL": "background-color: #fee2e2; color: #991b1b; border: 1px solid #fca5a5; border-radius: 5px; padding: 2px 10px; font-weight: 700;",
    "SKIPPED": "background-color: #e2e8f0; color: #334155; border: 1px solid #cbd5e1; border-radius: 5px; padding: 2px 10px; font-weight: 700;",
    "NOT RUN": "background-color: #f1f5f9; color: #64748b; border: 1px solid #cbd5e1; border-radius: 5px; padding: 2px 10px; font-weight: 700;",
}


class MicMeterPanel(QFrame):
    """Panel 6-Channel Mic Meter (mic0 – mic5) dengan dBFS bar dan metrik sinyal."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("card")
        self._rows: list[tuple[QLabel, QProgressBar, QLabel, QLabel]] = []
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 12)
        root.setSpacing(6)

        hdr = QHBoxLayout()
        title = QLabel("6-CHANNEL MIC METER (mic0 – mic5)")
        title.setStyleSheet("color: #475569; font-size: 11px; font-weight: 700; letter-spacing: 0.5px;")
        self._ts_label = QLabel("Belum ada sampel")
        self._ts_label.setStyleSheet("color: #64748b; font-size: 11px; font-weight: 500;")
        hdr.addWidget(title)
        hdr.addStretch()
        hdr.addWidget(self._ts_label)
        root.addLayout(hdr)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)

        for idx in range(6):
            lbl_name = QLabel(f"mic{idx} (ch{idx + 4})")
            lbl_name.setMinimumWidth(82)
            lbl_name.setStyleSheet("font-weight: 700; color: #0f172a;")

            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(0)
            bar.setTextVisible(False)
            bar.setFixedHeight(14)
            bar.setStyleSheet(
                "QProgressBar { background-color: #e2e8f0; border: none; border-radius: 6px; }"
                "QProgressBar::chunk { background-color: #2563eb; border-radius: 6px; }"
            )

            lbl_val = QLabel("-100.0 dBFS | Pk 0.000 | DC 0.000")
            lbl_val.setStyleSheet("font-family: 'Consolas', 'Courier New', monospace; font-size: 11px; color: #334155;")
            lbl_val.setMinimumWidth(250)

            lbl_badge = QLabel("-")
            lbl_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl_badge.setFixedWidth(56)
            lbl_badge.setStyleSheet(STATUS_PILL_STYLES["NOT RUN"])

            grid.addWidget(lbl_name, idx, 0)
            grid.addWidget(bar, idx, 1)
            grid.addWidget(lbl_val, idx, 2)
            grid.addWidget(lbl_badge, idx, 3)
            self._rows.append((lbl_name, bar, lbl_val, lbl_badge))

        grid.setColumnStretch(1, 1)
        root.addLayout(grid)

    def clear_meter(self) -> None:
        self._ts_label.setText("Belum ada sampel")
        for idx, (lbl_name, bar, lbl_val, lbl_badge) in enumerate(self._rows):
            lbl_name.setText(f"mic{idx} (ch{idx + 4})")
            bar.setValue(0)
            lbl_val.setText("-100.0 dBFS | Pk 0.000 | DC 0.000")
            lbl_badge.setText("-")
            lbl_badge.setStyleSheet(STATUS_PILL_STYLES["NOT RUN"])

    def update_stats(self, stats: Iterable[MicChannelStat]) -> None:
        stat_list = list(stats)
        if not stat_list:
            self.clear_meter()
            return

        self._ts_label.setText(f"Snapshot @ {datetime.now().strftime('%H:%M:%S')}")
        for idx, (lbl_name, bar, lbl_val, lbl_badge) in enumerate(self._rows):
            if idx >= len(stat_list):
                lbl_name.hide()
                bar.hide()
                lbl_val.hide()
                lbl_badge.hide()
                continue

            lbl_name.show()
            bar.show()
            lbl_val.show()
            lbl_badge.show()

            st = stat_list[idx]
            lbl_name.setText(f"{st.mic_name} (ch{st.ch_idx})")
            # Petakan -95 dBFS .. 0 dBFS ke 0 .. 100
            pct = int(max(0.0, min(100.0, (st.rms_dbfs + 95.0) * (100.0 / 95.0))))
            bar.setValue(pct)

            chunk_color = "#2563eb"
            if st.status == "FAIL":
                chunk_color = "#dc2626"
            elif st.status == "WARN":
                chunk_color = "#d97706"
            bar.setStyleSheet(
                "QProgressBar { background-color: #e2e8f0; border: none; border-radius: 6px; }"
                f"QProgressBar::chunk {{ background-color: {chunk_color}; border-radius: 6px; }}"
            )

            extra_bits = []
            if st.snr_db is not None and st.snr_db > 0:
                extra_bits.append(f"SNR {st.snr_db:.1f}dB")
            if st.arrival_ms is not None and st.arrival_ms > 0:
                extra_bits.append(f"t={st.arrival_ms:.1f}ms")
            extra_str = (" | " + " | ".join(extra_bits)) if extra_bits else ""

            lbl_val.setText(
                f"{st.rms_dbfs:6.1f} dBFS | Pk {st.peak:.3f} | DC {st.dc_offset:+.3f}{extra_str}"
            )
            lbl_badge.setText(st.status)
            lbl_badge.setStyleSheet(STATUS_PILL_STYLES.get(st.status, STATUS_PILL_STYLES["OK"]))


class MetricsGridWidget(QFrame):
    """Grid ringkas untuk menampilkan indikator CheckMetric hasil eksekusi test."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("card")
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(12, 10, 12, 10)
        self._grid.setHorizontalSpacing(10)
        self._grid.setVerticalSpacing(8)
        self.hide()

    def set_metrics(self, metrics: list[CheckMetric]) -> None:
        while self._grid.count():
            item = self._grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if not metrics:
            self.hide()
            return

        cols = 2 if len(metrics) > 1 else 1
        for idx, m in enumerate(metrics):
            box = QFrame()
            if m.passed is True:
                border_c, bg_c, val_c, icon = "#86efac", "#f0fdf4", "#166534", "✓"
            elif m.passed is False:
                border_c, bg_c, val_c, icon = "#fca5a5", "#fef2f2", "#991b1b", "✗"
            else:
                border_c, bg_c, val_c, icon = "#cbd5e1", "#f8fafc", "#1e293b", "•"

            box.setStyleSheet(
                f"QFrame {{ background-color: {bg_c}; border: 1px solid {border_c}; border-radius: 7px; }}"
            )
            lay = QVBoxLayout(box)
            lay.setContentsMargins(10, 6, 10, 6)
            lay.setSpacing(2)

            lbl_k = QLabel(m.label)
            lbl_k.setStyleSheet("font-size: 11px; color: #475569; font-weight: 600; border: none; background: transparent;")
            lbl_v = QLabel(f"{icon}  {m.value}")
            lbl_v.setStyleSheet(f"font-size: 12px; color: {val_c}; font-weight: 700; border: none; background: transparent;")
            lbl_v.setWordWrap(True)

            lay.addWidget(lbl_k)
            lay.addWidget(lbl_v)
            self._grid.addWidget(box, idx // cols, idx % cols)

        self.show()
