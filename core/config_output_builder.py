"""
Config Output Builder — generates Excel workbook and Word report
from a Config Workbook Review result.
Oracle branding: Red #C50034, Blue #1E3C78
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from .output_builder import (
    ORACLE_RED, ORACLE_BLUE, ORACLE_ORANGE, ORACLE_LIGHT_GRAY,
    ORACLE_PINK_ALT, ORACLE_BLUE_ALT, INFOBEANS,
    _today_str, _safe,
)
from .excel_safety import harden_workbook
from .export_helpers import apply_print_setup, as_text, clean_tree, est_row_height

AMBER      = "B45309"
GREEN      = "15803D"
GREEN_SOFT = "DCFCE7"
RED_SOFT   = "FEE2E2"
AMBER_SOFT = "FEF3C7"
BLUE_SOFT  = "E0F2FE"


def _timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M")


# ─── Excel ────────────────────────────────────────────────────────────────────

def build_config_excel(
    workbook_data: dict,
    validation: dict,
    test_cases: list,
    impact: Optional[dict],
    output_dir: str,
    release_whats_new: Optional[dict] = None,
) -> str:
    """Build a 4-sheet Config Review Excel workbook. Returns file path."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    # Customer workbook cells and model-written test cases: strip control characters up front
    # (openpyxl raises on them) - the data is otherwise unchanged.
    workbook_data, validation, test_cases, impact, release_whats_new = (
        clean_tree(workbook_data), clean_tree(validation), clean_tree(test_cases), clean_tree(impact),
        clean_tree(release_whats_new))

    wb = Workbook()

    # ── Style helpers ──────────────────────────────────────────────────────────
    red_fill    = PatternFill("solid", fgColor=ORACLE_RED)
    blue_fill   = PatternFill("solid", fgColor=ORACLE_BLUE)
    gray_fill   = PatternFill("solid", fgColor=ORACLE_LIGHT_GRAY)
    green_fill  = PatternFill("solid", fgColor=GREEN)
    amber_fill  = PatternFill("solid", fgColor=AMBER)
    white_fill  = PatternFill("solid", fgColor="FFFFFF")
    red_soft    = PatternFill("solid", fgColor=RED_SOFT.replace("#",""))
    amber_soft  = PatternFill("solid", fgColor="FEF3C7")
    green_soft  = PatternFill("solid", fgColor="DCFCE7")
    blue_soft   = PatternFill("solid", fgColor="E0F2FE")
    orange_fill = PatternFill("solid", fgColor=ORACLE_ORANGE)

    thin = Border(
        left=Side(style="thin", color="CCCCCC"),
        right=Side(style="thin", color="CCCCCC"),
        top=Side(style="thin", color="CCCCCC"),
        bottom=Side(style="thin", color="CCCCCC"),
    )

    def hdr(cell, fill=None, size=9, bold=True, color="FFFFFF"):
        cell.fill = fill or red_fill
        cell.font = Font(bold=bold, size=size, color=color)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin

    def dat(cell, fill=None, size=9, bold=False, align="left", wrap=True):
        if fill:
            cell.fill = fill
        cell.font = Font(size=size, bold=bold)
        cell.alignment = Alignment(horizontal=align, vertical="top", wrap_text=wrap)
        cell.border = thin

    def set_col_widths(ws, widths: dict):
        for col, width in widths.items():
            ws.column_dimensions[get_column_letter(col)].width = width

    def title_row(ws, text, cols="A:F", height=32):
        ws.merge_cells(f"{cols}1")
        c = ws["A1"]
        c.value = text
        c.fill = red_fill
        c.font = Font(bold=True, size=13, color="FFFFFF")
        c.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = height

    module   = workbook_data.get("module_detected", "General")
    filename = workbook_data.get("filename", "Config Workbook")
    score    = validation.get("completeness_score", 0)
    status   = validation.get("status", "UNKNOWN")

    # ── Sheet 1: Summary Dashboard ─────────────────────────────────────────────
    ws1 = wb.active
    ws1.title = "Summary"
    ws1.merge_cells("A1:G1")
    c = ws1["A1"]
    c.value = "ORACLE FUSION — CONFIGURATION WORKBOOK REVIEW"
    c.fill = red_fill
    c.font = Font(bold=True, size=14, color="FFFFFF")
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws1.row_dimensions[1].height = 34

    ws1.merge_cells("A2:G2")
    c = ws1["A2"]
    c.value = f"{module} Module — {filename}"
    c.font = Font(bold=True, size=11, color=ORACLE_BLUE)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws1.row_dimensions[2].height = 22

    # Score + stat tiles row 4/5 — a workbook that's 100% complete but sits under a
    # HIGH-risk release is not "PASS" in any way a reader should trust at a glance;
    # leading with the completeness score there reads as "nothing to do" when the
    # opposite is true. When release impact data is present, the tile row leads
    # with release risk and action-item counts instead; completeness moves to a
    # secondary tile (it's still relevant — a genuinely incomplete workbook is a
    # different problem — just not the headline).
    areas = (impact or {}).get("impacted_areas", [])
    cfg_change_count = (impact or {}).get("config_change_count")
    if cfg_change_count is None:
        cfg_change_count = sum(1 for a in areas if str(a.get("test_focus", "")).upper().startswith("CONFIG CHANGE"))
    retest_count = (impact or {}).get("retest_count")
    if retest_count is None:
        retest_count = sum(1 for a in areas if str(a.get("test_focus", "")).upper().startswith("RETEST"))
    high_sev_count = sum(1 for a in areas if a.get("severity") == "HIGH")

    if impact and areas:
        risk_level = impact.get("overall_risk_level", "LOW")
        risk_fill = red_fill if risk_level == "HIGH" else amber_fill if risk_level == "MEDIUM" else green_fill
        stat_labels = ["Release Risk", "Areas Impacted", "Config Changes Req.", "Retest Required", "Critical (High-Sev)", "Workbook Complete"]
        stat_values = [
            risk_level,
            len(areas),
            cfg_change_count,
            retest_count,
            high_sev_count,
            f"{score}/100",
        ]
        fills_row = [risk_fill, orange_fill, red_fill, amber_fill, red_fill, blue_fill]
    else:
        score_fill = green_fill if score >= 80 else amber_fill if score >= 60 else red_fill
        stat_labels = ["Completeness", "Total Items", "Configured", "TBD / Pending", "High-Risk TBD", "Tests Generated"]
        stat_values = [
            f"{score}/100 {status}",
            validation.get("total_items", 0),
            validation.get("configured_items", 0),
            validation.get("tbd_count", 0),
            validation.get("high_risk_tbd_count", 0),
            len(test_cases),
        ]
        fills_row = [score_fill, blue_fill, green_fill, amber_fill, red_fill, blue_fill]

    ws1.row_dimensions[4].height = 18
    ws1.row_dimensions[5].height = 36
    for ci, (lbl, val, fl) in enumerate(zip(stat_labels, stat_values, fills_row), 1):
        lc = ws1.cell(row=4, column=ci, value=lbl)
        lc.fill = fl; lc.font = Font(bold=True, size=9, color="FFFFFF")
        lc.alignment = Alignment(horizontal="center", vertical="center"); lc.border = thin
        vc = ws1.cell(row=5, column=ci, value=val)
        vc.fill = fl; vc.font = Font(bold=True, size=16 if ci > 1 else 13, color="FFFFFF")
        vc.alignment = Alignment(horizontal="center", vertical="center"); vc.border = thin

    # Detail table
    details = [
        ("Source File",        filename),
        ("Module",             module),
        ("Review Date",        _today_str()),
        ("Workbook Completeness (data entry)", f"{score}/100 — {status} — not a readiness signal, see Release Risk below"),
        ("Missing Mandatory Fields", ", ".join(validation.get("missing_mandatory_fields", [])) or "None"),
        ("Sheets Reviewed",    ", ".join(workbook_data.get("sheet_names", [])[:8])),
        ("Generated By",       f"{INFOBEANS} — Oracle Config Review"),
    ]
    if impact and areas:
        details.insert(3, ("Release Risk Level", f"{impact.get('overall_risk_level', 'N/A')} — {len(areas)} areas require action before go-live"))
        details.insert(4, ("Action Breakdown", f"{cfg_change_count} require a configuration change; {retest_count} require regression retest; {high_sev_count} are critical (HIGH severity)"))

    for rn, (lbl, val) in enumerate(details, 7):
        lc = ws1.cell(row=rn, column=1, value=lbl)
        lc.fill = gray_fill; lc.font = Font(bold=True, size=9)
        lc.border = thin; lc.alignment = Alignment(horizontal="left", vertical="top")
        ws1.merge_cells(f"B{rn}:G{rn}")
        vc = ws1.cell(row=rn, column=2, value=str(val))
        vc.font = Font(size=9); vc.border = thin
        vc.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        ws1.row_dimensions[rn].height = est_row_height([lbl, str(val)], [26, 107], font_pt=9, min_height=18)

    # Issues
    issues = validation.get("issues", [])
    if issues:
        rn = len(details) + 8
        ws1.merge_cells(f"A{rn}:G{rn}")
        c = ws1.cell(row=rn, column=1, value="ISSUES IDENTIFIED")
        c.fill = amber_fill; c.font = Font(bold=True, size=10, color="FFFFFF")
        c.alignment = Alignment(horizontal="left", vertical="center"); c.border = thin
        ws1.row_dimensions[rn].height = 20
        for i, issue in enumerate(issues, rn+1):
            ws1.merge_cells(f"A{i}:G{i}")
            c = ws1.cell(row=i, column=1, value=f"• {issue}")
            c.fill = amber_soft; c.font = Font(size=9)
            c.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
            c.border = thin
            ws1.row_dimensions[i].height = est_row_height([f"• {issue}"], [151], font_pt=9, min_height=18)

    set_col_widths(ws1, {1:26, 2:35, 3:18, 4:18, 5:18, 6:18, 7:18})

    # ── Sheet 2: Config Items ──────────────────────────────────────────────────
    ws2 = wb.create_sheet("Config Items")
    ws2.freeze_panes = "A2"

    # "Compliance-Sensitive?" (not "High-Risk?") deliberately — this flags an
    # individual config item as needing extra scrutiny on its own merits (HIPAA,
    # CBA, statutory), independent of and not sized to match the release-impact
    # area count on the Release Impact tab. Reusing "High-Risk" here previously
    # produced two differently-scoped 24-item lists that looked like the same
    # number by coincidence and read as a data error.
    headers2 = ["Sheet / Area", "Parameter / Config Item", "Configured Value", "Status", "Notes", "TBD?", "Compliance-Sensitive?"]
    widths2   = {1:20, 2:40, 3:35, 4:14, 5:40, 6:10, 7:12}
    for ci, h in enumerate(headers2, 1):
        hdr(ws2.cell(row=1, column=ci, value=h))
    ws2.row_dimensions[1].height = 20
    set_col_widths(ws2, widths2)

    for ri, item in enumerate(workbook_data.get("config_items", []), 2):
        is_tbd = item.get("is_tbd", False)
        is_hr  = item.get("is_high_risk", False)
        row_fill = red_soft if (is_hr and is_tbd) else amber_soft if is_tbd else green_soft if not is_tbd else white_fill

        vals = [
            item.get("sheet", ""),
            item.get("parameter", ""),
            item.get("value", ""),
            item.get("status", ""),
            item.get("notes", ""),
            "TBD" if is_tbd else "✓",
            "SENSITIVE" if is_hr else "",
        ]
        for ci, v in enumerate(vals, 1):
            c = ws2.cell(row=ri, column=ci, value=v)
            dat(c, fill=row_fill)
            if ci == 6 and is_tbd:
                c.font = Font(size=9, bold=True, color=AMBER)
            if ci == 7 and is_hr:
                c.font = Font(size=9, bold=True, color=ORACLE_RED)
        ws2.row_dimensions[ri].height = est_row_height(vals, [widths2[i] for i in sorted(widths2)], font_pt=9, min_height=16)

    # ── Sheet 3: Test Cases ────────────────────────────────────────────────────
    ws3 = wb.create_sheet("Config Test Cases")
    ws3.freeze_panes = "A2"

    headers3 = ["TC ID", "Test Case Name", "Module", "Area / Sheet", "Test Type",
                "Priority", "Action Required", "Objective", "Pre-conditions", "Steps", "Expected Result", "Source"]
    widths3   = {1:10, 2:38, 3:12, 4:20, 5:12, 6:11, 7:20, 8:45, 9:40, 10:60, 11:45, 12:20}
    for ci, h in enumerate(headers3, 1):
        hdr(ws3.cell(row=1, column=ci, value=h))
    ws3.row_dimensions[1].height = 20
    set_col_widths(ws3, widths3)

    tc_fills = {"Positive": green_soft, "Negative": red_soft, "Boundary": amber_soft}
    tc_fill_default = PatternFill("solid", fgColor="FFFFFF")
    critical_fill = PatternFill("solid", fgColor="FFD6D6")
    for ri, tc in enumerate(test_cases, 2):
        priority = tc.get("priority", "")
        is_critical = priority == "Critical"
        # A Critical-priority test case is the thing a reader must not miss, so it
        # overrides the normal type-based row tint (Positive/Negative/Boundary) —
        # otherwise a Critical Positive case looks identical to a routine one.
        tf = critical_fill if is_critical else tc_fills.get(tc.get("test_type", ""), tc_fill_default)
        action = tc.get("action_required", "")
        if not action:
            source_upper = tc.get("source", "").upper()
            if "CONFIG CHANGE" in source_upper:
                action = "CONFIG CHANGE"
            elif "RETEST" in source_upper:
                action = "RETEST"
        steps = [st for st in (tc.get("steps") or []) if isinstance(st, dict)]
        steps_text = "\n".join(
            f"{st.get('step_no','?')}. {st.get('action','')}" for st in steps
        ) if steps else ""
        vals = [
            tc.get("tc_id", ""),
            tc.get("tc_name", ""),
            tc.get("module", ""),
            tc.get("sub_module", ""),
            tc.get("test_type", ""),
            priority,
            action,
            tc.get("objective", ""),
            as_text(tc.get("preconditions", "")),
            steps_text,
            tc.get("expected_result", ""),
            tc.get("source", ""),
        ]
        for ci, v in enumerate(vals, 1):
            c = ws3.cell(row=ri, column=ci, value=v)
            dat(c, fill=tf)
            if ci == 6 and is_critical:
                c.font = Font(size=9, bold=True, color=ORACLE_RED)
            if ci == 7 and action:
                c.font = Font(size=9, bold=True, color=ORACLE_RED if action == "CONFIG CHANGE" else AMBER)
        ws3.row_dimensions[ri].height = est_row_height(
            [as_text(v) for v in vals], [widths3[i] for i in sorted(widths3)], font_pt=9, min_height=16)

    # ── Sheet 4: High-Risk & TBD ───────────────────────────────────────────────
    ws4 = wb.create_sheet("High-Risk & TBD")
    ws4.freeze_panes = "A2"

    ws4.merge_cells("A1:F1")
    c = ws4["A1"]
    c.value = "COMPLIANCE-SENSITIVE AND TBD CONFIG ITEMS — VERIFY BEFORE UAT"
    c.fill = red_fill; c.font = Font(bold=True, size=12, color="FFFFFF")
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws4.row_dimensions[1].height = 28

    headers4 = ["Sheet / Area", "Parameter", "Current Value", "Flag", "Action Required", "Owner"]
    widths4   = {1:22, 2:40, 3:30, 4:16, 5:55, 6:20}
    for ci, h in enumerate(headers4, 1):
        hdr(ws4.cell(row=2, column=ci, value=h), fill=blue_fill)
    ws4.row_dimensions[2].height = 20
    set_col_widths(ws4, widths4)

    ri = 3
    high_risk_tbd = [i for i in workbook_data.get("config_items", [])
                     if i.get("is_high_risk") or i.get("is_tbd")]
    for item in high_risk_tbd:
        is_hr = item.get("is_high_risk", False)
        is_tbd = item.get("is_tbd", False)
        row_fill = PatternFill("solid", fgColor="FEE2E2") if is_hr else PatternFill("solid", fgColor="FEF3C7")
        action = (
            "CRITICAL: Finalise decision and update config before UAT" if is_hr and is_tbd else
            "COMPLIANCE-SENSITIVE: Verify setting is correct and add dedicated test case" if is_hr else
            "TBD: Obtain decision from client and configure"
        )
        vals = [
            item.get("sheet",""), item.get("parameter",""), item.get("value","") or "TBD",
            "SENSITIVE" if is_hr else "TBD", action, ""
        ]
        for ci, v in enumerate(vals, 1):
            c = ws4.cell(row=ri, column=ci, value=v)
            dat(c, fill=row_fill)
            if ci == 4:
                c.font = Font(size=9, bold=True, color=ORACLE_RED if is_hr else AMBER)
        ws4.row_dimensions[ri].height = est_row_height(vals, [widths4[i] for i in sorted(widths4)], font_pt=9, min_height=18)
        ri += 1

    # ── Sheet 5: Release Impact (always present now) ───────────────────────────
    if impact:
        ws5 = wb.create_sheet("Release Impact")
        ws5.freeze_panes = "A3"

        risk = impact.get("overall_risk_level", "LOW")
        risk_fill = red_fill if risk == "HIGH" else orange_fill if risk == "MEDIUM" else green_fill
        rn_flag = " — Release Notes Applied" if impact.get("release_notes_provided") else ""

        ws5.merge_cells("A1:G1")
        c = ws5["A1"]
        c.value = f"IMPACTED AREAS & RELEASE IMPACT — Overall Risk: {risk}{rn_flag}"
        c.fill = risk_fill; c.font = Font(bold=True, size=12, color="FFFFFF")
        c.alignment = Alignment(horizontal="center", vertical="center")
        ws5.row_dimensions[1].height = 28

        # ── Section A: Impacted process areas ─────────────────────────────────
        ws5.merge_cells("A2:G2")
        c = ws5["A2"]
        c.value = "BUSINESS PROCESS AREAS TO TEST"
        c.fill = blue_fill; c.font = Font(bold=True, size=10, color="FFFFFF")
        c.alignment = Alignment(horizontal="left", vertical="center"); c.border = thin
        ws5.row_dimensions[2].height = 20

        # "Severity" (not "Priority") — the Config Test Cases sheet already has its
        # own "Priority" column for individual test cases; using the same word here
        # for area-level severity made two different-but-related scales look like
        # a data mismatch when their counts didn't line up 1:1.
        headers_a = ["Process Area", "Severity", "Test Focus", "Driven by Config Items"]
        widths5   = {1:36, 2:12, 3:55, 4:45, 5:1, 6:1, 7:1}
        for ci, h in enumerate(headers_a, 1):
            hdr(ws5.cell(row=3, column=ci, value=h), fill=blue_fill)
        ws5.row_dimensions[3].height = 18

        ri5 = 4
        _sev_fill = {
            "HIGH": PatternFill("solid", fgColor="FEE2E2"),
            "MEDIUM": PatternFill("solid", fgColor="FEF3C7"),
            "LOW": PatternFill("solid", fgColor="E0F2FE"),
        }
        for area in impact.get("impacted_areas", []):
            severity = area.get("severity", "")
            is_high = severity == "HIGH"
            row_fill = _sev_fill.get(severity, PatternFill("solid", fgColor="FFFFFF"))
            vals = [
                area.get("area", ""),
                severity,
                area.get("test_focus", ""),
                ", ".join(area.get("driven_by", [])),
            ]
            for ci, v in enumerate(vals, 1):
                c = ws5.cell(row=ri5, column=ci, value=v)
                dat(c, fill=row_fill)
                if ci == 2:
                    c.font = Font(size=9, bold=True, color=ORACLE_RED if is_high else AMBER)
            ws5.row_dimensions[ri5].height = est_row_height(vals, [36, 12, 55, 45], font_pt=9, min_height=18)
            ri5 += 1

        # ── Section B: TBD risks ───────────────────────────────────────────────
        tbd_risks = impact.get("tbd_risks", [])
        if tbd_risks:
            ri5 += 1
            ws5.merge_cells(f"A{ri5}:G{ri5}")
            c = ws5.cell(row=ri5, column=1, value="TBD CONFIG ITEMS — IMPACT UNKNOWN UNTIL DECIDED")
            c.fill = amber_fill; c.font = Font(bold=True, size=10, color="FFFFFF")
            c.alignment = Alignment(horizontal="left", vertical="center"); c.border = thin
            ws5.row_dimensions[ri5].height = 20
            ri5 += 1
            for tbd in tbd_risks:
                ws5.merge_cells(f"A{ri5}:G{ri5}")
                c = ws5.cell(row=ri5, column=1,
                             value=f"• {tbd.get('parameter','')} (Sheet: {tbd.get('sheet','')}) — {tbd.get('note','')}")
                dat(c, fill=amber_soft)
                ws5.row_dimensions[ri5].height = est_row_height([c.value], [150], font_pt=9, min_height=16)
                ri5 += 1

        # ── Section C: Recommendations ─────────────────────────────────────────
        recs = impact.get("recommendations", [])
        if recs:
            ri5 += 1
            ws5.merge_cells(f"A{ri5}:G{ri5}")
            c = ws5.cell(row=ri5, column=1, value="RECOMMENDATIONS")
            c.fill = blue_fill; c.font = Font(bold=True, size=10, color="FFFFFF")
            c.alignment = Alignment(horizontal="left", vertical="center"); c.border = thin
            ws5.row_dimensions[ri5].height = 20
            for rec in recs:
                ri5 += 1
                ws5.merge_cells(f"A{ri5}:G{ri5}")
                c = ws5.cell(row=ri5, column=1, value=f"• {rec}")
                dat(c, fill=blue_soft)
                ws5.row_dimensions[ri5].height = est_row_height([c.value], [150], font_pt=9, min_height=18)

        set_col_widths(ws5, widths5)

    # ── Sheet 6: New Features & AI Capabilities (optional — only when the
    # caller supplied a release_whats_new payload from core/release_whats_new.py) ──
    if release_whats_new and release_whats_new.get("available"):
        ws6 = wb.create_sheet("New Features & AI")
        ws6.freeze_panes = "A3"

        counts = release_whats_new.get("counts", {})
        ws6.merge_cells("A1:E1")
        c = ws6["A1"]
        c.value = (f"RELEASE {release_whats_new.get('release','')} — "
                   f"{counts.get('total',0)} feature(s), {counts.get('opt_in',0)} opt-in, "
                   f"{counts.get('mandatory',0)} mandatory")
        c.fill = blue_fill; c.font = Font(bold=True, size=12, color="FFFFFF")
        c.alignment = Alignment(horizontal="center", vertical="center")
        ws6.row_dimensions[1].height = 24

        headers6 = ["Module", "Feature", "Type", "Opt-In / Mandatory", "Description"]
        widths6 = {1: 18, 2: 34, 3: 12, 4: 16, 5: 60}
        for ci, h in enumerate(headers6, 1):
            hdr(ws6.cell(row=2, column=ci, value=h), fill=blue_fill)
        ws6.row_dimensions[2].height = 18

        ri6 = 3
        for rwn_module, feats in (release_whats_new.get("modules") or {}).items():
            for f in feats:
                opt_in = bool(f.get("opt_in_required"))
                row_fill = amber_soft if opt_in else green_soft
                vals = [
                    rwn_module, f.get("feature_name", ""), f.get("change_type", ""),
                    "Opt-In" if opt_in else "Mandatory", f.get("description", ""),
                ]
                for ci, v in enumerate(vals, 1):
                    dat(ws6.cell(row=ri6, column=ci, value=v), fill=row_fill)
                ri6 += 1
        set_col_widths(ws6, widths6)

        # AI capabilities block, appended below the feature table.
        ai = release_whats_new.get("ai_summary") or {}
        agents = ai.get("agents") or []
        ri6 += 1
        ws6.merge_cells(f"A{ri6}:E{ri6}")
        carried = ai.get("agents_carried_from")
        title = (f"AI CAPABILITIES — {len(agents)} agent(s)"
                 + (f" (carried forward from {carried})" if carried else ""))
        c = ws6.cell(row=ri6, column=1, value=title)
        c.fill = red_fill; c.font = Font(bold=True, size=10, color="FFFFFF")
        c.alignment = Alignment(horizontal="left", vertical="center"); c.border = thin
        ws6.row_dimensions[ri6].height = 20
        ri6 += 1
        headers_ai = ["Agent", "Module", "Risk", "Enablement", "Description"]
        for ci, h in enumerate(headers_ai, 1):
            hdr(ws6.cell(row=ri6, column=ci, value=h), fill=red_fill)
        ws6.row_dimensions[ri6].height = 18
        for a in agents:
            ri6 += 1
            vals = [a.get("agent_name", ""), a.get("module", ""), a.get("risk_level", ""),
                    a.get("enablement", ""), a.get("description", "")]
            for ci, v in enumerate(vals, 1):
                dat(ws6.cell(row=ri6, column=ci, value=v), fill=blue_soft)
        if not agents:
            ri6 += 1
            ws6.merge_cells(f"A{ri6}:E{ri6}")
            dat(ws6.cell(row=ri6, column=1,
                         value=f"No curated AI-agent entries for {release_whats_new.get('release','')} yet."),
                fill=PatternFill("solid", fgColor="FFFFFF"))

    # ── Save ──────────────────────────────────────────────────────────────────
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    module_safe = re.sub(r"[^A-Za-z0-9_-]+", "_", module)[:40].strip("_")
    filename_out = f"ConfigReview_{module_safe}_{_timestamp()}.xlsx"
    out_path = os.path.join(output_dir, filename_out)
    for _ws in wb.worksheets:
        apply_print_setup(_ws, header_rows=None, landscape=(_ws.title != "Summary"))
    harden_workbook(wb)
    wb.save(out_path)
    return out_path


# ─── Word ─────────────────────────────────────────────────────────────────────

def build_config_word(
    workbook_data: dict,
    validation: dict,
    test_cases: list,
    impact: Optional[dict],
    output_dir: str,
) -> str:
    """Build a formatted Word (.docx) Config Review report. Returns file path."""
    from docx import Document
    from docx.shared import Pt, RGBColor, Inches
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    workbook_data, validation, test_cases, impact = (
        clean_tree(workbook_data), clean_tree(validation), clean_tree(test_cases), clean_tree(impact))
    doc = Document()

    # Page margins
    for section in doc.sections:
        section.top_margin    = Inches(0.8)
        section.bottom_margin = Inches(0.8)
        section.left_margin   = Inches(1.0)
        section.right_margin  = Inches(1.0)

    module   = workbook_data.get("module_detected", "General")
    filename = workbook_data.get("filename", "Config Workbook")
    score    = validation.get("completeness_score", 0)
    status   = validation.get("status", "UNKNOWN")

    def _rgb(hex_str):
        h = hex_str.lstrip("#")
        return RGBColor(int(h[0:2],16), int(h[2:4],16), int(h[4:6],16))

    def heading(text, level=1, color="C50034"):
        p = doc.add_heading(text, level=level)
        for run in p.runs:
            run.font.color.rgb = _rgb(color)
        return p

    def para(text, bold=False, size=10, color=None):
        p = doc.add_paragraph()
        run = p.add_run(text)
        run.bold = bold
        run.font.size = Pt(size)
        if color:
            run.font.color.rgb = _rgb(color)
        return p

    def table_row(table, cells, bold=False, bg=None):
        row = table.add_row()
        from docx.oxml.ns import qn
        from docx.oxml import OxmlElement
        for i, val in enumerate(cells):
            cell = row.cells[i]
            cell.text = str(val)
            for run in cell.paragraphs[0].runs:
                run.bold = bold
                run.font.size = Pt(9)
            if bg:
                tc_pr = cell._tc.get_or_add_tcPr()
                shd = OxmlElement("w:shd")
                shd.set(qn("w:fill"), bg.replace("#",""))
                shd.set(qn("w:val"), "clear")
                tc_pr.append(shd)
        return row

    # ── Title page ────────────────────────────────────────────────────────────
    t = doc.add_paragraph()
    t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = t.add_run("Oracle Fusion — Configuration Workbook Review")
    run.bold = True; run.font.size = Pt(20); run.font.color.rgb = _rgb("C50034")

    doc.add_paragraph()
    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = sub.add_run(f"{module} Module  |  {filename}")
    run.font.size = Pt(13); run.font.color.rgb = _rgb("1E3C78")

    doc.add_paragraph()
    meta = doc.add_paragraph()
    meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = meta.add_run(f"Review Date: {_today_str()}  |  Generated by {INFOBEANS}")
    run.font.size = Pt(10); run.font.color.rgb = _rgb("666666")

    doc.add_page_break()

    # ── Section 1: Summary ────────────────────────────────────────────────────
    heading("1. Review Summary")
    score_color = "15803D" if score >= 80 else "B45309" if score >= 60 else "C50034"
    para(f"Completeness Score: {score}/100 — {status}", bold=True, color=score_color, size=12)
    doc.add_paragraph()

    tbl = doc.add_table(rows=1, cols=2)
    tbl.style = "Table Grid"
    hrow = tbl.rows[0]
    for i, h in enumerate(["Metric", "Value"]):
        hrow.cells[i].text = h
        for run in hrow.cells[i].paragraphs[0].runs:
            run.bold = True; run.font.size = Pt(9)

    rows_data = [
        ("Source File",           filename),
        ("Module",                module),
        ("Completeness Score",    f"{score}/100 — {status}"),
        ("Total Config Items",    str(validation.get("total_items", 0))),
        ("Configured Items",      str(validation.get("configured_items", 0))),
        ("TBD / Pending Items",   str(validation.get("tbd_count", 0))),
        ("High-Risk TBD Items",   str(validation.get("high_risk_tbd_count", 0))),
        ("Test Cases Generated",  str(len(test_cases))),
        ("Sheets Reviewed",       ", ".join(workbook_data.get("sheet_names", [])[:6])),
    ]
    for lbl, val in rows_data:
        table_row(tbl, [lbl, val])

    doc.add_paragraph()

    # Issues
    issues = validation.get("issues", [])
    if issues:
        heading("2. Issues Found", level=2, color="B45309")
        for issue in issues:
            p = doc.add_paragraph(style="List Bullet")
            run = p.add_run(issue)
            run.font.size = Pt(10)

    # Missing mandatory fields
    missing = validation.get("missing_mandatory_fields", [])
    if missing:
        heading("3. Missing Mandatory Fields", level=2, color="C50034")
        for f in missing:
            p = doc.add_paragraph(style="List Bullet")
            run = p.add_run(f)
            run.font.size = Pt(10); run.font.color.rgb = _rgb("C50034")

    # High-risk TBD
    hr_items = validation.get("high_risk_tbd_items", [])
    if hr_items:
        heading("4. High-Risk TBD Items — Must Resolve Before UAT", level=2, color="C50034")
        tbl2 = doc.add_table(rows=1, cols=3)
        tbl2.style = "Table Grid"
        for i, h in enumerate(["Parameter", "Sheet", "Action"]):
            hrow2 = tbl2.rows[0]
            hrow2.cells[i].text = h
            for run in hrow2.cells[i].paragraphs[0].runs:
                run.bold = True; run.font.size = Pt(9)
        for item in hr_items:
            table_row(tbl2, [
                item.get("parameter",""),
                item.get("sheet",""),
                "Finalise decision and configure before UAT",
            ])
        doc.add_paragraph()

    # Release impact
    if impact:
        heading("5. Impacted Areas & Release Impact Analysis", level=2, color="1E3C78")
        risk = impact.get("overall_risk_level", "LOW")
        risk_color = "C50034" if risk == "HIGH" else "B45309" if risk == "MEDIUM" else "15803D"
        rn_note = " (Release Notes Applied)" if impact.get("release_notes_provided") else ""
        para(f"Overall Risk Level: {risk}{rn_note}", bold=True, color=risk_color, size=11)
        para(
            f"Config Items Mapped: {impact.get('impacted_items_count', 0)}  |  "
            f"High-Priority Areas: {impact.get('high_risk_count', 0)}  |  "
            f"TBD Items: {len(impact.get('tbd_risks', []))}"
        )
        doc.add_paragraph()

        areas = impact.get("impacted_areas", [])
        if areas:
            para("Business Process Areas to Test:", bold=True)
            tbl_a = doc.add_table(rows=1, cols=3)
            tbl_a.style = "Table Grid"
            for i, h in enumerate(["Process Area", "Severity", "Test Focus"]):
                hrow_a = tbl_a.rows[0]
                hrow_a.cells[i].text = h
                for run in hrow_a.cells[i].paragraphs[0].runs:
                    run.bold = True; run.font.size = Pt(9)
            for area in areas:
                table_row(tbl_a, [
                    area.get("area", ""),
                    area.get("severity", ""),
                    area.get("test_focus", ""),
                ])
            doc.add_paragraph()

        tbd_risks = impact.get("tbd_risks", [])
        if tbd_risks:
            para("TBD Items — Impact Unknown Until Decided:", bold=True)
            for t in tbd_risks[:10]:
                p = doc.add_paragraph(style="List Bullet")
                p.add_run(f"{t.get('parameter','')} ({t.get('sheet','')})").font.size = Pt(10)
            if len(tbd_risks) > 10:
                para(f"... and {len(tbd_risks) - 10} more TBD item(s): see the High-Risk & TBD sheet of the Excel report.",
                     size=9, color="666666")
            doc.add_paragraph()

        for rec in impact.get("recommendations", []):
            p = doc.add_paragraph(style="List Bullet")
            p.add_run(rec).font.size = Pt(10)
        doc.add_paragraph()

    # Test cases
    if test_cases:
        doc.add_page_break()
        heading("6. Generated Config Test Cases")
        if len(test_cases) > 50:
            para(f"The first 50 of {len(test_cases)} test cases are listed here; the Excel report has all of them.",
                 size=9, color="666666")
        for tc in test_cases[:50]:
            heading(f"{tc.get('tc_id','')} — {tc.get('tc_name','')}", level=2, color="1E3C78")
            para(f"Type: {tc.get('test_type','')}  |  Priority: {tc.get('priority','')}  |  Area: {tc.get('sub_module','')}")
            para(f"Objective: {tc.get('objective','')}")
            doc.add_paragraph()
            steps = [st for st in (tc.get("steps") or []) if isinstance(st, dict)]
            if steps:
                tbl_s = doc.add_table(rows=1, cols=3)
                tbl_s.style = "Table Grid"
                for i, h in enumerate(["Step", "Action", "Expected"]):
                    hrow_s = tbl_s.rows[0]
                    hrow_s.cells[i].text = h
                    for run in hrow_s.cells[i].paragraphs[0].runs:
                        run.bold = True; run.font.size = Pt(9)
                for step in steps:
                    table_row(tbl_s, [
                        str(step.get("step_no","")),
                        step.get("action",""),
                        step.get("expected",""),
                    ])
            doc.add_paragraph()

    # Footer
    doc.add_page_break()
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(f"Generated by {INFOBEANS} — Oracle Fusion Configuration Review  |  {_today_str()}")
    run.font.size = Pt(9); run.font.color.rgb = _rgb("999999")

    # Save
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    module_safe = re.sub(r"[^A-Za-z0-9_-]+", "_", module)[:40].strip("_")
    filename_out = f"ConfigReview_{module_safe}_{_timestamp()}.docx"
    out_path = os.path.join(output_dir, filename_out)
    doc.save(out_path)
    return out_path
