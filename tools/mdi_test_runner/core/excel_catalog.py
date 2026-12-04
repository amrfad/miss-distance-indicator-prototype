"""
Excel Catalog Loader & Writer for udara_hw_sw_integration_test_cases.xlsx.

Menjadikan file .xlsx sebagai Source of Truth:
- Membaca seluruh baris test case secara dinamis (aman bila baris ditambah/diedit/dihapus).
- Menulis balik kolom Actual Result, Status, dan Catatan / Tgl Uji tanpa merusak
  rumus =COUNTA / =COUNTIF maupun formatting yang sudah ada.
"""

from __future__ import annotations

import os
import shutil
from datetime import datetime
from typing import Optional

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from .models import TestCaseSpec, VALID_STATUSES


STATUS_STYLES: dict[str, tuple[str, str]] = {
    "PASS": ("DCFCE7", "166534"),
    "FAIL": ("FEE2E2", "991B1B"),
    "BLOCKED": ("FEF3C7", "92400E"),
    "SKIPPED": ("E2E8F0", "334155"),
    "NOT RUN": ("F8FAFC", "64748B"),
}


def _find_header_row(ws) -> tuple[int, dict[str, int]]:
    """Cari baris header tabel berdasarkan kolom 'ID' dan petakan nama kolom -> indeks 1-based."""
    for r in range(1, min(ws.max_row + 1, 20)):
        row_vals = [str(ws.cell(r, c).value or "").strip() for c in range(1, ws.max_column + 1)]
        lowered = [v.lower() for v in row_vals]
        if "id" in lowered and ("kategori" in lowered or "status" in lowered):
            col_map: dict[str, int] = {}
            for idx, label in enumerate(lowered, start=1):
                if label == "id":
                    col_map["id"] = idx
                elif "kategori" in label:
                    col_map["category"] = idx
                elif "nama" in label:
                    col_map["name"] = idx
                elif "prioritas" in label:
                    col_map["priority"] = idx
                elif label == "tipe" or "tipe" in label:
                    col_map["type"] = idx
                elif "hw" in label:
                    col_map["min_hw"] = idx
                elif "precondition" in label:
                    col_map["preconditions"] = idx
                elif "step" in label:
                    col_map["steps"] = idx
                elif "expected" in label:
                    col_map["expected"] = idx
                elif "actual" in label:
                    col_map["actual"] = idx
                elif label == "status":
                    col_map["status"] = idx
                elif "catatan" in label or "tgl" in label:
                    col_map["notes"] = idx
            return r, col_map

    # Fallback default sesuai template udara_hw_sw_integration_test_cases.xlsx
    return 4, {
        "id": 1,
        "category": 2,
        "name": 3,
        "priority": 4,
        "type": 5,
        "min_hw": 6,
        "preconditions": 7,
        "steps": 8,
        "expected": 9,
        "actual": 10,
        "status": 11,
        "notes": 12,
    }


def load_test_cases(xlsx_path: str, sheet_name: Optional[str] = None) -> tuple[list[TestCaseSpec], str]:
    """
    Baca daftar TestCaseSpec dari file Excel.

    Returns:
        (list_of_specs, resolved_sheet_name)
    """
    if not os.path.exists(xlsx_path):
        raise FileNotFoundError(f"File Excel tidak ditemukan: {xlsx_path}")

    wb = openpyxl.load_workbook(xlsx_path, data_only=False)
    target_sheet = sheet_name if (sheet_name and sheet_name in wb.sheetnames) else wb.sheetnames[0]
    ws = wb[target_sheet]

    header_row, cols = _find_header_row(ws)
    specs: list[TestCaseSpec] = []

    def _cell_str(row_idx: int, key: str, default: str = "") -> str:
        c_idx = cols.get(key)
        if not c_idx:
            return default
        val = ws.cell(row_idx, c_idx).value
        return str(val).strip() if val is not None else default

    for r in range(header_row + 1, ws.max_row + 1):
        tc_id = _cell_str(r, "id")
        if not tc_id or tc_id.startswith("="):
            continue

        status_raw = _cell_str(r, "status", "NOT RUN").upper()
        if status_raw not in VALID_STATUSES:
            status_raw = "NOT RUN"

        specs.append(
            TestCaseSpec(
                tc_id=tc_id,
                category=_cell_str(r, "category", "General"),
                name=_cell_str(r, "name", tc_id),
                priority=_cell_str(r, "priority", "Medium"),
                excel_type=_cell_str(r, "type", "Manual"),
                min_hw=_cell_str(r, "min_hw", "H0"),
                preconditions=_cell_str(r, "preconditions"),
                steps=_cell_str(r, "steps"),
                expected=_cell_str(r, "expected"),
                actual=_cell_str(r, "actual"),
                status=status_raw,
                notes=_cell_str(r, "notes"),
                excel_row=r,
            )
        )

    wb.close()
    return specs, target_sheet


def _refresh_summary_formulas(ws, header_row: int, last_data_row: int, status_col_idx: int) -> None:
    """Update rentang baris rumus ringkasan di baris atas (mis. R3) jika jumlah TC berubah."""
    if last_data_row <= header_row:
        return
    start_r = header_row + 1
    status_col_letter = openpyxl.utils.get_column_letter(status_col_idx)

    for r in range(1, header_row):
        for c in range(1, ws.max_column + 1):
            val = ws.cell(r, c).value
            if not isinstance(val, str) or not val.startswith("="):
                continue
            upper = val.upper()
            if upper.startswith("=COUNTA("):
                ws.cell(r, c).value = f"=COUNTA(A{start_r}:A{last_data_row})"
            elif upper.startswith("=COUNTIF("):
                for st in VALID_STATUSES:
                    if f'"{st}"' in upper:
                        ws.cell(r, c).value = (
                            f'=COUNTIF({status_col_letter}{start_r}:{status_col_letter}{last_data_row},"{st}")'
                        )
                        break


def save_results_to_excel(
    source_xlsx: str,
    target_xlsx: str,
    specs: list[TestCaseSpec],
    sheet_name: Optional[str] = None,
) -> str:
    """
    Tulis hasil pengujian (Actual Result, Status, Catatan / Tgl Uji) ke file Excel.
    Jika target_xlsx berbeda dari source_xlsx, file disalin terlebih dahulu agar style utuh.
    """
    src_abs = os.path.abspath(source_xlsx)
    dst_abs = os.path.abspath(target_xlsx)

    os.makedirs(os.path.dirname(dst_abs) or ".", exist_ok=True)
    if src_abs != dst_abs:
        shutil.copyfile(src_abs, dst_abs)

    wb = openpyxl.load_workbook(dst_abs, data_only=False)
    target_sheet = sheet_name if (sheet_name and sheet_name in wb.sheetnames) else wb.sheetnames[0]
    ws = wb[target_sheet]

    header_row, cols = _find_header_row(ws)
    id_col = cols.get("id", 1)
    actual_col = cols.get("actual", 10)
    status_col = cols.get("status", 11)
    notes_col = cols.get("notes", 12)

    # Petakan tc_id di sheet -> nomor baris aktual
    row_by_id: dict[str, int] = {}
    last_tc_row = header_row
    for r in range(header_row + 1, ws.max_row + 1):
        cell_id = ws.cell(r, id_col).value
        if cell_id is not None and str(cell_id).strip():
            row_by_id[str(cell_id).strip()] = r
            last_tc_row = max(last_tc_row, r)

    now_tag = datetime.now().strftime("%Y-%m-%d %H:%M")

    for spec in specs:
        row_idx = row_by_id.get(spec.tc_id, spec.excel_row)
        if not row_idx or row_idx <= header_row:
            continue

        last_tc_row = max(last_tc_row, row_idx)
        st = spec.status.upper() if spec.status.upper() in VALID_STATUSES else "NOT RUN"

        # Actual Result
        c_actual = ws.cell(row_idx, actual_col)
        c_actual.value = spec.actual
        c_actual.alignment = Alignment(vertical="top", wrap_text=True)

        # Status + badge warna
        c_status = ws.cell(row_idx, status_col)
        c_status.value = st
        bg_hex, fg_hex = STATUS_STYLES.get(st, STATUS_STYLES["NOT RUN"])
        c_status.fill = PatternFill(start_color=bg_hex, end_color=bg_hex, fill_type="solid")
        c_status.font = Font(name="Calibri", size=10, bold=True, color=fg_hex)
        c_status.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        # Catatan / Tgl Uji (tambahkan timestamp jika sudah dijalankan tapi belum ada tanggal)
        notes_text = spec.notes.strip()
        if st != "NOT RUN" and now_tag[:10] not in notes_text:
            notes_text = f"[{now_tag}] {notes_text}".strip() if notes_text else f"[{now_tag}]"
        c_notes = ws.cell(row_idx, notes_col)
        c_notes.value = notes_text
        c_notes.alignment = Alignment(vertical="top", wrap_text=True)

    _refresh_summary_formulas(ws, header_row, last_tc_row, status_col)
    wb.save(dst_abs)
    wb.close()
    return dst_abs
