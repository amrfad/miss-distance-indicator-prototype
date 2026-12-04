"""
Right Panel: Action-First Execution Stage (Anti-Slop Desktop Layout).

Perbaikan utama:
- Primary CTA ("Jalankan Test") selalu berada di header kanan atas (above the fold, bebas clipping).
- 2 Tab bersih ("Eksekusi & Hasil" | "Prosedur & Kriteria") menggantikan tumpukan card-in-card.
- QStackedWidget memakai size policy dinamis agar tidak menyisakan ruang kosong besar.
- Verdict Bar tenang berbasis tombol outlined yang hanya menyala saat status dipilih.
- Seluruh karakter '&' di-escape menjadi '&&' untuk mencegah hilang oleh mnemonic Qt.
"""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core.models import HandlerOutcome, TestCaseSpec
from ..handlers import get_handler_for_spec
from ..handlers.base import BaseTestHandler
from .widgets.mic_meter import MetricsGridWidget, MicMeterPanel, STATUS_PILL_STYLES


def _esc_qt(text: str) -> str:
    """Escape karakter '&' agar tidak dianggap mnemonic shortcut oleh Qt."""
    return (text or "").replace("&", "&&")


VERDICT_ACTIVE_STYLES: dict[str, str] = {
    "PASS": "background-color: #dcfce7; color: #166534; border: 1px solid #4ade80; border-radius: 6px; padding: 6px 12px; font-weight: 700;",
    "FAIL": "background-color: #fee2e2; color: #991b1b; border: 1px solid #f87171; border-radius: 6px; padding: 6px 12px; font-weight: 700;",
    "BLOCKED": "background-color: #fef3c7; color: #92400e; border: 1px solid #fbbf24; border-radius: 6px; padding: 6px 12px; font-weight: 700;",
    "SKIPPED": "background-color: #e2e8f0; color: #334155; border: 1px solid #94a3b8; border-radius: 6px; padding: 6px 12px; font-weight: 700;",
}

VERDICT_INACTIVE_STYLE = (
    "QPushButton { background-color: #ffffff; color: #475569; border: 1px solid #cbd5e1; "
    "border-radius: 6px; padding: 6px 12px; font-weight: 600; }"
    "QPushButton:hover { background-color: #f8fafc; border-color: #94a3b8; color: #0f172a; }"
)


class _FitStackedWidget(QStackedWidget):
    """QStackedWidget yang tingginya selalu mengikuti halaman aktif saja (anti ruang kosong)."""

    def sizeHint(self):
        cur = self.currentWidget()
        return cur.sizeHint() if cur is not None else super().sizeHint()

    def minimumSizeHint(self):
        cur = self.currentWidget()
        return cur.minimumSizeHint() if cur is not None else super().minimumSizeHint()


class ExecutionStagePanel(QFrame):
    run_single_action_requested = Signal(str, dict)   # (tc_id, params)
    verdict_saved = Signal(str, str, str, str)        # (tc_id, status, actual, notes)
    advance_queue_requested = Signal()
    exit_queue_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("card")
        self._spec: Optional[TestCaseSpec] = None
        self._handler: Optional[BaseTestHandler] = None
        self._active_hw: str = "H1"
        self._busy: bool = False

        self._countdown_timer = QTimer(self)
        self._countdown_timer.setInterval(1000)
        self._countdown_timer.timeout.connect(self._on_countdown_tick)
        self._countdown_rem = 0
        self._pending_action_params: dict[str, Any] = {}

        self._tap_results: dict[int, dict[str, Any]] = {}
        self._detect_stages: dict[str, dict[str, Any]] = {}

        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 1. Contextual Queue Banner (hanya muncul saat mode Antrean Interaktif aktif)
        self._queue_banner = QFrame()
        self._queue_banner.setStyleSheet(
            "QFrame { background-color: #eff6ff; border-bottom: 1px solid #bfdbfe; }"
        )
        qb_lay = QHBoxLayout(self._queue_banner)
        qb_lay.setContentsMargins(16, 7, 16, 7)
        self._lbl_queue_info = QLabel("Antrean Interaktif")
        self._lbl_queue_info.setStyleSheet("color: #1e40af; font-weight: 600; font-size: 12px;")
        btn_exit_q = QPushButton("Selesai Antrean")
        btn_exit_q.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_exit_q.setStyleSheet(
            "QPushButton { background: transparent; border: 1px solid #93c5fd; color: #1e40af; "
            "border-radius: 5px; padding: 3px 10px; font-size: 11px; font-weight: 600; }"
        )
        btn_exit_q.clicked.connect(self.exit_queue_requested.emit)
        qb_lay.addWidget(self._lbl_queue_info)
        qb_lay.addStretch()
        qb_lay.addWidget(btn_exit_q)
        self._queue_banner.hide()
        outer.addWidget(self._queue_banner)

        # 2. Action-First Header (Title + Meta + Primary CTA selalu terlihat!)
        hdr = QFrame()
        hdr.setStyleSheet("QFrame { background-color: #ffffff; border-bottom: 1px solid #e2e8f0; }")
        hdr_lay = QVBoxLayout(hdr)
        hdr_lay.setContentsMargins(16, 12, 16, 12)
        hdr_lay.setSpacing(6)

        top_row = QHBoxLayout()
        top_row.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        self._lbl_tc_title = QLabel("Pilih Test Case")
        self._lbl_tc_title.setStyleSheet("font-size: 15px; font-weight: 700; color: #0f172a;")
        self._lbl_tc_title.setWordWrap(True)
        self._lbl_meta = QLabel("-")
        self._lbl_meta.setStyleSheet("font-size: 11px; color: #64748b; font-weight: 500;")
        title_col.addWidget(self._lbl_tc_title)
        title_col.addWidget(self._lbl_meta)

        self._lbl_status_badge = QLabel("NOT RUN")
        self._lbl_status_badge.setStyleSheet(STATUS_PILL_STYLES["NOT RUN"])

        self._btn_primary_run = QPushButton("▸  Jalankan Test")
        self._btn_primary_run.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_primary_run.setStyleSheet(
            "QPushButton { background-color: #2563eb; color: #ffffff; border: none; border-radius: 6px; "
            "padding: 8px 16px; font-weight: 700; font-size: 12px; }"
            "QPushButton:hover { background-color: #1d4ed8; }"
            "QPushButton:disabled { background-color: #cbd5e1; color: #64748b; }"
        )
        self._btn_primary_run.clicked.connect(self._on_header_primary_clicked)

        top_row.addLayout(title_col, 1)
        top_row.addWidget(self._lbl_status_badge)
        top_row.addWidget(self._btn_primary_run)
        hdr_lay.addLayout(top_row)

        self._lbl_hw_warn = QLabel("")
        self._lbl_hw_warn.setStyleSheet(
            "background-color: #fffbeb; color: #92400e; border: 1px solid #fde68a; "
            "border-radius: 5px; padding: 5px 10px; font-weight: 600; font-size: 11px;"
        )
        self._lbl_hw_warn.setWordWrap(True)
        self._lbl_hw_warn.hide()
        hdr_lay.addWidget(self._lbl_hw_warn)
        outer.addWidget(hdr)

        # 3. Clean 2-Tab Body ("Eksekusi & Hasil" | "Prosedur & Kriteria")
        self._tabs = QTabWidget()
        self._tabs.setStyleSheet(
            "QTabWidget::pane { border: none; background-color: #f8fafc; }"
            "QTabBar::tab { background: transparent; color: #64748b; padding: 9px 16px; font-size: 12px; font-weight: 600; border-bottom: 2px solid transparent; }"
            "QTabBar::tab:selected { color: #2563eb; border-bottom: 2px solid #2563eb; background: #ffffff; }"
            "QTabBar::tab:hover { color: #0f172a; }"
        )

        # Tab 1: Eksekusi & Hasil
        tab_exec = QWidget()
        te_outer = QVBoxLayout(tab_exec)
        te_outer.setContentsMargins(0, 0, 0, 0)
        scroll_exec = QScrollArea()
        scroll_exec.setWidgetResizable(True)
        scroll_exec.setFrameShape(QFrame.Shape.NoFrame)
        exec_body = QWidget()
        exec_lay = QVBoxLayout(exec_body)
        exec_lay.setContentsMargins(16, 12, 16, 12)
        exec_lay.setSpacing(10)

        self._lbl_progress = QLabel("Siap dijalankan.")
        self._lbl_progress.setStyleSheet("color: #334155; font-weight: 600; font-size: 12px;")
        exec_lay.addWidget(self._lbl_progress)

        self._stack = _FitStackedWidget()
        self._page_auto = self._build_page_auto()
        self._page_acoustic = self._build_page_acoustic()
        self._page_tap_wizard = self._build_page_tap_wizard()
        self._page_detect = self._build_page_detect()
        self._page_tdoa = self._build_page_tdoa()
        self._page_confirm = self._build_page_confirm()
        self._page_usb_unplug = self._build_page_usb_unplug()
        self._page_manual = self._build_page_manual()

        for p in (
            self._page_auto,
            self._page_acoustic,
            self._page_tap_wizard,
            self._page_detect,
            self._page_tdoa,
            self._page_confirm,
            self._page_usb_unplug,
            self._page_manual,
        ):
            self._stack.addWidget(p)
        exec_lay.addWidget(self._stack)

        self._metrics_grid = MetricsGridWidget()
        exec_lay.addWidget(self._metrics_grid)

        self._mic_meter = MicMeterPanel()
        self._mic_meter.hide()
        exec_lay.addWidget(self._mic_meter)

        lbl_con = QLabel("OUTPUT LOG")
        lbl_con.setStyleSheet("color: #64748b; font-size: 10px; font-weight: 700; letter-spacing: 0.6px;")
        exec_lay.addWidget(lbl_con)

        self._txt_console = QPlainTextEdit()
        self._txt_console.setReadOnly(True)
        self._txt_console.setMaximumBlockCount(1500)
        self._txt_console.setMinimumHeight(140)
        self._txt_console.setStyleSheet(
            "QPlainTextEdit { background-color: #0f172a; color: #e2e8f0; border: 1px solid #1e293b; border-radius: 6px; "
            "font-family: 'Consolas', 'Courier New', monospace; font-size: 11px; padding: 8px; }"
        )
        exec_lay.addWidget(self._txt_console, 1)

        scroll_exec.setWidget(exec_body)
        te_outer.addWidget(scroll_exec)

        # Tab 2: Prosedur & Kriteria (Preconditions + Steps + Expected Result)
        tab_proc = QWidget()
        tp_outer = QVBoxLayout(tab_proc)
        tp_outer.setContentsMargins(0, 0, 0, 0)
        scroll_proc = QScrollArea()
        scroll_proc.setWidgetResizable(True)
        scroll_proc.setFrameShape(QFrame.Shape.NoFrame)
        proc_body = QWidget()
        proc_lay = QVBoxLayout(proc_body)
        proc_lay.setContentsMargins(16, 14, 16, 14)
        proc_lay.setSpacing(14)

        lbl_pre_h = QLabel("PRECONDITIONS")
        lbl_pre_h.setStyleSheet("color: #475569; font-size: 11px; font-weight: 700; letter-spacing: 0.6px;")
        proc_lay.addWidget(lbl_pre_h)
        self._pre_checks_lay = QVBoxLayout()
        self._pre_checks_lay.setSpacing(5)
        proc_lay.addLayout(self._pre_checks_lay)

        lbl_st_h = QLabel("TEST STEPS")
        lbl_st_h.setStyleSheet("color: #475569; font-size: 11px; font-weight: 700; letter-spacing: 0.6px;")
        proc_lay.addWidget(lbl_st_h)
        self._lbl_steps_full = QLabel("-")
        self._lbl_steps_full.setWordWrap(True)
        self._lbl_steps_full.setStyleSheet("color: #1e293b; font-size: 12px; font-weight: 500;")
        proc_lay.addWidget(self._lbl_steps_full)

        lbl_exp_h = QLabel("EXPECTED RESULT (KRITERIA PASS)")
        lbl_exp_h.setStyleSheet("color: #475569; font-size: 11px; font-weight: 700; letter-spacing: 0.6px;")
        proc_lay.addWidget(lbl_exp_h)
        self._lbl_expected = QLabel("-")
        self._lbl_expected.setWordWrap(True)
        self._lbl_expected.setStyleSheet("color: #1e293b; font-size: 12px; font-weight: 500;")
        proc_lay.addWidget(self._lbl_expected)
        proc_lay.addStretch()

        scroll_proc.setWidget(proc_body)
        tp_outer.addWidget(scroll_proc)

        self._tabs.addTab(tab_exec, "Eksekusi && Hasil")
        self._tabs.addTab(tab_proc, "Prosedur && Kriteria")
        outer.addWidget(self._tabs, 1)

        # 4. Calm Outlined Verdict Bar
        verdict_bar = QFrame()
        verdict_bar.setStyleSheet("QFrame { background-color: #ffffff; border-top: 1px solid #e2e8f0; }")
        vb_lay = QVBoxLayout(verdict_bar)
        vb_lay.setContentsMargins(16, 10, 16, 10)
        vb_lay.setSpacing(8)

        inp_row = QHBoxLayout()
        inp_row.setSpacing(8)
        self._txt_actual = QLineEdit()
        self._txt_actual.setPlaceholderText("Actual Result (terisi otomatis / ketik hasil)...")
        self._txt_notes = QLineEdit()
        self._txt_notes.setPlaceholderText("Catatan / Tgl Uji (opsional)...")
        inp_row.addWidget(self._txt_actual, 3)
        inp_row.addWidget(self._txt_notes, 2)
        vb_lay.addLayout(inp_row)

        btns_row = QHBoxLayout()
        btns_row.setSpacing(6)
        self._lbl_suggested = QLabel("Saran: —")
        self._lbl_suggested.setStyleSheet("font-size: 11px; font-weight: 600; color: #64748b;")
        btns_row.addWidget(self._lbl_suggested)
        btns_row.addStretch()

        self._verdict_btns: dict[str, QPushButton] = {}
        for st_val, label in (
            ("PASS", "✓ PASS"),
            ("FAIL", "✕ FAIL"),
            ("BLOCKED", "BLOCKED"),
            ("SKIPPED", "SKIP"),
        ):
            btn = QPushButton(label)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(VERDICT_INACTIVE_STYLE)
            btn.clicked.connect(lambda _c=False, sv=st_val: self._save_verdict(sv))
            self._verdict_btns[st_val] = btn
            btns_row.addWidget(btn)

        self._btn_reset = QPushButton("Reset")
        self._btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_reset.setStyleSheet(
            "QPushButton { background: transparent; border: none; color: #64748b; font-size: 11px; font-weight: 600; padding: 6px 8px; }"
            "QPushButton:hover { color: #0f172a; }"
        )
        self._btn_reset.clicked.connect(lambda: self._save_verdict("NOT RUN"))
        btns_row.addWidget(self._btn_reset)

        self._btn_next_queue = QPushButton("Lanjut Antrean →")
        self._btn_next_queue.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_next_queue.setStyleSheet(
            "QPushButton { background-color: #2563eb; color: #ffffff; border: none; border-radius: 6px; padding: 6px 14px; font-weight: 700; }"
            "QPushButton:hover { background-color: #1d4ed8; }"
        )
        self._btn_next_queue.clicked.connect(self.advance_queue_requested.emit)
        self._btn_next_queue.hide()
        btns_row.addWidget(self._btn_next_queue)

        vb_lay.addLayout(btns_row)
        outer.addWidget(verdict_bar)

    # ── Sub-Pages per Handler Mode ────────────────────────────────────

    def _build_page_auto(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self._soak_row = QWidget()
        sr_lay = QHBoxLayout(self._soak_row)
        sr_lay.setContentsMargins(0, 0, 0, 0)
        sr_lay.addWidget(QLabel("Durasi Soak Test (detik):"))
        self._spn_soak = QSpinBox()
        self._spn_soak.setRange(25, 300)
        self._spn_soak.setSingleStep(15)
        self._spn_soak.setValue(90)
        sr_lay.addWidget(self._spn_soak)
        sr_lay.addStretch()
        self._soak_row.hide()
        lay.addWidget(self._soak_row)
        return w

    def _build_page_acoustic(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self._lbl_acoustic_banner = QLabel("")
        self._lbl_acoustic_banner.setWordWrap(True)
        self._lbl_acoustic_banner.setStyleSheet(
            "background-color: #eff6ff; color: #1e40af; border: 1px solid #bfdbfe; "
            "border-radius: 6px; padding: 10px 12px; font-size: 12px; font-weight: 600;"
        )
        lay.addWidget(self._lbl_acoustic_banner)

        self._lbl_countdown = QLabel("")
        self._lbl_countdown.setStyleSheet("font-size: 14px; font-weight: 700; color: #0f172a;")
        lay.addWidget(self._lbl_countdown)
        return w

    def _build_page_tap_wizard(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        info = QLabel("Ketuk pelan ~5–10 cm di dekat mikrofon terkait saat merekam 3 detik. Bisa diulang per channel.")
        info.setWordWrap(True)
        info.setStyleSheet("color: #475569; font-size: 11px; font-weight: 500;")
        lay.addWidget(info)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(5)
        self._tap_rows: list[tuple[QLabel, QPushButton]] = []

        for idx in range(6):
            lbl_m = QLabel(f"mic{idx} (ch{idx + 4})")
            lbl_m.setStyleSheet("font-weight: 700; color: #0f172a;")
            lbl_res = QLabel("Belum diuji")
            lbl_res.setStyleSheet("color: #64748b; font-size: 11px; font-weight: 500;")
            btn_tap = QPushButton(f"Rekam 3s (mic{idx})")
            btn_tap.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_tap.setStyleSheet(VERDICT_INACTIVE_STYLE)
            btn_tap.clicked.connect(lambda _c=False, k=idx: self._emit_action({"target_mic_idx": k}))

            grid.addWidget(lbl_m, idx, 0)
            grid.addWidget(lbl_res, idx, 1)
            grid.addWidget(btn_tap, idx, 2)
            self._tap_rows.append((lbl_res, btn_tap))

        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)
        return w

    def _build_page_detect(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)

        card_pos = QFrame()
        card_pos.setStyleSheet("QFrame { background: #ffffff; border: 1px solid #e2e8f0; border-radius: 6px; }")
        cp_lay = QVBoxLayout(card_pos)
        cp_lay.addWidget(QLabel("Tahap A — Uji Positif (3 Tepukan / 10s)"))
        self._lbl_pos_res = QLabel("Belum dijalankan")
        self._lbl_pos_res.setStyleSheet("color: #64748b; font-size: 11px;")
        cp_lay.addWidget(self._lbl_pos_res)
        self._btn_run_pos = QPushButton("▸ Mulai Uji Positif")
        self._btn_run_pos.setStyleSheet(VERDICT_INACTIVE_STYLE)
        self._btn_run_pos.clicked.connect(lambda: self._start_countdown_then_run({"stage": "positive"}))
        cp_lay.addWidget(self._btn_run_pos)

        card_neg = QFrame()
        card_neg.setStyleSheet("QFrame { background: #ffffff; border: 1px solid #e2e8f0; border-radius: 6px; }")
        cn_lay = QVBoxLayout(card_neg)
        cn_lay.addWidget(QLabel("Tahap B — Uji Negatif (Hening 10s)"))
        self._lbl_neg_res = QLabel("Belum dijalankan")
        self._lbl_neg_res.setStyleSheet("color: #64748b; font-size: 11px;")
        cn_lay.addWidget(self._lbl_neg_res)
        self._btn_run_neg = QPushButton("▸ Mulai Uji Negatif")
        self._btn_run_neg.setStyleSheet(VERDICT_INACTIVE_STYLE)
        self._btn_run_neg.clicked.connect(lambda: self._start_countdown_then_run({"stage": "negative"}))
        cn_lay.addWidget(self._btn_run_neg)

        grid.addWidget(card_pos, 0, 0)
        grid.addWidget(card_neg, 0, 1)
        lay.addLayout(grid)

        self._lbl_detect_cd = QLabel("")
        self._lbl_detect_cd.setStyleSheet("font-size: 13px; font-weight: 700; color: #1d4ed8;")
        lay.addWidget(self._lbl_detect_cd)
        return w

    def _build_page_tdoa(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        cfg_row = QHBoxLayout()
        cfg_row.addWidget(QLabel("d_max (m):"))
        self._spn_dmax = QDoubleSpinBox()
        self._spn_dmax.setRange(0.10, 20.0)
        self._spn_dmax.setDecimals(2)
        self._spn_dmax.setSingleStep(0.10)
        self._spn_dmax.setValue(1.50)
        cfg_row.addWidget(self._spn_dmax)

        cfg_row.addSpacing(12)
        cfg_row.addWidget(QLabel("Tepuk dekat:"))
        self._cmb_ref_mic = QComboBox()
        self._cmb_ref_mic.addItems([f"mic{i}" for i in range(6)])
        cfg_row.addWidget(self._cmb_ref_mic)
        cfg_row.addStretch()
        lay.addLayout(cfg_row)

        self._lbl_tdoa_cd = QLabel("Klik 'Mulai Rekam 8s' di kanan atas, lalu tepuk tajam 2x dekat mic referensi.")
        self._lbl_tdoa_cd.setStyleSheet("font-size: 12px; color: #475569; font-weight: 500;")
        lay.addWidget(self._lbl_tdoa_cd)
        return w

    def _build_page_confirm(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        self._lbl_confirm_banner = QLabel("")
        self._lbl_confirm_banner.setWordWrap(True)
        self._lbl_confirm_banner.setStyleSheet(
            "background-color: #fffbeb; color: #92400e; border: 1px solid #fde68a; "
            "border-radius: 6px; padding: 10px 12px; font-weight: 600; font-size: 12px;"
        )
        lay.addWidget(self._lbl_confirm_banner)
        return w

    def _build_page_usb_unplug(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        guide = QLabel("1) Mulai rekam di Raspi  →  2) Cabut kabel USB Zoom H8  →  3) Pantau 10s  →  4) Uji respons STATUS/STOP.")
        guide.setWordWrap(True)
        guide.setStyleSheet("color: #334155; font-size: 12px; font-weight: 500;")
        lay.addWidget(guide)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self._btn_u1 = QPushButton("1. Mulai Rekam")
        self._btn_u2 = QPushButton("2. Pantau 10s")
        self._btn_u3 = QPushButton("3. Uji STATUS && STOP")
        self._btn_u1.clicked.connect(lambda: self._emit_action({"sub_action": "start_harness"}))
        self._btn_u2.clicked.connect(lambda: self._emit_action({"sub_action": "monitor_10s"}))
        self._btn_u3.clicked.connect(lambda: self._emit_action({"sub_action": "stop_harness"}))
        for b in (self._btn_u1, self._btn_u2, self._btn_u3):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(VERDICT_INACTIVE_STYLE)
            btn_row.addWidget(b)
        btn_row.addStretch()
        lay.addLayout(btn_row)
        return w

    def _build_page_manual(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)
        self._manual_steps_lay = QVBoxLayout()
        self._manual_steps_lay.setSpacing(4)
        lay.addLayout(self._manual_steps_lay)
        return w

    # ── Public Methods ────────────────────────────────────────────────

    def set_queue_state(self, active: bool, pos: int = 0, total: int = 0) -> None:
        self._queue_banner.setVisible(active)
        self._btn_next_queue.setVisible(active)
        if active:
            self._lbl_queue_info.setText(f"Antrean Interaktif ({pos}/{total}) — Tetapkan hasil lalu klik 'Lanjut Antrean →'")

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._btn_primary_run.setEnabled(not busy and self._btn_primary_run.isVisible())
        for btn in (self._btn_run_pos, self._btn_run_neg, self._btn_u1, self._btn_u2, self._btn_u3):
            btn.setEnabled(not busy)
        for _lbl, b_tap in self._tap_rows:
            b_tap.setEnabled(not busy)

    def load_spec(self, spec: TestCaseSpec, active_hw: str, default_dmax: float = 1.5, saved_log: str = "") -> None:
        self._countdown_timer.stop()
        self._spec = spec
        self._handler = get_handler_for_spec(spec)
        self._active_hw = active_hw
        self._spn_dmax.setValue(default_dmax)

        self._lbl_tc_title.setText(f"{spec.tc_id}  —  {spec.name}")
        self._update_status_visuals(spec.status)

        runner_mode_lbl = (
            "Otomatis"
            if self._handler.is_auto_capable
            else ("Semi-Manual" if self._handler.ui_mode.startswith("semi_") else "Manual")
        )
        self._lbl_meta.setText(
            f"{spec.category}  •  Prioritas {spec.priority}  •  Mode {runner_mode_lbl}  •  Min. HW {spec.min_hw}"
        )

        compat, reason = self._handler.check_hw(active_hw, spec)
        if not compat:
            self._lbl_hw_warn.setText(reason)
            self._lbl_hw_warn.show()
        else:
            self._lbl_hw_warn.hide()

        # Populate Tab 2: Prosedur & Kriteria (escape '&' -> '&&')
        self._clear_layout(self._pre_checks_lay)
        for item_txt in spec.precondition_items() or ["Tidak ada precondition khusus."]:
            cb = QCheckBox(_esc_qt(item_txt))
            cb.setStyleSheet("font-weight: 500; color: #1e293b;")
            self._pre_checks_lay.addWidget(cb)
        self._lbl_steps_full.setText("\n".join(spec.step_items()) or spec.steps or "-")
        self._lbl_expected.setText("\n".join(spec.expected_items()) or spec.expected or "-")

        # Switch Interactive Page & Header Primary CTA
        mode = self._handler.ui_mode
        self._btn_primary_run.show()
        if mode == "auto":
            self._btn_primary_run.setText("▸  Jalankan Otomatis")
            self._soak_row.setVisible(spec.tc_id.upper() == "TC-STR-01")
            self._stack.setCurrentWidget(self._page_auto)
        elif mode == "semi_acoustic":
            self._btn_primary_run.setText(f"▸  Mulai Rekam ({self._handler.record_duration_sec}s)")
            self._lbl_acoustic_banner.setText(self._handler.prompt_banner or spec.steps)
            self._lbl_countdown.setText("")
            self._stack.setCurrentWidget(self._page_acoustic)
        elif mode == "semi_tap_wizard":
            self._btn_primary_run.hide()
            self._tap_results.clear()
            for lbl_r, _b in self._tap_rows:
                lbl_r.setText("Belum diuji")
                lbl_r.setStyleSheet("color: #64748b; font-size: 11px; font-weight: 500;")
            self._stack.setCurrentWidget(self._page_tap_wizard)
        elif mode == "semi_pipeline_detect":
            self._btn_primary_run.hide()
            self._detect_stages.clear()
            self._lbl_pos_res.setText("Belum dijalankan")
            self._lbl_neg_res.setText("Belum dijalankan")
            self._lbl_detect_cd.setText("")
            self._stack.setCurrentWidget(self._page_detect)
        elif mode == "semi_tdoa_sanity":
            self._btn_primary_run.setText("▸  Mulai Rekam 8s")
            self._lbl_tdoa_cd.setText("Klik 'Mulai Rekam 8s' di kanan atas, lalu tepuk tajam 2x dekat mic referensi.")
            self._stack.setCurrentWidget(self._page_tdoa)
        elif mode in ("semi_missing_device", "semi_reboot"):
            self._btn_primary_run.setText("▸  Reboot & Pantau" if mode == "semi_reboot" else "▸  Jalankan Verifikasi")
            self._lbl_confirm_banner.setText(self._handler.prompt_banner or spec.steps)
            self._stack.setCurrentWidget(self._page_confirm)
        elif mode == "manual_usb_unplug":
            self._btn_primary_run.hide()
            self._stack.setCurrentWidget(self._page_usb_unplug)
        else:
            self._btn_primary_run.hide()
            self._clear_layout(self._manual_steps_lay)
            for st_txt in spec.step_items() or [spec.steps or "Ikuti prosedur manual."]:
                cb = QCheckBox(_esc_qt(st_txt))
                cb.setStyleSheet("font-weight: 500; color: #1e293b;")
                self._manual_steps_lay.addWidget(cb)
            self._stack.setCurrentWidget(self._page_manual)

        self._stack.updateGeometry()
        self._metrics_grid.set_metrics([])
        self._mic_meter.hide()
        self._lbl_progress.setText("Siap dijalankan.")
        self._lbl_suggested.setText("Saran: —")
        self._txt_actual.setText(spec.actual)
        self._txt_notes.setText(spec.notes)
        self._txt_console.setPlainText(saved_log)

    def append_log(self, line: str) -> None:
        self._txt_console.appendPlainText(line)

    def set_progress(self, text: str) -> None:
        self._lbl_progress.setText(text)

    def apply_outcome(self, outcome: HandlerOutcome, auto_commit_verdict: bool = False) -> None:
        if self._spec is None or self._handler is None:
            return

        self._metrics_grid.set_metrics(outcome.metrics)
        if outcome.mic_stats:
            self._mic_meter.update_stats(outcome.mic_stats)
            self._mic_meter.show()

        if self._handler.ui_mode == "semi_tap_wizard" and "target_mic_idx" in outcome.extra:
            self._handle_tap_step_outcome(outcome)
            return

        if self._handler.ui_mode == "semi_pipeline_detect" and "stage" in outcome.extra:
            self._handle_detect_stage_outcome(outcome)
            return

        if outcome.actual_summary:
            self._txt_actual.setText(outcome.actual_summary)

        sug = outcome.suggested_status
        self._lbl_suggested.setText(f"Saran: {sug}")
        self._lbl_progress.setText(f"Selesai — Saran: {sug}")

        if auto_commit_verdict and sug in ("PASS", "FAIL", "BLOCKED", "SKIPPED"):
            self._save_verdict(sug)

    # ── Header Primary Action Dispatch ────────────────────────────────

    def _on_header_primary_clicked(self) -> None:
        if self._spec is None or self._handler is None:
            return
        mode = self._handler.ui_mode
        if mode == "auto":
            params: dict[str, Any] = {}
            if self._spec.tc_id.upper() == "TC-STR-01":
                params["soak_seconds"] = self._spn_soak.value()
            self._emit_action(params)
        elif mode == "semi_acoustic":
            self._start_countdown_then_run({})
        elif mode == "semi_tdoa_sanity":
            self._start_countdown_then_run({
                "d_max_meters": self._spn_dmax.value(),
                "ref_mic": self._cmb_ref_mic.currentText(),
            })
        elif mode in ("semi_missing_device", "semi_reboot"):
            self._emit_action({})

    # ── Multi-Step Wizard Consolidators ───────────────────────────────

    def _handle_tap_step_outcome(self, outcome: HandlerOutcome) -> None:
        ex = outcome.extra
        idx = int(ex["target_mic_idx"])
        self._tap_results[idx] = ex
        lbl_r, _ = self._tap_rows[idx]
        if ex["matched"]:
            lbl_r.setText(f"✓ {ex['detected_mic']} (ch{ex['detected_ch']}, peak {ex['peak']:.3f}, +{ex['margin_db']:.1f} dB)")
            lbl_r.setStyleSheet("color: #166534; font-size: 11px; font-weight: 700;")
        else:
            lbl_r.setText(f"✕ Terdeteksi di {ex['detected_mic']} (ch{ex['detected_ch']}, peak {ex['peak']:.3f})")
            lbl_r.setStyleSheet("color: #991b1b; font-size: 11px; font-weight: 700;")

        parts = [f"mic{k}->{v['detected_mic']}({'OK' if v['matched'] else 'ERR'})" for k, v in sorted(self._tap_results.items())]
        self._txt_actual.setText(", ".join(parts))

        if len(self._tap_results) == 6:
            sug = "PASS" if all(v["matched"] for v in self._tap_results.values()) else "FAIL"
            self._lbl_suggested.setText(f"Saran (6/6): {sug}")
            self._lbl_progress.setText(f"Seluruh 6 mic selesai — Saran: {sug}")
        else:
            self._lbl_progress.setText(f"Tap mic{idx} selesai ({len(self._tap_results)}/6).")

    def _handle_detect_stage_outcome(self, outcome: HandlerOutcome) -> None:
        st_name = outcome.extra["stage"]
        self._detect_stages[st_name] = outcome.extra
        txt = f"{'✓' if outcome.extra['passed'] else '✕'} {outcome.actual_summary}"
        color = "#166534" if outcome.extra["passed"] else "#991b1b"
        if st_name == "positive":
            self._lbl_pos_res.setText(txt)
            self._lbl_pos_res.setStyleSheet(f"color: {color}; font-size: 11px; font-weight: 700;")
        else:
            self._lbl_neg_res.setText(txt)
            self._lbl_neg_res.setStyleSheet(f"color: {color}; font-size: 11px; font-weight: 700;")

        summaries = []
        if "positive" in self._detect_stages:
            summaries.append(f"Positif={self._detect_stages['positive']['event_count']} ev (target 3)")
        if "negative" in self._detect_stages:
            summaries.append(f"Negatif={self._detect_stages['negative']['event_count']} ev (target 0)")
        self._txt_actual.setText("; ".join(summaries))

        if "positive" in self._detect_stages and "negative" in self._detect_stages:
            both_ok = self._detect_stages["positive"]["passed"] and self._detect_stages["negative"]["passed"]
            sug = "PASS" if both_ok else "FAIL"
            self._lbl_suggested.setText(f"Saran: {sug}")
            self._lbl_progress.setText(f"Kedua tahap selesai — Saran: {sug}")

    # ── Countdown & Verdict Helpers ───────────────────────────────────

    def _start_countdown_then_run(self, params: dict[str, Any]) -> None:
        if self._busy or self._spec is None:
            return
        self._pending_action_params = params
        self._countdown_rem = 3
        self._update_countdown_labels(f"Bersiap... {self._countdown_rem}")
        self.set_busy(True)
        self._countdown_timer.start()

    def _on_countdown_tick(self) -> None:
        self._countdown_rem -= 1
        if self._countdown_rem > 0:
            self._update_countdown_labels(f"Bersiap... {self._countdown_rem}")
            return
        self._countdown_timer.stop()
        dur = self._handler.record_duration_sec if self._handler else 5
        self._update_countdown_labels(f"MEREKAM ({dur}s) — Lakukan aksi sekarang...")
        self._emit_action(self._pending_action_params)

    def _update_countdown_labels(self, msg: str) -> None:
        self._lbl_countdown.setText(msg)
        self._lbl_detect_cd.setText(msg)
        self._lbl_tdoa_cd.setText(msg)
        self._lbl_progress.setText(msg)

    def _emit_action(self, params: dict[str, Any]) -> None:
        if self._spec is None:
            return
        self._tabs.setCurrentIndex(0)
        self._txt_console.clear()
        self.run_single_action_requested.emit(self._spec.tc_id, params)

    def _save_verdict(self, status_val: str) -> None:
        if self._spec is None:
            return
        actual = self._txt_actual.text().strip()
        notes = self._txt_notes.text().strip()
        self._update_status_visuals(status_val)
        self.verdict_saved.emit(self._spec.tc_id, status_val, actual, notes)

    def _update_status_visuals(self, status_val: str) -> None:
        st = (status_val or "NOT RUN").upper()
        self._lbl_status_badge.setText(st)
        self._lbl_status_badge.setStyleSheet(STATUS_PILL_STYLES.get(st, STATUS_PILL_STYLES["NOT RUN"]))
        for key, btn in self._verdict_btns.items():
            btn.setStyleSheet(VERDICT_ACTIVE_STYLES[key] if key == st else VERDICT_INACTIVE_STYLE)

    @staticmethod
    def _clear_layout(lay) -> None:
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
