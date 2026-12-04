"""
Left Panel: Clean Test Suite Explorer (Anti-Slop Desktop Layout).

- 3 kolom lega (Test Case, HW, Status) agar nama test case terbaca utuh tanpa terpotong.
- 1 tombol aksi primer ("Jalankan Terpilih") + dropdown preset ("Semua Otomatis", "Antrean Manual/Semi").
- Tanpa emoji dekoratif dan tanpa kompetisi warna tombol.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.models import TestCaseSpec
from ..handlers import get_handler_for_spec


STATUS_COLORS: dict[str, tuple[str, str]] = {
    "PASS": ("#dcfce7", "#166534"),
    "FAIL": ("#fee2e2", "#991b1b"),
    "BLOCKED": ("#fef3c7", "#92400e"),
    "SKIPPED": ("#f1f5f9", "#475569"),
    "RUNNING": ("#dbeafe", "#1d4ed8"),
    "NOT RUN": ("#ffffff", "#94a3b8"),
}


class TestExplorerPanel(QFrame):
    __test__ = False

    tc_selected = Signal(str)               # tc_id
    run_checked_requested = Signal(list)    # list[tc_id]
    run_all_auto_requested = Signal()
    start_guided_queue_requested = Signal()
    abort_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("card")
        self._specs: list[TestCaseSpec] = []
        self._active_hw: str = "H1"
        self._item_by_id: dict[str, QTreeWidgetItem] = {}
        self._updating_checks = False
        self._busy = False
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # Header + Compact Progress Counter
        hdr = QHBoxLayout()
        lbl_title = QLabel("TEST SUITE")
        lbl_title.setStyleSheet("color: #0f172a; font-size: 12px; font-weight: 700; letter-spacing: 0.8px;")
        self._lbl_summary = QLabel("0/0 PASS")
        self._lbl_summary.setStyleSheet("color: #64748b; font-size: 11px; font-weight: 600;")
        hdr.addWidget(lbl_title)
        hdr.addStretch()
        hdr.addWidget(self._lbl_summary)
        root.addLayout(hdr)

        # Filter + Search Row
        f_row = QHBoxLayout()
        f_row.setSpacing(6)
        self._cmb_filter = QComboBox()
        self._cmb_filter.addItems([
            "Semua",
            "Otomatis",
            "Semi-Manual / Manual",
            "Sesuai HW Aktif",
            "Belum PASS",
        ])
        self._cmb_filter.currentIndexChanged.connect(self._apply_filters)

        self._txt_search = QLineEdit()
        self._txt_search.setPlaceholderText("Filter ID / nama...")
        self._txt_search.textChanged.connect(self._apply_filters)

        f_row.addWidget(self._cmb_filter, 2)
        f_row.addWidget(self._txt_search, 3)
        root.addLayout(f_row)

        # Subtle selection links
        sel_row = QHBoxLayout()
        sel_row.setSpacing(8)
        btn_all = QPushButton("Pilih Semua")
        btn_none = QPushButton("Lepas Semua")
        for b in (btn_all, btn_none):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                "QPushButton { background: transparent; border: none; color: #2563eb; font-size: 11px; font-weight: 600; padding: 2px 4px; }"
                "QPushButton:hover { text-decoration: underline; }"
            )
        btn_all.clicked.connect(lambda: self._set_visible_checked(True))
        btn_none.clicked.connect(lambda: self._set_visible_checked(False))

        sel_row.addWidget(btn_all)
        sel_row.addWidget(btn_none)
        sel_row.addStretch()
        root.addLayout(sel_row)

        # 3-Column Tree (Category -> Test Case)
        self._tree = QTreeWidget()
        self._tree.setColumnCount(3)
        self._tree.setHeaderLabels(["Test Case", "HW", "Status"])
        self._tree.setRootIsDecorated(True)
        self._tree.setAlternatingRowColors(False)
        self._tree.setIndentation(16)
        self._tree.setStyleSheet(
            "QTreeWidget { border: 1px solid #e2e8f0; border-radius: 6px; background: #ffffff; outline: none; }"
            "QTreeWidget::item { padding: 5px 4px; border-bottom: 1px solid #f1f5f9; }"
            "QTreeWidget::item:selected { background-color: #eff6ff; color: #0f172a; }"
            "QHeaderView::section { background-color: #f8fafc; color: #475569; font-size: 11px; font-weight: 700; "
            "border: none; border-bottom: 1px solid #e2e8f0; padding: 6px 6px; }"
        )
        hdr_view = self._tree.header()
        hdr_view.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr_view.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr_view.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)

        self._tree.itemChanged.connect(self._on_item_changed)
        self._tree.currentItemChanged.connect(self._on_current_item_changed)
        root.addWidget(self._tree, 1)

        # Single Primary Action + Preset Menu + Contextual Abort
        act_row = QHBoxLayout()
        act_row.setSpacing(6)

        self._btn_run_checked = QPushButton("▸  Jalankan Terpilih (0)")
        self._btn_run_checked.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_run_checked.setStyleSheet(
            "QPushButton { background-color: #2563eb; color: #ffffff; border: none; border-radius: 6px; "
            "padding: 8px 12px; font-weight: 700; font-size: 12px; }"
            "QPushButton:hover { background-color: #1d4ed8; }"
            "QPushButton:disabled { background-color: #cbd5e1; color: #64748b; }"
        )
        self._btn_run_checked.clicked.connect(self._emit_run_checked)

        self._btn_presets = QToolButton()
        self._btn_presets.setText("Opsi ▾")
        self._btn_presets.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._btn_presets.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_presets.setStyleSheet(
            "QToolButton { background-color: #ffffff; color: #334155; border: 1px solid #cbd5e1; "
            "border-radius: 6px; padding: 7px 10px; font-weight: 600; font-size: 12px; }"
            "QToolButton:hover { background-color: #f8fafc; border-color: #94a3b8; }"
            "QToolButton::menu-indicator { image: none; }"
        )
        menu = QMenu(self._btn_presets)
        act_auto = QAction("Jalankan Semua Otomatis (Sesuai HW Aktif)", self)
        act_auto.triggered.connect(self.run_all_auto_requested.emit)
        act_queue = QAction("Mulai Antrean Semi-Manual & Manual (Sesuai HW)", self)
        act_queue.triggered.connect(self.start_guided_queue_requested.emit)
        menu.addAction(act_auto)
        menu.addAction(act_queue)
        self._btn_presets.setMenu(menu)

        self._btn_abort = QPushButton("Hentikan")
        self._btn_abort.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_abort.setStyleSheet(
            "QPushButton { background-color: #dc2626; color: #ffffff; border: none; border-radius: 6px; "
            "padding: 8px 12px; font-weight: 700; }"
            "QPushButton:hover { background-color: #b91c1c; }"
        )
        self._btn_abort.clicked.connect(self.abort_requested.emit)
        self._btn_abort.hide()

        act_row.addWidget(self._btn_run_checked, 1)
        act_row.addWidget(self._btn_presets)
        act_row.addWidget(self._btn_abort)
        root.addLayout(act_row)

    # ── Public API ────────────────────────────────────────────────────

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self._btn_run_checked.setEnabled(not busy and len(self.get_checked_tc_ids()) > 0)
        self._btn_presets.setEnabled(not busy)
        self._btn_abort.setVisible(busy)

    def populate(self, specs: list[TestCaseSpec], active_hw: str) -> None:
        self._specs = specs
        self._active_hw = active_hw
        self._item_by_id.clear()

        self._updating_checks = True
        self._tree.clear()

        by_cat: dict[str, list[TestCaseSpec]] = {}
        for sp in specs:
            by_cat.setdefault(sp.category, []).append(sp)

        bold_font = QFont()
        bold_font.setBold(True)

        for cat_name, cat_specs in by_cat.items():
            cat_item = QTreeWidgetItem(self._tree)
            cat_item.setText(0, f"{cat_name}  ({len(cat_specs)})")
            cat_item.setFont(0, bold_font)
            cat_item.setForeground(0, QBrush(QColor("#334155")))
            cat_item.setFlags(
                cat_item.flags()
                | Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsAutoTristate
            )
            cat_item.setCheckState(0, Qt.CheckState.Checked)

            for sp in cat_specs:
                child = QTreeWidgetItem(cat_item)
                child.setData(0, Qt.ItemDataRole.UserRole, sp.tc_id)
                child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                child.setCheckState(0, Qt.CheckState.Checked)
                self._item_by_id[sp.tc_id] = child
                self._render_child_item(child, sp)

            cat_item.setExpanded(True)

        self._updating_checks = False
        self._apply_filters()
        self._refresh_summary_and_button()

        if specs:
            self.select_tc(specs[0].tc_id)

    def set_active_hw(self, active_hw: str) -> None:
        self._active_hw = active_hw
        for sp in self._specs:
            item = self._item_by_id.get(sp.tc_id)
            if item is not None:
                self._render_child_item(item, sp)
        self._apply_filters()

    def refresh_tc(self, tc_id: str, transient_status: str | None = None) -> None:
        item = self._item_by_id.get(tc_id)
        sp = next((x for x in self._specs if x.tc_id == tc_id), None)
        if item is not None and sp is not None:
            self._render_child_item(item, sp, transient_status=transient_status)
        self._refresh_summary_and_button()

    def select_tc(self, tc_id: str) -> None:
        item = self._item_by_id.get(tc_id)
        if item is not None:
            self._tree.setCurrentItem(item)
            self._tree.scrollToItem(item)

    def get_checked_tc_ids(self) -> list[str]:
        checked: list[str] = []
        for sp in self._specs:
            item = self._item_by_id.get(sp.tc_id)
            if item is not None and not item.isHidden() and item.checkState(0) == Qt.CheckState.Checked:
                checked.append(sp.tc_id)
        return checked

    # ── Internal Helpers ──────────────────────────────────────────────

    def _render_child_item(
        self,
        item: QTreeWidgetItem,
        sp: TestCaseSpec,
        transient_status: str | None = None,
    ) -> None:
        handler = get_handler_for_spec(sp)
        mode_tag = "Auto" if handler.is_auto_capable else ("Semi" if handler.ui_mode.startswith("semi_") else "Manual")

        compat, reason = handler.check_hw(self._active_hw, sp)
        hw_txt = handler.exact_hw or sp.normalized_min_hw()
        if handler.exact_hw:
            hw_txt = f"={hw_txt}"
        if not compat:
            hw_txt = f"{hw_txt}!"

        st = (transient_status or sp.status or "NOT RUN").upper()
        bg_hex, fg_hex = STATUS_COLORS.get(st, STATUS_COLORS["NOT RUN"])

        item.setText(0, f"{sp.tc_id}  {sp.name}")
        item.setText(1, hw_txt)
        item.setText(2, "—" if st == "NOT RUN" else st)

        item.setToolTip(
            0,
            f"[{sp.tc_id}] {sp.name}\nMode: {mode_tag} (Excel: {sp.excel_type}) | Prioritas: {sp.priority}",
        )
        item.setToolTip(1, reason if not compat else f"Kompatibel dengan {self._active_hw}")

        item.setForeground(0, QBrush(QColor("#0f172a" if compat else "#94a3b8")))
        item.setForeground(1, QBrush(QColor("#b45309" if not compat else "#64748b")))

        item.setBackground(2, QBrush(QColor(bg_hex)))
        item.setForeground(2, QBrush(QColor(fg_hex)))
        st_font = QFont()
        st_font.setBold(st != "NOT RUN")
        item.setFont(2, st_font)

    def _apply_filters(self) -> None:
        mode_idx = self._cmb_filter.currentIndex()
        query = self._txt_search.text().strip().lower()

        for sp in self._specs:
            item = self._item_by_id.get(sp.tc_id)
            if item is None:
                continue
            handler = get_handler_for_spec(sp)
            compat, _ = handler.check_hw(self._active_hw, sp)

            visible = True
            if mode_idx == 1 and not handler.is_auto_capable:
                visible = False
            elif mode_idx == 2 and handler.is_auto_capable:
                visible = False
            elif mode_idx == 3 and not compat:
                visible = False
            elif mode_idx == 4 and sp.status == "PASS":
                visible = False

            if visible and query:
                haystack = f"{sp.tc_id} {sp.name} {sp.category}".lower()
                if query not in haystack:
                    visible = False

            item.setHidden(not visible)

        for i in range(self._tree.topLevelItemCount()):
            cat_item = self._tree.topLevelItem(i)
            if cat_item is None:
                continue
            any_vis = any(not cat_item.child(j).isHidden() for j in range(cat_item.childCount()))
            cat_item.setHidden(not any_vis)

        self._refresh_summary_and_button()

    def _set_visible_checked(self, checked: bool) -> None:
        self._updating_checks = True
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for sp in self._specs:
            item = self._item_by_id.get(sp.tc_id)
            if item is not None and not item.isHidden():
                item.setCheckState(0, state)
        self._updating_checks = False
        self._refresh_summary_and_button()

    def _on_item_changed(self, _item: QTreeWidgetItem, _col: int) -> None:
        if self._updating_checks:
            return
        self._refresh_summary_and_button()

    def _on_current_item_changed(self, current: QTreeWidgetItem | None, _prev: QTreeWidgetItem | None) -> None:
        if current is None:
            return
        tc_id = current.data(0, Qt.ItemDataRole.UserRole)
        if tc_id:
            self.tc_selected.emit(str(tc_id))

    def _refresh_summary_and_button(self) -> None:
        total = len(self._specs)
        n_pass = sum(1 for s in self._specs if s.status == "PASS")
        n_fail = sum(1 for s in self._specs if s.status == "FAIL")
        self._lbl_summary.setText(f"{n_pass}/{total} PASS  •  {n_fail} FAIL")

        checked_ids = self.get_checked_tc_ids()
        self._btn_run_checked.setText(f"▸  Jalankan Terpilih ({len(checked_ids)})")
        if not self._busy:
            self._btn_run_checked.setEnabled(len(checked_ids) > 0)

    def _emit_run_checked(self) -> None:
        ids = self.get_checked_tc_ids()
        if ids:
            self.run_checked_requested.emit(ids)
