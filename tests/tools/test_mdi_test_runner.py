"""
[IT-TOOL-01..05] Automated tests for tools/mdi_test_runner (Catalog, Handlers, SessionStore, & Offscreen UI).
"""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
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
from tools.mdi_test_runner.core.transport import build_remote_python_command
from tools.mdi_test_runner.handlers import get_handler_for_spec
from tools.mdi_test_runner.handlers.e2e_transceiver import parse_uhd_devices_output
from tools.mdi_test_runner.handlers.generic_manual import GenericManualHandler
from tools.mdi_test_runner.handlers.hw_os import evaluate_throttled_delta
from tools.mdi_test_runner.handlers.mic_channel import compute_envelope_lag_ms
from tools.mdi_test_runner.handlers.pipeline import compute_max_loop_closure_ms
from tools.mdi_test_runner.ui.main_window import TestRunnerMainWindow

REPO_ROOT = Path(__file__).resolve().parents[2]
CANONICAL_XLSX = REPO_ROOT / "docs" / "testing" / "udara_hw_sw_integration_test_cases.xlsx"


@pytest.mark.unit
def test_when_canonical_excel_loaded_then_schema_has_26_valid_cases():
    """IT-TOOL-01: Canonical Excel workbook contains 26 test cases in 6 field phases with valid statuses."""
    assert CANONICAL_XLSX.exists(), "Workbook kanonik di docs/testing/ harus tersedia"
    specs, sheet = load_test_cases(str(CANONICAL_XLSX))
    assert sheet == "Test Cases Udara"
    assert len(specs) == 26
    assert specs[0].tc_id == "TC-HW-04"
    assert specs[-1].tc_id == "TC-E2E-05"
    assert all(s.status in VALID_STATUSES for s in specs)


@pytest.mark.unit
def test_when_handlers_resolved_then_all_26_have_specific_handlers_and_hw_rules():
    """IT-TOOL-02: All 26 Excel cases map to dedicated handlers and enforce H0/H1/H2/H3 rules."""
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

    int02 = next(s for s in specs if s.tc_id == "TC-INT-02")
    assert int02.min_hw == "H2"
    assert get_handler_for_spec(int02).ui_mode == "semi_acoustic"

    e2e01 = next(s for s in specs if s.tc_id == "TC-E2E-01")
    assert e2e01.min_hw == "H3"
    assert check_hw_compatibility("H2", e2e01.min_hw)[0] is False
    assert check_hw_compatibility("H3", e2e01.min_hw)[0] is True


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
    assert len(specs) == 27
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
    assert ws2["B3"].value == "=COUNTA(A5:A31)"
    assert ws2["D3"].value == '=COUNTIF(K5:K31,"PASS")'
    assert ws2["F3"].value == '=COUNTIF(K5:K31,"FAIL")'
    assert ws2["J5"].value == "ALSA hw:2,0 cocok"
    assert ws2["K5"].value == "PASS"
    assert ws2["K31"].value == "FAIL"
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
def test_when_main_window_opened_then_visits_all_26_cases_and_applies_metrics(qapp, tmp_path: Path):
    """IT-TOOL-05: TestRunnerMainWindow loads all 26 cases, renders every page, and applies mic stats."""
    win = TestRunnerMainWindow(store=SessionStore(base_dir=tmp_path))
    assert len(win._specs) == 26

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


@pytest.mark.unit
def test_when_remote_python_cmd_built_then_strictly_requires_venv():
    """IT-TOOL-06: build_remote_python_command fails fast on missing .venv without falling back to python3."""
    cmd = build_remote_python_command("/home/pi/udara", "cHJpbnQoMSk=")
    assert "/home/pi/udara/.venv/bin/python" in cmd
    assert "VENV_NOT_FOUND" in cmd
    assert "PY=python3" not in cmd


@pytest.mark.unit
@pytest.mark.parametrize(
    "before,after,exp_active,exp_delta",
    [
        ("throttled=0x0", "throttled=0x0", True, True),
        ("throttled=0x50000", "throttled=0x50000", True, True),
        ("throttled=0x0", "throttled=0x50005", False, False),
        ("", "throttled=0x0", False, False),
    ],
)
def test_when_throttled_delta_evaluated_then_isolates_sticky_boot_bits(before, after, exp_active, exp_delta):
    """IT-TOOL-07: evaluate_throttled_delta ignores prior sticky boot bits while catching new or active flags."""
    active_ok, delta_ok, _ = evaluate_throttled_delta(before, after)
    assert active_ok is exp_active
    assert delta_ok is exp_delta


@pytest.mark.unit
def test_when_loop_closure_checked_then_detects_inconsistent_tdoa_triples():
    """IT-TOOL-08: compute_max_loop_closure_ms returns ~0 for consistent TDOAs and catches broken triples."""
    consistent = {"mic0-mic1": 0.002, "mic1-mic2": -0.001, "mic0-mic2": 0.001}
    assert compute_max_loop_closure_ms(consistent) == pytest.approx(0.0, abs=1e-6)

    broken = {"mic0-mic1": 0.002, "mic1-mic2": -0.001, "mic0-mic2": 0.003}
    assert compute_max_loop_closure_ms(broken) == pytest.approx(2.0, abs=1e-3)


@pytest.mark.unit
def test_when_envelope_lag_computed_then_recovers_delay_despite_phase_inversion():
    """IT-TOOL-09: compute_envelope_lag_ms recovers exact sample delay even with inverted signal polarity."""
    sr = 48000
    n = 4800
    ref = np.zeros(n, dtype=np.float32)
    tgt = np.zeros(n, dtype=np.float32)
    ref[1000:1020] = 0.8
    # Geser +48 sample (+1.0 ms) dan balik polaritasnya
    tgt[1048:1068] = -0.8
    lag_ms = compute_envelope_lag_ms(ref, tgt, sr)
    assert lag_ms == pytest.approx(1.0, abs=0.05)


@pytest.mark.unit
@pytest.mark.parametrize(
    "raw_output,expected_ok",
    [
        (
            "[INFO] [UHD] Win32; Microsoft Visual C++\n"
            "--------------------------------------------------\n"
            "-- UHD Device 0\n"
            "--------------------------------------------------\n"
            "Device Address:\n"
            "    serial: 3123456\n"
            "    name: MyB210\n"
            "    type: b200\n",
            True,
        ),
        ("No UHD Devices Found", False),
        ("", False),
    ],
)
def test_when_uhd_devices_output_parsed_then_distinguishes_device_from_no_device(raw_output, expected_ok):
    """IT-TOOL-10: parse_uhd_devices_output detects USRP serial/type and avoids false-pass on 'No UHD Devices Found'."""
    ok, _ = parse_uhd_devices_output(raw_output)
    assert ok is expected_ok
