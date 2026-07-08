"""
FDD Excel Export — builds a test-cases Excel workbook from FDD data.
Follows the same openpyxl pattern as core/output_builder.py.
"""
import logging
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)


def build_fdd_excel(fdd_data: dict, output_dir: str, job_id: str) -> str:
    """Build test cases Excel from FDD data. Returns file path."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side, numbers

    HDR_FILL  = PatternFill("solid", fgColor="2E75B6")
    ALT_FILL  = PatternFill("solid", fgColor="EBF3FB")
    HDR_FONT  = Font(name="Calibri", bold=True, color="FFFFFF", size=11)
    BODY_FONT = Font(name="Calibri", size=10)
    WRAP      = Alignment(wrap_text=True, vertical="top")
    CENTER    = Alignment(horizontal="center", vertical="center")
    THIN      = Border(
        left=Side(style="thin", color="CCCCCC"),
        right=Side(style="thin", color="CCCCCC"),
        top=Side(style="thin", color="CCCCCC"),
        bottom=Side(style="thin", color="CCCCCC"),
    )

    wb = Workbook()
    project_name = fdd_data.get("project_name", "Oracle Fusion Cloud Implementation")
    today = fdd_data.get("generated_date", datetime.now().strftime("%d %B %Y"))
    test_cases = fdd_data.get("test_cases", [])
    synthesis  = fdd_data.get("synthesis", {})

    # ── Sheet 1: Test Cases ───────────────────────────────────────────────────
    ws = wb.active
    ws.title = "Test Cases"

    headers = [
        "TC ID", "Title", "Related FR", "Process Area",
        "Test Type", "Preconditions", "Test Steps", "Expected Result", "Pass Criteria",
    ]
    col_widths = [15, 35, 12, 25, 12, 40, 60, 40, 35]

    for c_idx, (h, w) in enumerate(zip(headers, col_widths), 1):
        cell = ws.cell(row=1, column=c_idx, value=h)
        cell.font    = HDR_FONT
        cell.fill    = HDR_FILL
        cell.border  = THIN
        cell.alignment = CENTER
        ws.column_dimensions[cell.column_letter].width = w

    ws.row_dimensions[1].height = 20

    for r_idx, tc in enumerate(test_cases, 2):
        steps = tc.get("steps", [])
        steps_text = "\n".join(
            f"{s.get('step_no', i)}) {s.get('action', '')}  → {s.get('expected_result', '')}"
            for i, s in enumerate(steps, 1)
        )
        precond = "\n".join(tc.get("preconditions", []))
        row_data = [
            tc.get("tc_id", ""),
            tc.get("title", ""),
            tc.get("related_fr_id", ""),
            tc.get("process_area", ""),
            tc.get("test_type", ""),
            precond,
            steps_text,
            tc.get("expected_result", ""),
            tc.get("pass_criteria", ""),
        ]
        fill = ALT_FILL if r_idx % 2 == 0 else PatternFill("solid", fgColor="FFFFFF")
        for c_idx, val in enumerate(row_data, 1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.font = BODY_FONT
            cell.fill = fill
            cell.border = THIN
            cell.alignment = WRAP
        ws.row_dimensions[r_idx].height = max(30, 15 * max(1, len(steps)))

    ws.freeze_panes = "A2"

    # ── Sheet 2: Functional Requirements ──────────────────────────────────────
    ws2 = wb.create_sheet("Functional Requirements")
    fr_headers = ["FR ID", "Title", "Description", "Business Rule", "Acceptance Criteria",
                  "Dependencies", "Priority", "Source File"]
    fr_widths   = [10, 30, 60, 40, 50, 25, 10, 25]

    for c_idx, (h, w) in enumerate(zip(fr_headers, fr_widths), 1):
        cell = ws2.cell(row=1, column=c_idx, value=h)
        cell.font = HDR_FONT; cell.fill = HDR_FILL
        cell.border = THIN; cell.alignment = CENTER
        ws2.column_dimensions[cell.column_letter].width = w
    ws2.row_dimensions[1].height = 20

    for r_idx, req in enumerate(synthesis.get("functional_requirements", []), 2):
        row = [
            req.get("id", ""),
            req.get("title", ""),
            req.get("description", ""),
            req.get("business_rule", ""),
            "\n".join(req.get("acceptance_criteria", [])),
            "\n".join(req.get("dependencies", [])),
            req.get("priority", ""),
            req.get("source_file", ""),
        ]
        fill = ALT_FILL if r_idx % 2 == 0 else PatternFill("solid", fgColor="FFFFFF")
        for c_idx, val in enumerate(row, 1):
            cell = ws2.cell(row=r_idx, column=c_idx, value=val)
            cell.font = BODY_FONT; cell.fill = fill
            cell.border = THIN; cell.alignment = WRAP
        ws2.row_dimensions[r_idx].height = 30

    ws2.freeze_panes = "A2"

    # ── Sheet 3: Business Processes ───────────────────────────────────────────
    ws3 = wb.create_sheet("Business Processes")
    bp_headers = ["BP ID", "Name", "Description", "Roles", "Trigger",
                  "Steps", "Expected Outcome", "Exceptions", "Source File"]
    bp_widths   = [10, 30, 50, 30, 30, 60, 40, 35, 25]

    for c_idx, (h, w) in enumerate(zip(bp_headers, bp_widths), 1):
        cell = ws3.cell(row=1, column=c_idx, value=h)
        cell.font = HDR_FONT; cell.fill = HDR_FILL
        cell.border = THIN; cell.alignment = CENTER
        ws3.column_dimensions[cell.column_letter].width = w
    ws3.row_dimensions[1].height = 20

    for r_idx, bp in enumerate(synthesis.get("business_processes", []), 2):
        row = [
            bp.get("id", ""),
            bp.get("name", ""),
            bp.get("description", ""),
            ", ".join(bp.get("actors_roles", [])),
            bp.get("trigger", ""),
            "\n".join(f"{i+1}. {s}" for i, s in enumerate(bp.get("steps", []))),
            bp.get("expected_outcome", ""),
            "\n".join(bp.get("exceptions", [])),
            bp.get("source_file", ""),
        ]
        fill = ALT_FILL if r_idx % 2 == 0 else PatternFill("solid", fgColor="FFFFFF")
        for c_idx, val in enumerate(row, 1):
            cell = ws3.cell(row=r_idx, column=c_idx, value=val)
            cell.font = BODY_FONT; cell.fill = fill
            cell.border = THIN; cell.alignment = WRAP
        ws3.row_dimensions[r_idx].height = 35

    ws3.freeze_panes = "A2"

    # ── Sheet 4: Requirements Traceability Matrix ─────────────────────────────
    rtm = fdd_data.get("rtm", {})
    if rtm:
        ws_rtm = wb.create_sheet("Traceability Matrix")
        ws_rtm.cell(row=1, column=1, value=f"FR Coverage: {rtm.get('fr_coverage_pct', 0)}%   |   "
                                            f"BP Coverage: {rtm.get('bp_coverage_pct', 0)}%").font = Font(bold=True, size=11)
        row_cursor = 3
        for section_title, rows in [("Functional Requirements", rtm.get("fr_rows") or []),
                                     ("Business Processes", rtm.get("bp_rows") or [])]:
            ws_rtm.cell(row=row_cursor, column=1, value=section_title).font = Font(bold=True, size=12)
            row_cursor += 1
            if rows:
                hdrs = list(rows[0].keys())
                for c_idx, h in enumerate(hdrs, 1):
                    cell = ws_rtm.cell(row=row_cursor, column=c_idx, value=h)
                    cell.font = HDR_FONT; cell.fill = HDR_FILL
                    cell.border = THIN; cell.alignment = CENTER
                    ws_rtm.column_dimensions[cell.column_letter].width = 30
                row_cursor += 1
                for r in rows:
                    fill = ALT_FILL if row_cursor % 2 == 0 else PatternFill("solid", fgColor="FFFFFF")
                    for c_idx, h in enumerate(hdrs, 1):
                        cell = ws_rtm.cell(row=row_cursor, column=c_idx, value=r.get(h, ""))
                        cell.font = BODY_FONT; cell.fill = fill
                        cell.border = THIN; cell.alignment = WRAP
                    row_cursor += 1
            row_cursor += 2

    # ── Sheet 5: Source Files Summary ─────────────────────────────────────────
    ws4 = wb.create_sheet("Source Files")
    sf_headers = ["Filename", "Type", "Extraction Method", "Characters", "Status", "Error"]
    sf_widths   = [40, 10, 30, 15, 12, 50]

    for c_idx, (h, w) in enumerate(zip(sf_headers, sf_widths), 1):
        cell = ws4.cell(row=1, column=c_idx, value=h)
        cell.font = HDR_FONT; cell.fill = HDR_FILL
        cell.border = THIN; cell.alignment = CENTER
        ws4.column_dimensions[cell.column_letter].width = w

    for r_idx, sf in enumerate(fdd_data.get("source_files", []), 2):
        row = [
            sf.get("filename", ""),
            sf.get("file_type", ""),
            sf.get("extraction_method", ""),
            sf.get("char_count", 0),
            sf.get("status", ""),
            sf.get("error", "") or "",
        ]
        fill = ALT_FILL if r_idx % 2 == 0 else PatternFill("solid", fgColor="FFFFFF")
        for c_idx, val in enumerate(row, 1):
            cell = ws4.cell(row=r_idx, column=c_idx, value=val)
            cell.font = BODY_FONT; cell.fill = fill
            cell.border = THIN; cell.alignment = WRAP

    ws4.freeze_panes = "A2"

    # Save
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = Path(output_dir) / f"FDD_TestCases_{job_id[:8]}_{ts}.xlsx"
    wb.save(str(out_path))
    logger.info(f"FDD Excel saved: {out_path}")
    return str(out_path)
