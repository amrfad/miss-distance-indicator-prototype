"""
Main Window Coordinator for MDI Integration Test Runner (Anti-Slop 1-Row Header).

- Top Bar 1 baris ramping: Workbook menu + Simpan, Target Connection Pill (klik untuk dialog),
  dan Profil HW (H0 | H1 | H2).
- Auto-sinkronisasi saran profil HW saat probe mendeteksi Zoom H8 aktif.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core.excel_catalog import load_test_cases, save_results_to_excel
from ..core.models import ConnectionConfig, HandlerOutcome, HW_DESCRIPTIONS, TestCaseSpec
from ..core.runner_engine import BatchAutoWorker, ProbeWorker, SingleActionWorker
from ..core.session_store import SessionStore
from ..handlers import get_handler_for_spec
from .connection_dialog import ConnectionSettingsDialog
from .explorer_panel import TestExplorerPanel
from .stage_panel import ExecutionStagePanel


REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_EXCEL_PATH = REPO_ROOT / "docs" / "testing" / "udara_hw_sw_integration_test_cases.xlsx"


class TestRunnerMainWindow(QMainWindow):
    __test__ = False

    def __init__(self, store: Optional[SessionStore] = None):
        super().__init__()
        self.setWindowTitle("MDI Integration Test Runner — Subsistem Udara")
        self.resize(1340, 820)

        self._store = store or SessionStore()
        self._conn = ConnectionConfig()
        self._excel_path: str = str(DEFAULT_EXCEL_PATH)
        self._sheet_name: str = ""
        self._active_hw: str = "H1"
        self._specs: list[TestCaseSpec] = []
        self._current_tc_id: Optional[str] = None
        self._hw_buttons: dict[str, QPushButton] = {}

        self._probe_worker: Optional[ProbeWorker] = None
        self._single_worker: Optional[SingleActionWorker] = None
        self._batch_worker: Optional[BatchAutoWorker] = None

        self._interactive_queue: list[str] = []
        self._queue_idx: int = 0

        self._restore_local_settings()
        self._build_ui()
        self._load_excel_workbook(self._excel_path, silent_if_missing=True)

    # ── UI Construction ───────────────────────────────────────────────

    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("centralWidget")
        root = QVBoxLayout(central)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(10)

        root.addWidget(self._build_top_bar())

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self._explorer = TestExplorerPanel()
        self._stage = ExecutionStagePanel()

        splitter.addWidget(self._explorer)
        splitter.addWidget(self._stage)
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 6)
        splitter.setSizes([470, 850])
        root.addWidget(splitter, 1)

        self.setCentralWidget(central)

        self._explorer.tc_selected.connect(self._on_tc_selected)
        self._explorer.run_checked_requested.connect(self._on_run_checked)
        self._explorer.run_all_auto_requested.connect(self._on_run_all_auto)
        self._explorer.start_guided_queue_requested.connect(self._on_start_guided_queue_btn)
        self._explorer.abort_requested.connect(self._on_abort)

        self._stage.run_single_action_requested.connect(self._on_run_single_action)
        self._stage.verdict_saved.connect(self._on_verdict_saved)
        self._stage.advance_queue_requested.connect(self._on_advance_queue)
        self._stage.exit_queue_requested.connect(self._exit_interactive_queue)

    def _build_top_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("card")
        bar.setFixedHeight(52)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(14, 6, 14, 6)
        lay.setSpacing(10)

        # Left: Brand + Workbook Menu + Save
        lbl_app = QLabel("MDI TEST RUNNER")
        lbl_app.setStyleSheet("color: #0f172a; font-size: 13px; font-weight: 800; letter-spacing: 0.8px;")
        lay.addWidget(lbl_app)

        sep1 = QFrame()
        sep1.setFrameShape(QFrame.Shape.VLine)
        sep1.setStyleSheet("color: #e2e8f0;")
        lay.addWidget(sep1)

        self._btn_file_menu = QToolButton()
        self._btn_file_menu.setText(f"{os.path.basename(self._excel_path)} ▾")
        self._btn_file_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._btn_file_menu.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_file_menu.setStyleSheet(
            "QToolButton { background: #f8fafc; color: #334155; border: 1px solid #cbd5e1; "
            "border-radius: 6px; padding: 5px 10px; font-size: 12px; font-weight: 600; }"
            "QToolButton:hover { border-color: #94a3b8; background: #ffffff; }"
            "QToolButton::menu-indicator { image: none; }"
        )
        fmenu = QMenu(self._btn_file_menu)
        for text, cb in (
            ("Buka Workbook (.xlsx)...", self._browse_excel),
            ("Reload Definisi dari Excel", self._reload_excel_preserving_session),
            ("Resume Sesi Terakhir", self._resume_saved_session),
            ("Simpan Salinan / Export Markdown...", self._export_report_dialog),
        ):
            act = QAction(text, self)
            act.triggered.connect(cb)
            fmenu.addAction(act)
        self._btn_file_menu.setMenu(fmenu)
        lay.addWidget(self._btn_file_menu)

        btn_save = QPushButton("Simpan Excel")
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save.setStyleSheet(
            "QPushButton { background-color: #ffffff; color: #0f172a; border: 1px solid #cbd5e1; "
            "border-radius: 6px; padding: 5px 12px; font-size: 12px; font-weight: 600; }"
            "QPushButton:hover { background-color: #f8fafc; border-color: #94a3b8; }"
        )
        btn_save.clicked.connect(self._save_to_current_excel)
        lay.addWidget(btn_save)

        lay.addStretch(1)

        # Center-Right: Connection Target Pill (klik untuk edit) + Quick Probe
        self._btn_conn_pill = QPushButton()
        self._btn_conn_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_conn_pill.setToolTip("Klik untuk mengubah Host, User, Password SSH, & Remote Dir")
        self._btn_conn_pill.clicked.connect(self._open_connection_dialog)
        self._refresh_conn_pill("Belum dicek", "#64748b")
        lay.addWidget(self._btn_conn_pill)

        self._btn_probe = QPushButton("Tes")
        self._btn_probe.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_probe.setToolTip("Tes koneksi SSH, systemd, ALSA Zoom, & REST API")
        self._btn_probe.setStyleSheet(
            "QPushButton { background-color: #ffffff; color: #334155; border: 1px solid #cbd5e1; "
            "border-radius: 6px; padding: 5px 10px; font-size: 12px; font-weight: 600; }"
            "QPushButton:hover { background-color: #f8fafc; border-color: #94a3b8; }"
        )
        self._btn_probe.clicked.connect(self._run_probe)
        lay.addWidget(self._btn_probe)

        sep2 = QFrame()
        sep2.setFrameShape(QFrame.Shape.VLine)
        sep2.setStyleSheet("color: #e2e8f0;")
        lay.addWidget(sep2)

        # Far Right: Hardware Profile Segmented Control
        lbl_hw = QLabel("HW:")
        lbl_hw.setStyleSheet("color: #64748b; font-size: 11px; font-weight: 700;")
        lay.addWidget(lbl_hw)

        seg_box = QFrame()
        seg_box.setStyleSheet("QFrame { background-color: #f1f5f9; border: 1px solid #cbd5e1; border-radius: 6px; }")
        seg_lay = QHBoxLayout(seg_box)
        seg_lay.setContentsMargins(2, 2, 2, 2)
        seg_lay.setSpacing(2)

        self._hw_group = QButtonGroup(self)
        self._hw_group.setExclusive(True)
        for hw_code in ("H0", "H1", "H2", "H3"):
            btn = QPushButton(hw_code)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(HW_DESCRIPTIONS[hw_code])
            btn.setChecked(hw_code == self._active_hw)
            btn.setStyleSheet(
                "QPushButton { background: transparent; color: #475569; border: none; border-radius: 4px; "
                "padding: 4px 10px; font-size: 11px; font-weight: 700; }"
                "QPushButton:checked { background-color: #2563eb; color: #ffffff; }"
            )
            btn.clicked.connect(lambda _c=False, hc=hw_code: self._on_hw_changed(hc))
            self._hw_group.addButton(btn)
            self._hw_buttons[hw_code] = btn
            seg_lay.addWidget(btn)

        lay.addWidget(seg_box)
        return bar

    def _refresh_conn_pill(self, status_text: str, dot_color: str) -> None:
        self._btn_conn_pill.setText(f"●  {self._conn.username}@{self._conn.host}  •  {status_text}")
        self._btn_conn_pill.setStyleSheet(
            f"QPushButton {{ background-color: #f8fafc; color: {dot_color}; border: 1px solid #cbd5e1; "
            "border-radius: 6px; padding: 5px 12px; font-size: 11px; font-weight: 700; }"
            "QPushButton:hover { background-color: #ffffff; border-color: #94a3b8; }"
        )

    # ── Settings & Connection Dialog ──────────────────────────────────

    def _restore_local_settings(self) -> None:
        s = self._store.load_settings()
        if "connection" in s and isinstance(s["connection"], dict):
            saved_pw = self._conn.password
            self._conn = ConnectionConfig.from_safe_dict(s["connection"])
            self._conn.password = saved_pw
        if s.get("excel_path") and os.path.exists(s["excel_path"]):
            self._excel_path = s["excel_path"]
        if s.get("active_hw") in ("H0", "H1", "H2", "H3"):
            self._active_hw = s["active_hw"]

    def _open_connection_dialog(self) -> None:
        dlg = ConnectionSettingsDialog(self._conn, self)
        if dlg.exec() == ConnectionSettingsDialog.DialogCode.Accepted:
            self._conn = dlg.get_config()
            self._store.save_settings(self._conn, self._excel_path, self._active_hw)
            self._run_probe()

    # ── Workbook Sync ─────────────────────────────────────────────────

    def _load_excel_workbook(self, path: str, silent_if_missing: bool = False) -> None:
        if not os.path.exists(path):
            if not silent_if_missing:
                QMessageBox.warning(self, "File Tidak Ditemukan", f"Tidak menemukan file Excel:\n{path}")
            return
        try:
            specs, sheet = load_test_cases(path)
        except Exception as exc:
            QMessageBox.critical(self, "Gagal Membaca Excel", str(exc))
            return

        self._excel_path = os.path.abspath(path)
        self._sheet_name = sheet
        self._btn_file_menu.setText(f"{os.path.basename(self._excel_path)} ▾")
        self._btn_file_menu.setToolTip(self._excel_path)
        self._specs = specs
        self._explorer.populate(self._specs, self._active_hw)
        self._store.save_settings(self._conn, self._excel_path, self._active_hw)

    def _browse_excel(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Pilih Workbook Test Cases (.xlsx)",
            os.path.dirname(self._excel_path) or str(REPO_ROOT),
            "Excel Workbook (*.xlsx)",
        )
        if path:
            self._load_excel_workbook(path)

    def _reload_excel_preserving_session(self) -> None:
        prev_map = {sp.tc_id: (sp.status, sp.actual, sp.notes) for sp in self._specs}
        self._load_excel_workbook(self._excel_path)
        for sp in self._specs:
            if sp.tc_id in prev_map:
                st, act, nt = prev_map[sp.tc_id]
                if st != "NOT RUN" or act or nt:
                    sp.status, sp.actual, sp.notes = st, act, nt
                    self._explorer.refresh_tc(sp.tc_id)
        if self._current_tc_id:
            self._on_tc_selected(self._current_tc_id)

    def _resume_saved_session(self) -> None:
        sess = self._store.load_session()
        if not sess:
            QMessageBox.information(self, "Resume Sesi", "Belum ada sesi tersimpan sebelumnya.")
            return
        n = self._store.apply_session_to_specs(self._specs, sess)
        for sp in self._specs:
            self._explorer.refresh_tc(sp.tc_id)
        if self._current_tc_id:
            self._on_tc_selected(self._current_tc_id)
        QMessageBox.information(self, "Sesi Dipulihkan", f"Memulihkan hasil {n} test case ({sess.get('saved_at', '-')}).")

    def _save_to_current_excel(self) -> None:
        if not self._specs:
            return
        try:
            out = save_results_to_excel(self._excel_path, self._excel_path, self._specs, self._sheet_name)
            QMessageBox.information(self, "Tersimpan ke Excel", f"Hasil berhasil ditulis ke:\n{out}")
        except PermissionError:
            QMessageBox.warning(
                self,
                "File Sedang Dibuka",
                "File Excel sedang dikunci aplikasi lain. Tutup Excel dulu atau gunakan 'Simpan Salinan / Export Markdown...'.",
            )
        except Exception as exc:
            QMessageBox.critical(self, "Gagal Menyimpan Excel", str(exc))

    def _export_report_dialog(self) -> None:
        if not self._specs:
            return
        ts = datetime.now().strftime("%Y%m%d_%H%M")
        default_name = f"udara_test_report_{self._active_hw}_{ts}.xlsx"
        target, sel_filter = QFileDialog.getSaveFileName(
            self,
            "Simpan Salinan Laporan Pengujian",
            str(Path(self._excel_path).parent / default_name),
            "Excel Report (*.xlsx);;Markdown Summary (*.md)",
        )
        if not target:
            return
        try:
            if target.lower().endswith(".md") or "Markdown" in sel_filter:
                out = self._store.export_markdown_report(
                    target, self._excel_path, self._active_hw, self._conn, self._specs
                )
            else:
                out = save_results_to_excel(self._excel_path, target, self._specs, self._sheet_name)
            QMessageBox.information(self, "Laporan Tersimpan", f"Berhasil diekspor ke:\n{out}")
        except Exception as exc:
            QMessageBox.critical(self, "Gagal Export", str(exc))

    # ── Hardware & Connection Handlers ────────────────────────────────

    def _on_hw_changed(self, hw_code: str) -> None:
        self._active_hw = hw_code
        if hw_code in self._hw_buttons:
            self._hw_buttons[hw_code].setChecked(True)
        self._explorer.set_active_hw(hw_code)
        self._store.save_settings(self._conn, self._excel_path, self._active_hw)
        if self._current_tc_id:
            self._on_tc_selected(self._current_tc_id)

    def _run_probe(self) -> None:
        self._btn_probe.setEnabled(False)
        self._refresh_conn_pill("Menghubungi...", "#2563eb")
        self._probe_worker = ProbeWorker(self._conn, self)
        self._probe_worker.finished_probe.connect(self._on_probe_done)
        self._probe_worker.start()

    def _on_probe_done(self, info: dict[str, Any]) -> None:
        self._btn_probe.setEnabled(True)
        if info.get("ssh_ok"):
            svc_txt = "svc:ON" if info.get("service_active") else "svc:OFF"
            rest_txt = f"REST:{info.get('rest_state')}" if info.get("rest_ok") else "REST:OFF"
            zoom_ok = bool(info.get("alsa_zoom_found"))
            zoom_txt = "Zoom:OK" if zoom_ok else "Zoom:N/A"
            self._refresh_conn_pill(f"SSH OK | {svc_txt} | {rest_txt} | {zoom_txt}", "#16a34a")

            # Auto-naikkan profil HW dari H0 -> H1 jika Zoom H8 terdeteksi!
            if zoom_ok and self._active_hw == "H0":
                self._on_hw_changed("H1")
        else:
            self._refresh_conn_pill("SSH GAGAL", "#dc2626")
            QMessageBox.warning(self, "Koneksi SSH Gagal", info.get("ssh_msg", "Tidak dapat terhubung."))

    # ── Selection & Verdict Persistence ───────────────────────────────

    def _find_spec(self, tc_id: str) -> Optional[TestCaseSpec]:
        return next((s for s in self._specs if s.tc_id == tc_id), None)

    def _on_tc_selected(self, tc_id: str) -> None:
        sp = self._find_spec(tc_id)
        if sp is None:
            return
        self._current_tc_id = tc_id
        saved_log = self._store.read_tc_log(tc_id)
        self._stage.load_spec(sp, self._active_hw, default_dmax=self._conn.d_max_meters, saved_log=saved_log)

    def _on_verdict_saved(self, tc_id: str, status: str, actual: str, notes: str) -> None:
        sp = self._find_spec(tc_id)
        if sp is None:
            return
        sp.status = status
        sp.actual = actual
        sp.notes = notes
        self._explorer.refresh_tc(tc_id)
        self._store.save_session(self._excel_path, self._active_hw, self._specs)

    # ── Single & Batch Execution Orchestration ────────────────────────

    def _set_global_busy(self, busy: bool) -> None:
        self._explorer.set_busy(busy)
        self._stage.set_busy(busy)

    def _on_run_single_action(self, tc_id: str, params: dict[str, Any]) -> None:
        sp = self._find_spec(tc_id)
        if sp is None:
            return
        if "d_max_meters" in params:
            self._conn.d_max_meters = float(params["d_max_meters"])

        self._set_global_busy(True)
        self._explorer.refresh_tc(tc_id, transient_status="RUNNING")

        self._single_worker = SingleActionWorker(self._conn, sp, self._active_hw, params=params, parent=self)
        self._single_worker.log_line.connect(self._stage.append_log)
        self._single_worker.progress_text.connect(self._stage.set_progress)
        self._single_worker.action_done.connect(self._on_single_done)
        self._single_worker.action_aborted.connect(self._on_single_aborted)
        self._single_worker.start()

    def _on_single_done(self, tc_id: str, outcome: HandlerOutcome) -> None:
        self._set_global_busy(False)
        sp = self._find_spec(tc_id)
        if sp is not None:
            handler = get_handler_for_spec(sp)
            if outcome.raw_log:
                self._store.save_tc_log(tc_id, outcome.raw_log)
            auto_commit = handler.is_auto_capable
            if self._current_tc_id == tc_id:
                self._stage.apply_outcome(outcome, auto_commit_verdict=auto_commit)
            elif auto_commit:
                sp.status = outcome.suggested_status
                sp.actual = outcome.actual_summary
                self._store.save_session(self._excel_path, self._active_hw, self._specs)
            self._explorer.refresh_tc(tc_id)

    def _on_single_aborted(self, tc_id: str, reason: str) -> None:
        self._set_global_busy(False)
        self._stage.set_progress(f"Dihentikan: {reason}")
        self._explorer.refresh_tc(tc_id)

    def _on_run_checked(self, tc_ids: list[str]) -> None:
        selected_specs = [s for s in self._specs if s.tc_id in set(tc_ids)]
        if selected_specs:
            self._launch_batch(selected_specs)

    def _on_run_all_auto(self) -> None:
        auto_specs = [
            s for s in self._specs
            if get_handler_for_spec(s).is_auto_capable
            and get_handler_for_spec(s).check_hw(self._active_hw, s)[0]
        ]
        if not auto_specs:
            QMessageBox.information(
                self,
                "Tidak Ada Test Otomatis",
                f"Tidak ada test otomatis yang kompatibel dengan profil {self._active_hw}.",
            )
            return
        self._launch_batch(auto_specs)

    def _launch_batch(self, specs_to_run: list[TestCaseSpec]) -> None:
        self._exit_interactive_queue()
        self._set_global_busy(True)

        self._batch_worker = BatchAutoWorker(self._conn, specs_to_run, self._active_hw, skip_incompatible_hw=True, parent=self)
        self._batch_worker.tc_started.connect(self._on_batch_tc_started)
        self._batch_worker.log_line.connect(self._on_batch_log)
        self._batch_worker.progress_text.connect(self._on_batch_progress)
        self._batch_worker.tc_finished.connect(self._on_batch_tc_finished)
        self._batch_worker.tc_skipped_hw.connect(self._on_batch_tc_skipped)
        self._batch_worker.batch_completed.connect(self._on_batch_completed)
        self._batch_worker.start()

    def _on_batch_tc_started(self, tc_id: str) -> None:
        self._explorer.select_tc(tc_id)
        self._explorer.refresh_tc(tc_id, transient_status="RUNNING")

    def _on_batch_log(self, tc_id: str, line: str) -> None:
        if self._current_tc_id == tc_id:
            self._stage.append_log(line)

    def _on_batch_progress(self, tc_id: str, txt: str) -> None:
        if self._current_tc_id == tc_id:
            self._stage.set_progress(txt)

    def _on_batch_tc_finished(self, tc_id: str, outcome: HandlerOutcome) -> None:
        sp = self._find_spec(tc_id)
        if sp is None:
            return
        if outcome.raw_log:
            self._store.save_tc_log(tc_id, outcome.raw_log)
        sp.status = outcome.suggested_status
        sp.actual = outcome.actual_summary
        self._explorer.refresh_tc(tc_id)
        self._store.save_session(self._excel_path, self._active_hw, self._specs)

        if self._current_tc_id == tc_id:
            self._stage.apply_outcome(outcome, auto_commit_verdict=False)
            self._stage._update_status_visuals(sp.status)

    def _on_batch_tc_skipped(self, tc_id: str, reason: str) -> None:
        sp = self._find_spec(tc_id)
        if sp is not None and sp.status == "NOT RUN":
            sp.status = "SKIPPED"
            sp.notes = f"[Auto-Skip {self._active_hw}] {reason}"
            self._explorer.refresh_tc(tc_id)

    def _on_batch_completed(self, interactive_tc_ids: list[str], was_aborted: bool) -> None:
        self._set_global_busy(False)
        self._store.save_session(self._excel_path, self._active_hw, self._specs)

        if was_aborted:
            self._stage.set_progress("Batch dihentikan oleh operator.")
            return

        if interactive_tc_ids:
            self._start_interactive_queue(interactive_tc_ids)
        else:
            QMessageBox.information(self, "Selesai", "Seluruh test otomatis pada pilihan Anda telah selesai dijalankan.")

    # ── Operator-Paced Interactive Queue ──────────────────────────────

    def _on_start_guided_queue_btn(self) -> None:
        ids = [
            s.tc_id for s in self._specs
            if not get_handler_for_spec(s).is_auto_capable
            and get_handler_for_spec(s).check_hw(self._active_hw, s)[0]
            and s.status != "PASS"
        ]
        if not ids:
            QMessageBox.information(
                self,
                "Antrean Kosong",
                f"Tidak ada test Semi-Manual / Manual yang belum PASS untuk profil {self._active_hw}.",
            )
            return
        self._start_interactive_queue(ids)

    def _start_interactive_queue(self, tc_ids: list[str]) -> None:
        self._interactive_queue = list(tc_ids)
        self._queue_idx = 0
        self._show_current_queue_item()

    def _show_current_queue_item(self) -> None:
        if not self._interactive_queue or self._queue_idx >= len(self._interactive_queue):
            self._exit_interactive_queue()
            QMessageBox.information(self, "Antrean Selesai", "Seluruh test interaktif dalam antrean telah dilalui.")
            return
        tc_id = self._interactive_queue[self._queue_idx]
        self._explorer.select_tc(tc_id)
        self._stage.set_queue_state(True, pos=self._queue_idx + 1, total=len(self._interactive_queue))

    def _on_advance_queue(self) -> None:
        self._queue_idx += 1
        self._show_current_queue_item()

    def _exit_interactive_queue(self) -> None:
        self._interactive_queue = []
        self._queue_idx = 0
        self._stage.set_queue_state(False)

    def _on_abort(self) -> None:
        if self._single_worker and self._single_worker.isRunning():
            self._single_worker.request_abort()
        if self._batch_worker and self._batch_worker.isRunning():
            self._batch_worker.request_abort()
