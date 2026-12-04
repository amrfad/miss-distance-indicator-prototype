"""
[IT-TOOL-01..05] Automated tests for tools/mdi_test_runner (Catalog, Handlers, SessionStore, & Offscreen UI).
"""

from __future__ import annotations

import shutil
from pathlib import Path

import openpyxl
import pytest

from tools.mdi_test_runner.core.excel_catalog import load_test_cases, save_results_to_excel
from tools.mdi_test_runner.core.models import (
    VALID_STATUSES,
    CheckMetric,
    ConnectionConfig,
    HandlerOutcome,
    MicChannelStat,
    TestCaseSpec,
    check_hw_compatibility,
)
from tools.mdi_test_runner.core.session_store import SessionStore
from tools.mdi_test_runner.handlers import get_handler_for_spec
from tools.mdi_test_runner.handlers.generic_manual import GenericManualHandler
from tools.mdi_test_runner.ui.main_window import TestRunnerMainWindow

REPO_ROOT = Path(__file__).resolve().parents[2]
CANONICAL_XLSX = REPO_ROOT / "docs" / "testing" / "udara_hw_sw_integration_test_cases.xlsx"


@pytest.mark.unit
def test_when_canonical_excel_loaded_then_schema_has_19_valid_cases():
    """IT-TOOL-01: Canonical Excel workbook contains 19 test cases with valid status enums."""
    assert CANONICAL_XLSX.exists(), "Workbook kanonik di docs/testing/ harus tersedia"
    specs, sheet = load_test_cases(str(CANONICAL_XLSX))
    assert sheet == "Test Cases Udara"
    assert len(specs) == 19
    assert specs[0].tc_id == "TC-HW-01"
    assert specs[-1].tc_id == "TC-STR-04"
    assert all(s.status in VALID_STATUSES for s in specs)


@pytest.mark.unit
def test_when_handlers_resolved_then_all_19_have_specific_handlers_and_hw_rules():
    """IT-TOOL-02: All 19 Excel cases map to dedicated handlers and enforce H0/H1/H2 rules."""
    specs, _ = load_test_cases(str(CANONICAL_XLSX))
    for sp in specs:
        h = get_handler_for_spec(sp)
        assert not isinstance(h, GenericManualHandler), f"{sp.tc_id} harus punya handler khusus"

    str02 = next(s for s in specs if s.tc_id == "TC-STR-02")
    h_str02 = get_handler_for_spec(str02)
    assert h_str02.exact_hw == "H0"
    assert h_str02.check_hw("H1", str02)[0] is False
    assert h_str02.check_hw("H0", str02)[0] is True

    mic03 = next(s for s in specs if s.tc_id == "TC-MIC-03")
    assert check_hw_compatibility("H1", mic03.min_hw)[0] is False
    assert check_hw_compatibility("H2", mic03.min_hw)[0] is True


@pytest.mark.unit
def test_when_results_written_to_excel_copy_then_preserves_formulas_and_handles_new_rows(tmp_path: Path):
    """IT-TOOL-03: Excel writeback preserves summary formulas and supports dynamic GenericManual rows."""
    work_xlsx = tmp_path / "copy_tc.xlsx"
    shutil.copyfile(CANONICAL_XLSX, work_xlsx)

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
    fallback_h = get_handler_for_spec(new_spec)
    assert isinstance(fallback_h, GenericManualHandler)
    assert fallback_h.ui_mode == "manual_generic"

    specs[0].status = "PASS"
    specs[0].actual = "ALSA hw:2,0 cocok"
    specs[0].notes = "Uji otomatis lancar"
    new_spec.status = "FAIL"
    new_spec.actual = "Masih perlu tuning"

    out_xlsx = tmp_path / "report_out.xlsx"
    save_results_to_excel(str(work_xlsx), str(out_xlsx), specs, sheet)

    wb2 = openpyxl.load_workbook(out_xlsx, data_only=False)
    ws2 = wb2["Test Cases Udara"]
    assert ws2["B3"].value == "=COUNTA(A5:A24)"
    assert ws2["D3"].value == '=COUNTIF(K5:K24,"PASS")'
    assert ws2["F3"].value == '=COUNTIF(K5:K24,"FAIL")'
    assert ws2["J5"].value == "ALSA hw:2,0 cocok"
    assert ws2["K5"].value == "PASS"
    assert ws2["K24"].value == "FAIL"
    wb2.close()


@pytest.mark.unit
def test_when_session_persisted_then_restores_results_without_saving_ssh_password(tmp_path: Path):
    """IT-TOOL-04: SessionStore persists progress and exports Markdown while redacting SSH passwords."""
    store = SessionStore(base_dir=tmp_path)
    conn = ConnectionConfig(host="10.99.99.2", username="pi", password="secret_do_not_save")
    store.save_settings(conn, str(CANONICAL_XLSX), "H2")

    assert "secret_do_not_save" not in store.settings_path.read_text(encoding="utf-8")

    specs = [
        TestCaseSpec("TC-HW-04", "Hardware & OS", "Storage", "High", "Otomatis", "H0", "", "", "", "40 GB free", "PASS", "OK"),
    ]
    store.save_session(str(CANONICAL_XLSX), "H0", specs)
    specs_fresh = [TestCaseSpec("TC-HW-04", "Hardware & OS", "Storage", "High", "Otomatis", "H0", "", "", "")]
    restored = store.apply_session_to_specs(specs_fresh, store.load_session())
    assert restored == 1
    assert specs_fresh[0].status == "PASS"
    assert specs_fresh[0].actual == "40 GB free"

    md_path = tmp_path / "summary.md"
    SessionStore.export_markdown_report(str(md_path), str(CANONICAL_XLSX), "H0", conn, specs_fresh)
    assert "TC-HW-04" in md_path.read_text(encoding="utf-8")


@pytest.mark.gui
def test_when_main_window_opened_then_visits_all_19_cases_and_applies_metrics(qapp, tmp_path: Path):
    """IT-TOOL-05: TestRunnerMainWindow loads all 19 cases, renders every page, and applies mic stats."""
    win = TestRunnerMainWindow(store=SessionStore(base_dir=tmp_path))
    assert len(win._specs) == 19

    for sp in win._specs:
        win._explorer.select_tc(sp.tc_id)
        assert win._current_tc_id == sp.tc_id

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

    win._on_hw_changed("H0")
    win._on_hw_changed("H2")
    win.close()
