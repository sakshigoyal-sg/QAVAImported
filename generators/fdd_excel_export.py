"""
FDD Excel Export — builds a test-cases Excel workbook from FDD data.
Follows the same openpyxl pattern as core/output_builder.py.

All cell text comes from a language model or a customer document, so the data is shape-
normalised first (generators.fdd_normalize), control characters are removed, long text is
given enough row height to be readable, and ``harden_workbook`` neutralises any value that
Excel would run as a formula.
"""
import logging
from datetime import datetime
from pathlib import Path

from core.excel_safety import harden_workbook
from core.export_helpers import (
    apply_print_setup, as_lines, as_text, clean_cell, dict_items, est_row_height,
)
from generators.fdd_normalize import normalize_fdd_data

logger = logging.getLogger(__name__)


def build_fdd_excel(fdd_data: dict, output_dir: str, job_id: str) -> str:
    """Build test cases Excel from FDD data. Returns file path."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

    fdd_data = normalize_fdd_data(fdd_data)

    HDR_FILL  = PatternFill("solid", fgColor="2E75B6")
    ALT_FILL  = PatternFill("solid", fgColor="EBF3FB")
    WHITE     = PatternFill("solid", fgColor="FFFFFF")
    GAP_FILL  = PatternFill("solid", fgColor="FDE2E2")
    NOTE_FILL = PatternFill("solid", fgColor="FEF3C7")
    HDR_FONT  = Font(name="Calibri", bold=True, color="FFFFFF", size=11)
    BODY_FONT = Font(name="Calibri", size=10)
    GAP_FONT  = Font(name="Calibri", size=10, bold=True, color="B91C1C")
    WRAP      = Alignment(wrap_text=True, vertical="top")
    CENTER    = Alignment(horizontal="center", vertical="center")
    THIN      = Border(
        left=Side(style="thin", color="CCCCCC"),
        right=Side(style="thin", color="CCCCCC"),
        top=Side(style="thin", color="CCCCCC"),
        bottom=Side(style="thin", color="CCCCCC"),
    )

    wb = Workbook()
    test_cases = fdd_data.get("test_cases", [])
    synthesis  = fdd_data.get("synthesis", {})

    def write_sheet(ws, headers, widths, rows, empty_message, highlight_gaps=False):
        """Header row + body rows; one place for the formatting every sheet shares."""
        for c_idx, (h, w) in enumerate(zip(headers, widths), 1):
            cell = ws.cell(row=1, column=c_idx, value=h)
            cell.font, cell.fill, cell.border, cell.alignment = HDR_FONT, HDR_FILL, THIN, CENTER
            ws.column_dimensions[cell.column_letter].width = w
        ws.row_dimensions[1].height = 20
        if not rows:
            cell = ws.cell(row=2, column=1, value=empty_message)
            cell.font = Font(name="Calibri", size=10, italic=True, color="6B7280")
            return
        for r_idx, values in enumerate(rows, 2):
            fill = ALT_FILL if r_idx % 2 == 0 else WHITE
            for c_idx, val in enumerate(values, 1):
                cell = ws.cell(row=r_idx, column=c_idx, value=clean_cell(val))
                cell.font, cell.fill, cell.border, cell.alignment = BODY_FONT, fill, THIN, WRAP
                if highlight_gaps and val in ("GAP", "NOT COVERED"):
                    cell.fill, cell.font = GAP_FILL, GAP_FONT
            ws.row_dimensions[r_idx].height = est_row_height(values, widths, font_pt=10, min_height=30)
        ws.freeze_panes = "A2"
        apply_print_setup(ws, header_rows=1)

    # ── Sheet 1: Test Cases ───────────────────────────────────────────────────
    ws = wb.active
    ws.title = "Test Cases"
    rows = []
    for tc in test_cases:
        steps_text = "\n".join(
            f"{s.get('step_no') or i}) {s.get('action', '')}  → {s.get('expected_result', '')}"
            for i, s in enumerate(dict_items(tc.get("steps")), 1)
        )
        rows.append([
            tc.get("tc_id", ""), tc.get("title", ""), tc.get("related_fr_id", ""), tc.get("process_area", ""),
            tc.get("test_type", ""), as_lines(tc.get("preconditions")), steps_text,
            tc.get("expected_result", ""), tc.get("pass_criteria", ""),
        ])
    write_sheet(
        ws,
        ["TC ID", "Title", "Related FR", "Process Area", "Test Type", "Preconditions", "Test Steps",
         "Expected Result", "Pass Criteria"],
        [15, 35, 12, 25, 12, 40, 60, 40, 35],
        rows,
        "No test cases were generated. See the Notes sheet for why.",
    )

    # ── Sheet 2: Functional Requirements ──────────────────────────────────────
    write_sheet(
        wb.create_sheet("Functional Requirements"),
        ["FR ID", "Title", "Description", "Business Rule", "Acceptance Criteria", "Dependencies", "Priority",
         "Source File"],
        [10, 30, 60, 40, 50, 25, 10, 25],
        [[r.get("id", ""), r.get("title", ""), r.get("description", ""), r.get("business_rule", ""),
          as_lines(r.get("acceptance_criteria")), as_lines(r.get("dependencies")), r.get("priority", ""),
          r.get("source_file", "")] for r in synthesis.get("functional_requirements", [])],
        "No functional requirements were found in the source material.",
    )

    # ── Sheet 3: Business Processes ───────────────────────────────────────────
    write_sheet(
        wb.create_sheet("Business Processes"),
        ["BP ID", "Name", "Description", "Roles", "Trigger", "Steps", "Expected Outcome", "Exceptions",
         "Source File"],
        [10, 30, 50, 30, 30, 60, 40, 35, 25],
        [[bp.get("id", ""), bp.get("name", ""), bp.get("description", ""), ", ".join(bp.get("actors_roles") or []),
          bp.get("trigger", ""), as_lines(bp.get("steps"), numbered=True), bp.get("expected_outcome", ""),
          as_lines(bp.get("exceptions")), bp.get("source_file", "")]
         for bp in synthesis.get("business_processes", [])],
        "No business processes were found in the source material.",
    )

    # ── Sheet 4: Requirements Traceability Matrix ─────────────────────────────
    rtm = fdd_data.get("rtm", {})
    if rtm:
        ws_rtm = wb.create_sheet("Traceability Matrix")
        ws_rtm.cell(row=1, column=1, value=f"FR Coverage: {rtm.get('fr_coverage_pct', 0)}%   |   "
                                            f"BP Coverage: {rtm.get('bp_coverage_pct', 0)}%").font = Font(bold=True, size=11)
        row_cursor = 3
        for section_title, rtm_rows in [("Functional Requirements", rtm.get("fr_rows") or []),
                                         ("Business Processes", rtm.get("bp_rows") or [])]:
            ws_rtm.cell(row=row_cursor, column=1, value=section_title).font = Font(bold=True, size=12)
            row_cursor += 1
            if rtm_rows:
                hdrs = list(rtm_rows[0].keys())
                for c_idx, h in enumerate(hdrs, 1):
                    cell = ws_rtm.cell(row=row_cursor, column=c_idx, value=clean_cell(h))
                    cell.font, cell.fill, cell.border, cell.alignment = HDR_FONT, HDR_FILL, THIN, CENTER
                    ws_rtm.column_dimensions[cell.column_letter].width = 30
                row_cursor += 1
                for r in rtm_rows:
                    fill = ALT_FILL if row_cursor % 2 == 0 else WHITE
                    for c_idx, h in enumerate(hdrs, 1):
                        val = r.get(h, "")
                        cell = ws_rtm.cell(row=row_cursor, column=c_idx, value=clean_cell(val))
                        cell.font, cell.fill, cell.border, cell.alignment = BODY_FONT, fill, THIN, WRAP
                        if val in ("GAP", "NOT COVERED"):
                            cell.fill, cell.font = GAP_FILL, GAP_FONT
                    ws_rtm.row_dimensions[row_cursor].height = est_row_height(
                        [r.get(h, "") for h in hdrs], [30] * len(hdrs), font_pt=10, min_height=18)
                    row_cursor += 1
            else:
                ws_rtm.cell(row=row_cursor, column=1, value="Nothing to trace.").font = Font(italic=True, color="6B7280")
                row_cursor += 1
            row_cursor += 2
        apply_print_setup(ws_rtm, header_rows=None)

    # ── Sheet 5: Source Files Summary ─────────────────────────────────────────
    write_sheet(
        wb.create_sheet("Source Files"),
        ["Filename", "Type", "Extraction Method", "Characters", "Status", "Note"],
        [40, 10, 30, 15, 12, 60],
        [[sf.get("filename", ""), sf.get("file_type", ""), sf.get("extraction_method", ""),
          sf.get("char_count", 0), sf.get("status", ""), sf.get("error", "")]
         for sf in fdd_data.get("source_files", [])],
        "No source files.",
    )

    # ── Sheet 6: Generation notes (only when there is something the author must know) ─────
    warnings = fdd_data.get("warnings") or []
    if warnings:
        ws_n = wb.create_sheet("Notes")
        ws_n.column_dimensions["A"].width = 6
        ws_n.column_dimensions["B"].width = 120
        for c_idx, h in enumerate(("#", "Generation note — check before using this document"), 1):
            cell = ws_n.cell(row=1, column=c_idx, value=h)
            cell.font, cell.fill, cell.border, cell.alignment = HDR_FONT, HDR_FILL, THIN, CENTER
        for i, w in enumerate(warnings, 2):
            ws_n.cell(row=i, column=1, value=i - 1).border = THIN
            cell = ws_n.cell(row=i, column=2, value=clean_cell(w))
            cell.alignment, cell.fill, cell.border, cell.font = WRAP, NOTE_FILL, THIN, BODY_FONT
            ws_n.row_dimensions[i].height = est_row_height([w], [120], font_pt=10, min_height=18)
        ws_n.freeze_panes = "A2"

    # Save
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    out_path = Path(output_dir) / f"FDD_TestCases_{job_id[:8]}_{ts}.xlsx"
    harden_workbook(wb)
    wb.save(str(out_path))
    logger.info(f"FDD Excel saved: {out_path}")
    return str(out_path)
