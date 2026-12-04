"""
Automated tests for tools/mdi_test_runner (Catalog, Handlers, SessionStore, & Offscreen UI).
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import openpyxl
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from tools.mdi_test_runner.core.excel_catalog import load_test_cases, save_results_to_excel  # noqa: E402
from tools.mdi_test_runner.core.models import (  # noqa: E402
    CheckMetric,
    ConnectionConfig,
    HandlerOutcome,
    MicChannelStat,
    TestCaseSpec,
    check_hw_compatibility,
)
from tools.mdi_test_runner.core.session_store import SessionStore  # noqa: E402
from tools.mdi_test_runner.handlers import get_handler_for_spec  # noqa: E402
from tools.mdi_test_runner.handlers.generic_manual import GenericManualHandler  # noqa: E402
from tools.mdi_test_runner.ui.main_window import TestRunnerMainWindow  # noqa: E402


REPO_ROOT = Path(__file__).resolve().parents[2]
ROOT_XLSX = REPO_ROOT / "udara_hw_sw_integration_test_cases.xlsx"


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_load_root_excel_all_19_cases():
    assert ROOT_XLSX.exists(), "Workbook utama di root harus tersedia"
    specs, sheet = load_test_cases(str(ROOT_XLSX))
    assert sheet == "Test Cases Udara"
    assert len(specs) == 19
    ids = [s.tc_id for s in specs]
    assert ids[0] == "TC-HW-01"
    assert ids[-1] == "TC-STR-04"
    assert all(s.status == "NOT RUN" for s in specs)


def test_all_19_handlers_registered_and_hw_rules():
    specs, _ = load_test_cases(str(ROOT_XLSX))
    for sp in specs:
        h = get_handler_for_spec(sp)
        assert not isinstance(h, GenericManualHandler), f"{sp.tc_id} harus punya handler khusus"

    # Cek exact_hw H0 pada TC-STR-02
    str02 = next(s for s in specs if s.tc_id == "TC-STR-02")
    h_str02 = get_handler_for_spec(str02)
    assert h_str02.exact_hw == "H0"
    ok_h1, _ = h_str02.check_hw("H1", str02)
    ok_h0, _ = h_str02.check_hw("H0", str02)
    assert not ok_h1
    assert ok_h0

    # Cek min_hw H2 pada TC-MIC-03
    mic03 = next(s for s in specs if s.tc_id == "TC-MIC-03")
    assert check_hw_compatibility("H1", mic03.min_hw)[0] is False
    assert check_hw_compatibility("H2", mic03.min_hw)[0] is True


def test_excel_writeback_preserves_formulas_and_handles_future_new_rows(tmp_path: Path):
    work_xlsx = tmp_path / "copy_tc.xlsx"
    shutil.copyfile(ROOT_XLSX, work_xlsx)

    # Tambahkan 1 baris TC masa depan langsung di Excel
    wb = openpyxl.load_workbook(work_xlsx, data_only=False)
    ws = wb["Test Cases Udara"]
    ws.append([
        "TC-NEW-99",
        "Mikrofon & Channel",
        "Uji Ekstensi Masa Depan",
        "Medium",
        "Manual",
        "H2",
        "1. Mic siap",
        "1. Lakukan uji baru",
        "1. Hasil sesuai",
        "",
        "NOT RUN",
        "",
    ])
    wb.save(work_xlsx)
    wb.close()

    specs, sheet = load_test_cases(str(work_xlsx))
    assert len(specs) == 20
    new_spec = specs[-1]
    assert new_spec.tc_id == "TC-NEW-99"
    # Harus otomatis fallback ke GenericManualHandler tanpa ubah kode!
    fallback_h = get_handler_for_spec(new_spec)
    assert isinstance(fallback_h, GenericManualHandler)
    assert fallback_h.ui_mode == "manual_generic"

    # Ubah beberapa status & simpan balik
    specs[0].status = "PASS"
    specs[0].actual = "ALSA hw:2,0 cocok"
    specs[0].notes = "Uji otomatis lancar"
    new_spec.status = "FAIL"
    new_spec.actual = "Masih perlu tuning"

    out_xlsx = tmp_path / "report_out.xlsx"
    save_results_to_excel(str(work_xlsx), str(out_xlsx), specs, sheet)

    wb2 = openpyxl.load_workbook(out_xlsx, data_only=False)
    ws2 = wb2["Test Cases Udara"]
    # Pastikan rumus baris 3 tetap berupa formula Excel & ter-update hingga baris 24
    assert ws2["B3"].value == "=COUNTA(A5:A24)"
    assert ws2["D3"].value == '=COUNTIF(K5:K24,"PASS")'
    assert ws2["F3"].value == '=COUNTIF(K5:K24,"FAIL")'
    assert ws2["J5"].value == "ALSA hw:2,0 cocok"
    assert ws2["K5"].value == "PASS"
    assert ws2["K24"].value == "FAIL"
    wb2.close()


def test_session_store_and_password_not_persisted(tmp_path: Path):
    store = SessionStore(base_dir=tmp_path)
    conn = ConnectionConfig(host="10.99.99.2", username="pi", password="secret_do_not_save")
    store.save_settings(conn, str(ROOT_XLSX), "H2")

    raw_text = store.settings_path.read_text(encoding="utf-8")
    assert "secret_do_not_save" not in raw_text

    specs = [
        TestCaseSpec("TC-HW-04", "Hardware & OS", "Storage", "High", "Otomatis", "H0", "", "", "", "40 GB free", "PASS", "OK"),
    ]
    store.save_session(str(ROOT_XLSX), "H0", specs)
    specs_fresh = [
        TestCaseSpec("TC-HW-04", "Hardware & OS", "Storage", "High", "Otomatis", "H0", "", "", ""),
    ]
    restored = store.apply_session_to_specs(specs_fresh, store.load_session())
    assert restored == 1
    assert specs_fresh[0].status == "PASS"
    assert specs_fresh[0].actual == "40 GB free"

    md_path = tmp_path / "summary.md"
    SessionStore.export_markdown_report(str(md_path), str(ROOT_XLSX), "H0", conn, specs_fresh)
    assert "TC-HW-04" in md_path.read_text(encoding="utf-8")


def test_ui_main_window_smoke_all_modes(qapp, tmp_path: Path):
    win = TestRunnerMainWindow(store=SessionStore(base_dir=tmp_path))
    assert len(win._specs) == 19

    # Kunjungi seluruh 19 TC + 1 TC baru generik untuk memastikan semua halaman QStackedWidget bebas error
    for sp in win._specs:
        win._explorer.select_tc(sp.tc_id)
        assert win._current_tc_id == sp.tc_id

    # Simulasikan hasil Mic Meter & Metrics pada TC-MIC-02
    win._explorer.select_tc("TC-MIC-02")
    dummy_outcome = HandlerOutcome(
        suggested_status="PASS",
        actual_summary="All 6 mics healthy",
        metrics=[CheckMetric("Dead Mic", "0 mic", passed=True)],
        mic_stats=[
            MicChannelStat(f"mic{i}", i + 4, rms_dbfs=-45.0, peak=0.12, dc_offset=0.0001, status="OK")
            for i in range(6)
        ],
    )
    win._stage.apply_outcome(dummy_outcome, auto_commit_verdict=False)
    assert win._stage._txt_actual.text() == "All 6 mics healthy"

    # Ganti profil HW H0 -> H2
    win._on_hw_changed("H0")
    win._on_hw_changed("H2")
    win.close()
