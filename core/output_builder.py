"""
Output Builder — Generates Excel workbook and JSON export from test case data.
Oracle branding: Red #C50034, Blue #1E3C78
"""

import json
import os
from datetime import datetime
from pathlib import Path

# ─── Constants ────────────────────────────────────────────────────────────────

ORACLE_RED = "C50034"
ORACLE_BLUE = "1E3C78"
ORACLE_ORANGE = "E8520A"
ORACLE_LIGHT_GRAY = "F5F5F5"
ORACLE_PINK_ALT = "FFE8EE"
ORACLE_BLUE_ALT = "E8F0FF"
INFOBEANS = "InfoBeans Technologies"


def _today_str() -> str:
    return datetime.now().strftime("%d-%b-%Y")


def _now_iso() -> str:
    return datetime.now().isoformat()


def _safe(value, default="") -> str:
    if value is None or str(value).lower() in ("null", "none", ""):
        return default
    return str(value)


# ─── Excel Builder ────────────────────────────────────────────────────────────

def build_excel(requirements: dict, test_data: dict, params: dict, job_id: str, output_dir: str) -> str:
    """Build a professional 5-sheet Excel workbook. Returns file path."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()

    # Style helpers
    red_fill = PatternFill("solid", fgColor=ORACLE_RED)
    blue_fill = PatternFill("solid", fgColor=ORACLE_BLUE)
    orange_fill = PatternFill("solid", fgColor=ORACLE_ORANGE)
    gray_fill = PatternFill("solid", fgColor=ORACLE_LIGHT_GRAY)
    pink_fill = PatternFill("solid", fgColor=ORACLE_PINK_ALT)
    blue_alt_fill = PatternFill("solid", fgColor=ORACLE_BLUE_ALT)
    white_fill = PatternFill("solid", fgColor="FFFFFF")
    green_fill = PatternFill("solid", fgColor="1A7A3C")
    dark_red_fill = PatternFill("solid", fgColor="8B1A1A")
    dark_gold_fill = PatternFill("solid", fgColor="7A5C1A")
    peach_fill = PatternFill("solid", fgColor="FFF3E8")

    thin = Border(
        left=Side(style="thin", color="CCCCCC"),
        right=Side(style="thin", color="CCCCCC"),
        top=Side(style="thin", color="CCCCCC"),
        bottom=Side(style="thin", color="CCCCCC"),
    )

    def hdr(cell, fill=None, size=9, bold=True):
        cell.fill = fill or red_fill
        cell.font = Font(bold=bold, size=size, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin

    def dat(cell, fill=None, size=9, bold=False, align="left"):
        if fill:
            cell.fill = fill
        cell.font = Font(size=size, bold=bold)
        cell.alignment = Alignment(horizontal=align, vertical="top", wrap_text=True)
        cell.border = thin

    def set_col_widths(ws, widths: dict):
        for col, width in widths.items():
            ws.column_dimensions[get_column_letter(col)].width = width

    stats = test_data.get("generation_stats", {})
    test_cases = test_data.get("test_cases", [])
    scenarios = test_data.get("test_scenarios", [])
    module = params.get("module", "Oracle")
    release = params.get("oracle_release", "26A")
    doc_type = params.get("doc_type", "FDD")
    source_file = params.get("filename", "")
    process_name = requirements.get("process_name", module + " Process")

    # ─────────────────────────────────────────────────────────────────────────
    # SHEET 1: Summary Dashboard
    # ─────────────────────────────────────────────────────────────────────────
    ws1 = wb.active
    ws1.title = "Summary"

    ws1.merge_cells("A1:F1")
    c = ws1["A1"]
    c.value = "ORACLE FUSION CLOUD — TEST CASE GENERATION REPORT"
    c.fill = red_fill
    c.font = Font(bold=True, size=14, color="FFFFFF")
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws1.row_dimensions[1].height = 32

    ws1.merge_cells("A2:F2")
    c = ws1["A2"]
    c.value = process_name
    c.font = Font(bold=True, size=11, color=ORACLE_BLUE)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws1.row_dimensions[2].height = 22

    # Stats cards row
    stat_labels = ["Total Scenarios", "Total Test Cases", "Positive", "Negative", "Boundary", "Req. Covered"]
    stat_values = [
        stats.get("scenarios_count", len(scenarios)),
        stats.get("test_cases_count", len(test_cases)),
        stats.get("positive_count", 0),
        stats.get("negative_count", 0),
        stats.get("boundary_count", 0),
        stats.get("requirements_covered", 0),
    ]
    fills = [red_fill, blue_fill, green_fill, dark_red_fill, dark_gold_fill, blue_fill]

    ws1.row_dimensions[4].height = 20
    ws1.row_dimensions[5].height = 35
    for col_idx, (label, value, fill) in enumerate(zip(stat_labels, stat_values, fills), 1):
        lc = ws1.cell(row=4, column=col_idx, value=label)
        lc.fill = fill
        lc.font = Font(bold=True, size=9, color="FFFFFF")
        lc.alignment = Alignment(horizontal="center", vertical="center")
        lc.border = thin

        vc = ws1.cell(row=5, column=col_idx, value=value)
        vc.fill = fill
        vc.font = Font(bold=True, size=20, color="FFFFFF")
        vc.alignment = Alignment(horizontal="center", vertical="center")
        vc.border = thin

    # Details table
    details = [
        ("Project", process_name),
        ("Module", module),
        ("Oracle Release", release),
        ("Document Type", doc_type),
        ("Source Document", source_file),
        ("Generated Date", _today_str()),
        ("Generated By", f"{INFOBEANS} — Oracle Fusion Test Case Framework"),
        ("Total Test Steps", str(sum(len(tc.get("steps", [])) for tc in test_cases))),
        ("Automation Ready", str(sum(1 for tc in test_cases if tc.get("automation_feasibility") == "High"))),
        ("Summary", requirements.get("summary", "")[:300]),
    ]

    for row_num, (label, value) in enumerate(details, start=7):
        lc = ws1.cell(row=row_num, column=1, value=label)
        lc.fill = gray_fill
        lc.font = Font(bold=True, size=9)
        lc.border = thin
        lc.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)

        ws1.merge_cells(f"B{row_num}:F{row_num}")
        vc = ws1.cell(row=row_num, column=2, value=value)
        vc.font = Font(size=9)
        vc.border = thin
        vc.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        ws1.row_dimensions[row_num].height = 18 if label != "Summary" else 40

    set_col_widths(ws1, {1: 25, 2: 40, 3: 15, 4: 15, 5: 15, 6: 15})

    # ─────────────────────────────────────────────────────────────────────────
    # SHEET 2: Test Scenarios
    # ─────────────────────────────────────────────────────────────────────────
    ws2 = wb.create_sheet("Test Scenarios")
    ws2.freeze_panes = "A2"

    s_headers = ["Scenario ID", "Scenario Name", "Process", "Test Type", "Priority",
                 "Description", "# Test Cases", "Est. Duration (mins)", "Status"]
    s_widths = {1: 14, 2: 35, 3: 25, 4: 16, 5: 10, 6: 55, 7: 12, 8: 18, 9: 16}

    for col_idx, header in enumerate(s_headers, 1):
        hdr(ws2.cell(row=1, column=col_idx, value=header))
    ws2.row_dimensions[1].height = 28
    set_col_widths(ws2, s_widths)

    # Build scenario → test case count map
    sc_tc_count = {}
    for tc in test_cases:
        sid = tc.get("scenario_id", "")
        sc_tc_count[sid] = sc_tc_count.get(sid, 0) + 1

    for row_idx, sc in enumerate(scenarios, 2):
        fill = white_fill if row_idx % 2 == 0 else blue_alt_fill
        row_data = [
            sc.get("scenario_id", ""),
            sc.get("scenario_name", ""),
            sc.get("process_id", ""),
            sc.get("test_type", ""),
            sc.get("priority", ""),
            sc.get("description", ""),
            sc_tc_count.get(sc.get("scenario_id", ""), 0),
            sc.get("estimated_duration_mins", 15),
            "Not Started",
        ]
        for col_idx, val in enumerate(row_data, 1):
            dat(ws2.cell(row=row_idx, column=col_idx, value=val), fill=fill)
        ws2.row_dimensions[row_idx].height = 35

    # ─────────────────────────────────────────────────────────────────────────
    # SHEET 3: Test Cases (Main Sheet)
    # ─────────────────────────────────────────────────────────────────────────
    ws3 = wb.create_sheet("Test Cases")
    ws3.freeze_panes = "A2"

    tc_headers = [
        "TC ID", "Scenario ID", "Req. ID", "Test Case Name", "Module",
        "Release", "Test Type", "Priority", "Preconditions",
        "Step No.", "Action", "Navigation Path", "UI Element",
        "Test Data", "Expected Result", "Actual Result",
        "Pass / Fail", "Executed By", "Execution Date", "Comments",
    ]
    tc_widths = {
        1: 14, 2: 13, 3: 12, 4: 35, 5: 16, 6: 9, 7: 13, 8: 10, 9: 35,
        10: 8, 11: 45, 12: 45, 13: 28, 14: 28, 15: 45,
        16: 25, 17: 12, 18: 18, 19: 16, 20: 25,
    }

    for col_idx, header in enumerate(tc_headers, 1):
        hdr(ws3.cell(row=1, column=col_idx, value=header))
    ws3.row_dimensions[1].height = 28
    set_col_widths(ws3, tc_widths)

    current_row = 2
    for tc_idx, tc in enumerate(test_cases):
        steps = tc.get("steps", [])
        if not steps:
            steps = [{"step_no": 1, "action": tc.get("tc_name", ""), "navigation_path": "",
                      "ui_element": "", "test_data": "", "expected_result": ""}]

        fill = white_fill if tc_idx % 2 == 0 else pink_fill
        preconditions = "; ".join(tc.get("preconditions", []))

        for step_idx, step in enumerate(steps):
            row_data = [
                tc.get("tc_id", "") if step_idx == 0 else "",
                tc.get("scenario_id", "") if step_idx == 0 else "",
                tc.get("requirement_id", "") if step_idx == 0 else "",
                tc.get("tc_name", "") if step_idx == 0 else "",
                module if step_idx == 0 else "",
                release if step_idx == 0 else "",
                tc.get("test_type", "") if step_idx == 0 else "",
                tc.get("priority", "") if step_idx == 0 else "",
                preconditions if step_idx == 0 else "",
                step.get("step_no", step_idx + 1),
                _safe(step.get("action")),
                _safe(step.get("navigation_path")),
                _safe(step.get("ui_element")),
                _safe(step.get("test_data")),
                _safe(step.get("expected_result")),
                "", "", "", "", "",  # blank execution columns
            ]
            for col_idx, val in enumerate(row_data, 1):
                dat(ws3.cell(row=current_row, column=col_idx, value=val), fill=fill)
            ws3.row_dimensions[current_row].height = 40
            current_row += 1

    # ─────────────────────────────────────────────────────────────────────────
    # SHEET 4: Traceability Matrix
    # ─────────────────────────────────────────────────────────────────────────
    ws4 = wb.create_sheet("Traceability Matrix")
    ws4.freeze_panes = "A2"

    tm_headers = ["Req. ID", "Requirement Description", "Process", "Acceptance Criteria",
                  "Scenario ID", "TC ID", "TC Name", "Test Type", "Priority", "Coverage"]
    tm_widths = {1: 12, 2: 45, 3: 22, 4: 45, 5: 13, 6: 13, 7: 35, 8: 13, 9: 10, 10: 16}

    for col_idx, header in enumerate(tm_headers, 1):
        hdr(ws4.cell(row=1, column=col_idx, value=header), fill=blue_fill)
    ws4.row_dimensions[1].height = 28
    set_col_widths(ws4, tm_widths)

    reqs = requirements.get("functional_requirements", [])
    req_map = {r.get("id", ""): r for r in reqs}

    tm_row = 2
    for tc in test_cases:
        req_id = tc.get("requirement_id", "")
        req = req_map.get(req_id, {})
        fill = white_fill if tm_row % 2 == 0 else blue_alt_fill
        row_data = [
            req_id,
            req.get("description", ""),
            req.get("process_id", ""),
            req.get("acceptance_criteria", ""),
            tc.get("scenario_id", ""),
            tc.get("tc_id", ""),
            tc.get("tc_name", ""),
            tc.get("test_type", ""),
            tc.get("priority", ""),
            "Covered",
        ]
        for col_idx, val in enumerate(row_data, 1):
            dat(ws4.cell(row=tm_row, column=col_idx, value=val), fill=fill)
        ws4.row_dimensions[tm_row].height = 30
        tm_row += 1

    # ─────────────────────────────────────────────────────────────────────────
    # SHEET 5: Test Data Guide
    # ─────────────────────────────────────────────────────────────────────────
    ws5 = wb.create_sheet("Test Data Guide")
    ws5.freeze_panes = "A2"

    td_headers = ["TC ID", "Test Case Name", "Test Type", "Data Requirements",
                  "Valid Values / Examples", "Invalid Values (for Negative)", "Automation Notes"]
    td_widths = {1: 14, 2: 35, 3: 13, 4: 40, 5: 35, 6: 35, 7: 35}

    for col_idx, header in enumerate(td_headers, 1):
        hdr(ws5.cell(row=1, column=col_idx, value=header), fill=orange_fill)
    ws5.row_dimensions[1].height = 28
    set_col_widths(ws5, td_widths)

    for td_row, tc in enumerate(test_cases, 2):
        fill = white_fill if td_row % 2 == 0 else peach_fill
        test_type = tc.get("test_type", "")
        valid_examples = "; ".join(
            _safe(s.get("test_data")) for s in tc.get("steps", []) if s.get("test_data")
        )
        row_data = [
            tc.get("tc_id", ""),
            tc.get("tc_name", ""),
            test_type,
            _safe(tc.get("test_data_requirements")),
            valid_examples if test_type != "Negative" else "N/A (negative test)",
            valid_examples if test_type == "Negative" else "N/A (positive test)",
            _safe(tc.get("oracle_release_notes")),
        ]
        for col_idx, val in enumerate(row_data, 1):
            dat(ws5.cell(row=td_row, column=col_idx, value=val), fill=fill)
        ws5.row_dimensions[td_row].height = 35

    # Save
    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{module}_{release}_{doc_type}_{timestamp}_TestCases.xlsx"
    filepath = os.path.join(output_dir, filename)
    wb.save(filepath)
    return filepath


# ─── JSON Builder ─────────────────────────────────────────────────────────────

def build_json(requirements: dict, test_data: dict, params: dict, output_dir: str, elapsed_seconds: float = 0) -> str:
    """Build structured JSON export. Returns file path."""
    stats = test_data.get("generation_stats", {})
    stats["elapsed_seconds"] = round(elapsed_seconds, 2)

    output = {
        "meta": {
            "generated_by": "Oracle Fusion Test Case Framework",
            "generated_by_company": INFOBEANS,
            "generated_at": _now_iso(),
            "oracle_release": params.get("oracle_release", "26A"),
            "module": params.get("module", ""),
            "source_document": params.get("filename", ""),
            "doc_type": params.get("doc_type", "FDD"),
            "ai_provider": params.get("provider", "anthropic"),
            "ai_model": params.get("model", ""),
            "version": "1.0.0",
        },
        "analysis": requirements,
        "test_scenarios": test_data.get("test_scenarios", []),
        "test_cases": test_data.get("test_cases", []),
        "statistics": stats,
    }

    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    module = params.get("module", "Oracle")
    release = params.get("oracle_release", "26A")
    doc_type = params.get("doc_type", "FDD")
    filename = f"{module}_{release}_{doc_type}_{timestamp}_TestCases.json"
    filepath = os.path.join(output_dir, filename)

    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)

    return filepath
