"""
Generator Excel untuk seluruh Automated Test Cases (`tests/`) — MDI Prototype.

Membaca struktur AST test di `tests/` (ID kategori pada docstring, marker pytest,
jumlah parameterisasi, dan kontrak yang diuji), opsional menjalankan `pytest --junitxml`
untuk mengisi status PASS/FAIL & durasi aktual, lalu menghasilkan workbook:
    docs/testing/automated_test_cases.xlsx

Penggunaan:
    python tools/export_automated_tests_excel.py
    python tools/export_automated_tests_excel.py --no-run
    python tools/export_automated_tests_excel.py --output docs/testing/automated_test_cases.xlsx
"""

from __future__ import annotations

import argparse
import ast
import datetime
import pathlib
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Optional

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
TESTS_DIR = REPO_ROOT / "tests"
DEFAULT_OUTPUT = REPO_ROOT / "docs" / "testing" / "automated_test_cases.xlsx"

CATEGORY_META: dict[str, tuple[str, str]] = {
    "UT-DSP": ("1. Audio DSP, Filter, & Event Detection", "L1 Unit"),
    "UT-TDOA": ("2. Estimasi TDOA (GCC-PHAT & ECCCT)", "L1 Unit"),
    "UT-SSL": ("3. Sound Source Localization & Kalibrasi", "L1 Unit"),
    "UT-CFG": ("4. Manajemen Konfigurasi", "L1 Unit"),
    "UT-IO": ("5. Protokol Serial, File Transfer, JSON, & Merge", "L2 Protocol"),
    "IT-COM": ("6. Integrasi Komunikasi (SDR IPC & Pipeline)", "L2 Integration"),
    "IT-GUI": ("7. Antarmuka Desktop PySide6 (Offscreen)", "L2 GUI"),
    "IT-TOOL": ("8. Validasi Test Runner & Katalog Excel", "L2 Tooling"),
}

SUBSYSTEM_LABELS = {
    "udara": "Udara",
    "darat": "Darat",
    "tools": "Tools",
}

ID_DOC_RE = re.compile(r"^([A-Z]+-[A-Z]+-\d+):\s*(.+)", re.DOTALL)


@dataclass
class AutomatedTestRow:
    tc_id: str
    category: str
    layer: str
    subsystem: str
    node_ref: str
    marker: str
    param_count: int
    expected_contract: str
    actual_result: str = ""
    status: str = "NOT RUN"
    notes: str = ""


def _extract_module_markers(tree: ast.Module) -> list[str]:
    markers: list[str] = []
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name) and target.id == "pytestmark":
                    markers.extend(_extract_marker_names(stmt.value))
    return markers


def _extract_marker_names(node: ast.AST) -> list[str]:
    found: list[str] = []
    if isinstance(node, (ast.List, ast.Tuple)):
        for elt in node.elts:
            found.extend(_extract_marker_names(elt))
    elif isinstance(node, ast.Attribute):
        if isinstance(node.value, ast.Attribute) and node.value.attr == "mark":
            found.append(node.attr)
    elif isinstance(node, ast.Call):
        found.extend(_extract_marker_names(node.func))
    return found


def _count_parametrize_cases(func: ast.FunctionDef) -> int:
    total = 1
    for dec in func.decorator_list:
        if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute):
            if dec.func.attr == "parametrize" and len(dec.args) >= 2:
                arg_values = dec.args[1]
                if isinstance(arg_values, (ast.List, ast.Tuple)):
                    total *= max(1, len(arg_values.elts))
    return total


def _infer_prefix(subsystem: str, marker: str, rel_path: str) -> str:
    if subsystem == "tools":
        return "IT-TOOL"
    if "gui" in marker:
        return "IT-GUI"
    if "integration" in marker:
        return "IT-COM"
    if "tdoa" in rel_path or "eccct" in rel_path:
        return "UT-TDOA"
    if "ssl" in rel_path or "calibration" in rel_path:
        return "UT-SSL"
    if "config" in rel_path:
        return "UT-CFG"
    if any(k in rel_path for k in ("serial", "file_transfer", "json_receiver", "session_merger")):
        return "UT-IO"
    return "UT-DSP"


def discover_test_rows() -> list[AutomatedTestRow]:
    rows: list[AutomatedTestRow] = []
    auto_counters: dict[str, int] = {}

    for path in sorted(TESTS_DIR.rglob("test_*.py")):
        rel = path.relative_to(REPO_ROOT).as_posix()
        parts = path.relative_to(TESTS_DIR).parts
        subsystem_key = parts[0] if len(parts) > 1 else "other"
        subsystem = SUBSYSTEM_LABELS.get(subsystem_key, subsystem_key.title())

        tree = ast.parse(path.read_text(encoding="utf-8"))
        mod_markers = _extract_module_markers(tree)

        for node in ast.walk(tree):
            if not (isinstance(node, ast.FunctionDef) and node.name.startswith("test_")):
                continue

            func_markers: list[str] = []
            for dec in node.decorator_list:
                for m in _extract_marker_names(dec):
                    if m != "parametrize" and m not in func_markers:
                        func_markers.append(m)
            all_markers = func_markers or mod_markers or ["unit"]
            marker_str = ", ".join(dict.fromkeys(all_markers))

            doc = (ast.get_docstring(node) or "").strip()
            match = ID_DOC_RE.match(doc)
            if match:
                tc_id = match.group(1).strip()
                contract = " ".join(match.group(2).split())
                prefix = tc_id.rsplit("-", 1)[0]
            else:
                prefix = _infer_prefix(subsystem_key, marker_str, rel)
                auto_counters[prefix] = auto_counters.get(prefix, 90) + 1
                tc_id = f"{prefix}-{auto_counters[prefix]:02d}"
                contract = " ".join(doc.split()) if doc else node.name.replace("_", " ")

            category, layer = CATEGORY_META.get(prefix, ("9. Lain-lain", "L1 Unit"))
            param_count = _count_parametrize_cases(node)

            rows.append(
                AutomatedTestRow(
                    tc_id=tc_id,
                    category=category,
                    layer=layer,
                    subsystem=subsystem,
                    node_ref=f"{rel}::{node.name}",
                    marker=marker_str,
                    param_count=param_count,
                    expected_contract=contract,
                )
            )

    rows.sort(key=lambda r: (r.category, r.tc_id, r.node_ref))
    return rows


def run_pytest_and_attach_results(rows: list[AutomatedTestRow]) -> None:
    """Jalankan pytest dengan --junitxml lalu petakan hasil ke masing-masing fungsi test."""
    with tempfile.TemporaryDirectory() as tmpdir:
        xml_path = pathlib.Path(tmpdir) / "junit.xml"
        cmd = [sys.executable, "-m", "pytest", f"--junitxml={xml_path}", "-q"]
        proc = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True)
        if not xml_path.exists():
            raise RuntimeError(f"Pytest gagal menghasilkan junitxml (rc={proc.returncode}):\n{proc.stdout}\n{proc.stderr}")

        tree = ET.parse(xml_path)
        root = tree.getroot()

        # Kumpulkan per (file_module, base_func_name)
        grouped: dict[tuple[str, str], list[tuple[str, float, str]]] = {}
        for tc in root.iter("testcase"):
            classname = tc.attrib.get("classname", "")
            raw_name = tc.attrib.get("name", "")
            base_name = raw_name.split("[", 1)[0]
            duration = float(tc.attrib.get("time", "0.0") or 0.0)

            outcome = "PASS"
            detail = ""
            if tc.find("failure") is not None:
                outcome = "FAIL"
                detail = (tc.find("failure").attrib.get("message") or "").strip()  # type: ignore[union-attr]
            elif tc.find("error") is not None:
                outcome = "FAIL"
                detail = (tc.find("error").attrib.get("message") or "").strip()  # type: ignore[union-attr]
            elif tc.find("skipped") is not None:
                outcome = "SKIPPED"
                detail = (tc.find("skipped").attrib.get("message") or "").strip()  # type: ignore[union-attr]

            # classname contoh: tests.darat.test_file_transfer (atau ...TestClass)
            mod_parts = [p for p in classname.split(".") if not p[:1].isupper()]
            mod_rel = "/".join(mod_parts) + ".py"
            grouped.setdefault((mod_rel, base_name), []).append((outcome, duration, detail))

        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        for row in rows:
            rel_path, func_name = row.node_ref.split("::", 1)
            entries = grouped.get((rel_path, func_name), [])
            if not entries:
                continue
            total_t = sum(e[1] for e in entries)
            passed_n = sum(1 for e in entries if e[0] == "PASS")
            failed_n = sum(1 for e in entries if e[0] == "FAIL")
            skipped_n = sum(1 for e in entries if e[0] == "SKIPPED")

            row.param_count = len(entries)
            if failed_n > 0:
                row.status = "FAIL"
                first_err = next((e[2] for e in entries if e[0] == "FAIL" and e[2]), "Assertion failed")
                row.actual_result = f"{passed_n}/{len(entries)} passed, {failed_n} failed: {first_err[:120]}"
            elif skipped_n == len(entries):
                row.status = "SKIPPED"
                row.actual_result = f"Skipped ({entries[0][2][:100]})"
            else:
                row.status = "PASS"
                row.actual_result = f"{passed_n}/{len(entries)} pytest case(s) passed"
            row.notes = f"[{stamp}] {total_t:.2f}s"


def build_excel(rows: list[AutomatedTestRow], output_path: pathlib.Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Automated Test Cases"

    # Styles (selaras dengan docs/testing/udara_hw_sw_integration_test_cases.xlsx)
    navy_fill = PatternFill("solid", fgColor="2C4D75")
    sub_fill = PatternFill("solid", fgColor="D9E2F3")
    summary_fill = PatternFill("solid", fgColor="F2F4F8")
    zebra_fill = PatternFill("solid", fgColor="F9FAFC")

    status_fills = {
        "PASS": PatternFill("solid", fgColor="DCFCE7"),
        "FAIL": PatternFill("solid", fgColor="FEE2E2"),
        "SKIPPED": PatternFill("solid", fgColor="FEF9C3"),
        "NOT RUN": PatternFill("solid", fgColor="F1F5F9"),
    }
    status_fonts = {
        "PASS": Font(name="Calibri", size=10, bold=True, color="166534"),
        "FAIL": Font(name="Calibri", size=10, bold=True, color="991B1B"),
        "SKIPPED": Font(name="Calibri", size=10, bold=True, color="854D0E"),
        "NOT RUN": Font(name="Calibri", size=10, bold=True, color="475569"),
    }

    thin_side = Side(style="thin", color="CBD5E1")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    # Row 1 & 2: Banner
    ws.merge_cells("A1:K1")
    ws["A1"] = "AUTOMATED TEST CASES (UNIT, PROTOKOL, INTEGRASI, & GUI) — MDI PROTOTYPE"
    ws["A1"].font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
    ws["A1"].fill = navy_fill
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:K2")
    ws["A2"] = (
        "Sumber: tests/ (pytest) | Konfigurasi: pyproject.toml | "
        "Generator: tools/export_automated_tests_excel.py"
    )
    ws["A2"].font = Font(name="Calibri", size=10, italic=True, color="1E293B")
    ws["A2"].fill = sub_fill
    ws["A2"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[2].height = 20

    last_row = 4 + len(rows)
    # Row 3: Formula summary bar
    summary_cells = [
        ("A3", "Total Fungsi:"),
        ("B3", f"=COUNTA(A5:A{last_row})"),
        ("C3", "Total Pytest Cases:"),
        ("D3", f"=SUM(G5:G{last_row})"),
        ("E3", "PASS:"),
        ("F3", f'=COUNTIF(J5:J{last_row},"PASS")'),
        ("G3", "FAIL:"),
        ("H3", f'=COUNTIF(J5:J{last_row},"FAIL")'),
        ("I3", "SKIPPED:"),
        ("J3", f'=COUNTIF(J5:J{last_row},"SKIPPED")'),
        ("K3", f'="NOT RUN: " & COUNTIF(J5:J{last_row},"NOT RUN")'),
    ]
    for coord, val in summary_cells:
        c = ws[coord]
        c.value = val
        c.fill = summary_fill
        c.font = Font(name="Calibri", size=10, bold=True, color="0F172A")
        c.alignment = Alignment(horizontal="center" if coord[0] in "BDFHJ" else "right", vertical="center")
        c.border = border
    ws.row_dimensions[3].height = 22

    # Row 4: Table Headers
    headers = [
        "ID",
        "Kategori",
        "Layer",
        "Subsistem",
        "File & Function Pytest",
        "Marker",
        "Jml Kasus",
        "Kontrak / Expected Result",
        "Actual Result",
        "Status",
        "Tgl Uji & Durasi",
    ]
    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=4, column=col_idx, value=h)
        cell.fill = navy_fill
        cell.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border
    ws.row_dimensions[4].height = 26

    # Data rows
    for idx, row in enumerate(rows, start=5):
        vals = [
            row.tc_id,
            row.category,
            row.layer,
            row.subsystem,
            row.node_ref,
            row.marker,
            row.param_count,
            row.expected_contract,
            row.actual_result,
            row.status,
            row.notes,
        ]
        bg = zebra_fill if idx % 2 == 1 else PatternFill(fill_type=None)
        for col_idx, v in enumerate(vals, start=1):
            c = ws.cell(row=idx, column=col_idx, value=v)
            c.border = border
            c.font = Font(name="Calibri", size=10, bold=(col_idx == 1), color="0F172A")
            if col_idx == 10:
                c.fill = status_fills.get(row.status, status_fills["NOT RUN"])
                c.font = status_fonts.get(row.status, status_fonts["NOT RUN"])
                c.alignment = Alignment(horizontal="center", vertical="center")
            elif col_idx in (1, 3, 4, 6, 7, 11):
                if bg.fill_type:
                    c.fill = bg
                c.alignment = Alignment(
                    horizontal="center" if col_idx in (1, 3, 4, 6, 7) else "left",
                    vertical="center",
                    wrap_text=True,
                )
            else:
                if bg.fill_type:
                    c.fill = bg
                c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

    widths = {
        1: 12,
        2: 36,
        3: 13,
        4: 11,
        5: 54,
        6: 13,
        7: 11,
        8: 56,
        9: 28,
        10: 11,
        11: 21,
    }
    for col_idx, w in widths.items():
        ws.column_dimensions[get_column_letter(col_idx)].width = w

    ws.freeze_panes = "A5"
    ws.auto_filter.ref = f"A4:K{last_row}"

    # Sheet 2: Ringkasan Kategori (dinamis via COUNTIF/SUMIF)
    ws_sum = wb.create_sheet("Ringkasan Kategori")
    ws_sum.merge_cells("A1:G1")
    ws_sum["A1"] = "RINGKASAN COVERAGE OTOMATIS PER KATEGORI NON-REDUNDAN"
    ws_sum["A1"].font = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
    ws_sum["A1"].fill = navy_fill
    ws_sum["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws_sum.row_dimensions[1].height = 26

    sum_headers = ["Kategori", "Layer", "Jml Fungsi Test", "Total Pytest Cases", "PASS", "FAIL", "NOT RUN"]
    for col_idx, h in enumerate(sum_headers, start=1):
        c = ws_sum.cell(row=3, column=col_idx, value=h)
        c.fill = navy_fill
        c.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = border
    ws_sum.row_dimensions[3].height = 24

    ordered_cats = list(CATEGORY_META.values())
    for i, (cat_name, layer_name) in enumerate(ordered_cats, start=4):
        src_sheet = "'Automated Test Cases'"
        row_vals = [
            cat_name,
            layer_name,
            f'=COUNTIF({src_sheet}!$B$5:$B${last_row}, A{i})',
            f'=SUMIF({src_sheet}!$B$5:$B${last_row}, A{i}, {src_sheet}!$G$5:$G${last_row})',
            f'=COUNTIFS({src_sheet}!$B$5:$B${last_row}, A{i}, {src_sheet}!$J$5:$J${last_row}, "PASS")',
            f'=COUNTIFS({src_sheet}!$B$5:$B${last_row}, A{i}, {src_sheet}!$J$5:$J${last_row}, "FAIL")',
            f'=COUNTIFS({src_sheet}!$B$5:$B${last_row}, A{i}, {src_sheet}!$J$5:$J${last_row}, "NOT RUN")',
        ]
        for col_idx, v in enumerate(row_vals, start=1):
            c = ws_sum.cell(row=i, column=col_idx, value=v)
            c.border = border
            c.font = Font(name="Calibri", size=10)
            c.alignment = Alignment(
                horizontal="left" if col_idx == 1 else "center",
                vertical="center",
            )

    tot_r = 4 + len(ordered_cats)
    ws_sum.cell(row=tot_r, column=1, value="TOTAL").font = Font(name="Calibri", size=10, bold=True)
    ws_sum.cell(row=tot_r, column=1).border = border
    ws_sum.cell(row=tot_r, column=2, value="-").border = border
    ws_sum.cell(row=tot_r, column=2).alignment = Alignment(horizontal="center", vertical="center")
    for col_idx in range(3, 8):
        col_ltr = get_column_letter(col_idx)
        c = ws_sum.cell(row=tot_r, column=col_idx, value=f"=SUM({col_ltr}4:{col_ltr}{tot_r - 1})")
        c.font = Font(name="Calibri", size=10, bold=True)
        c.fill = summary_fill
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = border

    for col_idx, w in {1: 42, 2: 14, 3: 16, 4: 18, 5: 10, 6: 10, 7: 10}.items():
        ws_sum.column_dimensions[get_column_letter(col_idx)].width = w

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Export automated pytest cases ke workbook Excel.")
    parser.add_argument("--output", type=pathlib.Path, default=DEFAULT_OUTPUT, help="Path output file .xlsx")
    parser.add_argument("--no-run", action="store_true", help="Jangan jalankan pytest (set semua status ke NOT RUN)")
    args = parser.parse_args(argv)

    rows = discover_test_rows()
    if not args.no_run:
        run_pytest_and_attach_results(rows)

    build_excel(rows, args.output)
    total_cases = sum(r.param_count for r in rows)
    print(f"Exported {len(rows)} test functions ({total_cases} pytest cases) -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
