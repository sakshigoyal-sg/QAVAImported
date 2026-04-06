"""
Impact Output Builder — Generates Excel and JSON reports for Release Impact Analysis.
6-sheet Excel workbook with Oracle branding.
"""

import json
import os
from datetime import datetime
from pathlib import Path

# Reuse color constants from output_builder
from .output_builder import (
    ORACLE_RED, ORACLE_BLUE, ORACLE_ORANGE, ORACLE_LIGHT_GRAY,
    ORACLE_PINK_ALT, ORACLE_BLUE_ALT, INFOBEANS,
    _today_str, _now_iso, _safe,
)

SEVERITY_COLORS = {
    "High":   ("C50034", "FFFFFF"),  # red bg, white text
    "Medium": ("E8520A", "FFFFFF"),  # orange bg, white text
    "Low":    ("1A7A3C", "FFFFFF"),  # green bg, white text
}
CHANGE_TYPE_COLORS = {
    "Breaking":   "C50034",
    "Removed":    "8B0000",
    "Deprecated": "E8520A",
    "Enhanced":   ORACLE_BLUE,
    "New":        "1A7A3C",
}
PRIORITY_COLORS = {
    "Immediate":   "C50034",
    "Short-Term":  "E8520A",
    "Long-Term":   "1A7A3C",
    "P1":          "C50034",
    "P2":          "E8520A",
    "P3":          "1A7A3C",
}


def build_impact_excel(analysis: dict, params: dict, job_id: str, output_dir: str) -> str:
    """Build 6-sheet Impact Analysis Excel workbook. Returns file path."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()

    # ── Style primitives ──
    red_fill    = PatternFill("solid", fgColor=ORACLE_RED)
    blue_fill   = PatternFill("solid", fgColor=ORACLE_BLUE)
    orange_fill = PatternFill("solid", fgColor=ORACLE_ORANGE)
    gray_fill   = PatternFill("solid", fgColor=ORACLE_LIGHT_GRAY)
    white_fill  = PatternFill("solid", fgColor="FFFFFF")
    pink_fill   = PatternFill("solid", fgColor=ORACLE_PINK_ALT)
    blue_alt    = PatternFill("solid", fgColor=ORACLE_BLUE_ALT)

    thin = Border(
        left=Side(style="thin", color="CCCCCC"),
        right=Side(style="thin", color="CCCCCC"),
        top=Side(style="thin", color="CCCCCC"),
        bottom=Side(style="thin", color="CCCCCC"),
    )

    def hdr(cell, fill=None, size=9, color="FFFFFF"):
        cell.fill = fill or red_fill
        cell.font = Font(bold=True, size=size, color=color)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin

    def dat(cell, fill=None, size=9, bold=False, align="left"):
        if fill:
            cell.fill = fill
        cell.font = Font(size=size, bold=bold)
        cell.alignment = Alignment(horizontal=align, vertical="top", wrap_text=True)
        cell.border = thin

    def severity_fill(sev: str) -> PatternFill:
        c = SEVERITY_COLORS.get(sev, ("CCCCCC", "000000"))
        return PatternFill("solid", fgColor=c[0])

    def severity_font(sev: str):
        c = SEVERITY_COLORS.get(sev, ("CCCCCC", "000000"))
        return Font(bold=True, size=9, color=c[1])

    def set_widths(ws, widths: dict):
        for col, w in widths.items():
            ws.column_dimensions[get_column_letter(col)].width = w

    def empty_row(ws, col_count: int, message: str = "No items identified for this release."):
        """Write a graceful 'no data' row spanning all columns."""
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=col_count)
        cell = ws.cell(row=2, column=1, value=message)
        cell.fill = PatternFill("solid", fgColor="F9F9F9")
        cell.font = Font(italic=True, size=9, color="888888")
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = thin
        ws.row_dimensions[2].height = 28

    stats = analysis.get("stats", {})
    modules = analysis.get("impacted_modules", [])
    configs = analysis.get("impacted_configurations", [])
    integrations = analysis.get("impacted_integrations", [])
    regression = analysis.get("regression_test_areas", [])
    actions = analysis.get("recommended_actions", [])
    overall_risk = analysis.get("overall_risk", "Medium")
    release = params.get("oracle_release", "26A")
    module_hint = params.get("module", "All")

    risk_color = SEVERITY_COLORS.get(overall_risk, ("CCCCCC", "000000"))[0]

    # ════════════════════════════════════════════════════════
    # SHEET 1: Executive Summary
    # ════════════════════════════════════════════════════════
    ws1 = wb.active
    ws1.title = "Executive Summary"

    ws1.merge_cells("A1:G1")
    c = ws1["A1"]
    c.value = f"ORACLE FUSION CLOUD {release} — RELEASE IMPACT ANALYSIS"
    c.fill = red_fill
    c.font = Font(bold=True, size=14, color="FFFFFF")
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws1.row_dimensions[1].height = 32

    ws1.merge_cells("A2:G2")
    c = ws1["A2"]
    c.value = f"Module Focus: {module_hint}  |  Analysis Date: {_today_str()}  |  {INFOBEANS}"
    c.font = Font(size=10, color=ORACLE_BLUE)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws1.row_dimensions[2].height = 20

    # Overall risk banner
    ws1.merge_cells("A4:G4")
    risk_cell = ws1["A4"]
    risk_cell.value = f"OVERALL RISK LEVEL: {overall_risk.upper()}"
    risk_cell.fill = PatternFill("solid", fgColor=risk_color)
    risk_cell.font = Font(bold=True, size=16, color="FFFFFF")
    risk_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws1.row_dimensions[4].height = 36

    # Stats cards (row 6 labels, row 7 values)
    stat_data = [
        ("Impacted Modules",    stats.get("total_impacted_modules", len(modules)),    ORACLE_RED),
        ("High Severity",       stats.get("high_severity_count", 0),                  "C50034"),
        ("Breaking Changes",    stats.get("breaking_changes", 0),                     "8B0000"),
        ("Regression Areas",    stats.get("total_regression_areas", len(regression)), ORACLE_BLUE),
        ("Actions Required",    stats.get("total_actions", len(actions)),              "1A7A3C"),
        ("Deprecated Items",    stats.get("deprecated_items", 0),                     ORACLE_ORANGE),
        ("Document Summary",    "See below",                                           "888888"),
    ]
    ws1.row_dimensions[6].height = 18
    ws1.row_dimensions[7].height = 38
    for col_idx, (label, value, color) in enumerate(stat_data[:6], 1):
        fill = PatternFill("solid", fgColor=color)
        lc = ws1.cell(row=6, column=col_idx, value=label)
        lc.fill = fill
        lc.font = Font(bold=True, size=9, color="FFFFFF")
        lc.alignment = Alignment(horizontal="center", vertical="center")
        lc.border = thin
        vc = ws1.cell(row=7, column=col_idx, value=value)
        vc.fill = fill
        vc.font = Font(bold=True, size=22, color="FFFFFF")
        vc.alignment = Alignment(horizontal="center", vertical="center")
        vc.border = thin

    # Executive summary text
    row_start = 9
    summary_label = ws1.cell(row=row_start, column=1, value="Executive Summary")
    summary_label.fill = gray_fill
    summary_label.font = Font(bold=True, size=9)
    summary_label.border = thin
    summary_label.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)

    ws1.merge_cells(f"B{row_start}:G{row_start}")
    summary_cell = ws1.cell(row=row_start, column=2, value=analysis.get("executive_summary", ""))
    summary_cell.font = Font(size=9)
    summary_cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
    summary_cell.border = thin
    ws1.row_dimensions[row_start].height = 80

    # Document summary
    row_start += 1
    ds_label = ws1.cell(row=row_start, column=1, value="Document Summary")
    ds_label.fill = gray_fill
    ds_label.font = Font(bold=True, size=9)
    ds_label.border = thin
    ds_label.alignment = Alignment(horizontal="left", vertical="top")

    ws1.merge_cells(f"B{row_start}:G{row_start}")
    ds_cell = ws1.cell(row=row_start, column=2, value=analysis.get("document_summary", ""))
    ds_cell.font = Font(size=9)
    ds_cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
    ds_cell.border = thin
    ws1.row_dimensions[row_start].height = 50

    set_widths(ws1, {1: 22, 2: 30, 3: 18, 4: 18, 5: 18, 6: 18, 7: 18})

    # ════════════════════════════════════════════════════════
    # SHEET 2: Breaking Changes (consolidated high-visibility tab)
    # ════════════════════════════════════════════════════════
    ws_bc = wb.create_sheet("⚠ Breaking Changes")
    ws_bc.freeze_panes = "A2"
    ws_bc.sheet_properties.tabColor = "C50034"  # red tab

    bc_headers = ["Category", "Item / Module", "Change Type", "Severity", "Description", "Immediate Action Required"]
    bc_widths = {1: 18, 2: 28, 3: 14, 4: 12, 5: 55, 6: 50}
    dark_red_fill = PatternFill("solid", fgColor="8B0000")
    for col_idx, h in enumerate(bc_headers, 1):
        hdr(ws_bc.cell(row=1, column=col_idx, value=h), fill=dark_red_fill)
    ws_bc.row_dimensions[1].height = 28
    set_widths(ws_bc, bc_widths)

    bc_rows = []
    # Collect breaking/removed/deprecated integrations
    for intg in integrations:
        ct = intg.get("change_type", "")
        if ct in ("Breaking", "Removed", "Deprecated"):
            bc_rows.append({
                "category": "Integration / API",
                "item": intg.get("integration_name", ""),
                "change_type": ct,
                "severity": intg.get("severity", "High"),
                "description": intg.get("description", ""),
                "action": intg.get("recommended_action", ""),
            })
    # Collect High-severity modules
    for mod in modules:
        if mod.get("severity") == "High":
            bc_rows.append({
                "category": "Module",
                "item": mod.get("module_name", ""),
                "change_type": "High Impact",
                "severity": "High",
                "description": mod.get("impact_description", ""),
                "action": "; ".join(mod.get("key_changes", []))[:300],
            })
    # Collect High-severity configs
    for cfg in configs:
        if cfg.get("severity") == "High":
            bc_rows.append({
                "category": "Configuration",
                "item": cfg.get("config_area", ""),
                "change_type": "Mandatory",
                "severity": "High",
                "description": cfg.get("description", ""),
                "action": cfg.get("action_required", ""),
            })

    if bc_rows:
        for row_idx, bc in enumerate(bc_rows, 2):
            ct = bc["change_type"]
            ct_color = CHANGE_TYPE_COLORS.get(ct, "C50034")
            sev = bc["severity"]
            row_fill = PatternFill("solid", fgColor="FFF5F5")
            row_data = [bc["category"], bc["item"], ct, sev, bc["description"], bc["action"]]
            for col_idx, val in enumerate(row_data, 1):
                cell = ws_bc.cell(row=row_idx, column=col_idx, value=val)
                if col_idx == 3:
                    cell.fill = PatternFill("solid", fgColor=ct_color)
                    cell.font = Font(bold=True, size=9, color="FFFFFF")
                    cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
                    cell.border = thin
                elif col_idx == 4:
                    cell.fill = severity_fill(sev)
                    cell.font = severity_font(sev)
                    cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
                    cell.border = thin
                else:
                    dat(cell, fill=row_fill)
            ws_bc.row_dimensions[row_idx].height = 45
    else:
        empty_row(ws_bc, len(bc_headers), "No breaking changes identified for this release. ✓")
        ws_bc.cell(row=2, column=1).font = Font(italic=True, size=9, color="1A7A3C")

    # ════════════════════════════════════════════════════════
    # SHEET 3: Impacted Modules
    # ════════════════════════════════════════════════════════
    ws2 = wb.create_sheet("Impacted Modules")
    ws2.freeze_panes = "A2"

    m_headers = ["Module Name", "Severity", "Impact Description", "Affected Features", "Effort", "Navigation Path"]
    m_widths = {1: 22, 2: 12, 3: 50, 4: 40, 5: 12, 6: 45}
    for col_idx, h in enumerate(m_headers, 1):
        hdr(ws2.cell(row=1, column=col_idx, value=h))
    ws2.row_dimensions[1].height = 28
    set_widths(ws2, m_widths)

    if modules:
        for row_idx, mod in enumerate(modules, 2):
            sev = mod.get("severity", "Medium")
            row_fill = white_fill if row_idx % 2 == 0 else blue_alt
            features = "\n".join(f"• {f}" for f in mod.get("affected_features", []))
            row_data = [
                mod.get("module_name", ""),
                sev,
                mod.get("impact_description", ""),
                features,
                mod.get("effort_estimate", ""),
                mod.get("navigation_path", ""),
            ]
            for col_idx, val in enumerate(row_data, 1):
                cell = ws2.cell(row=row_idx, column=col_idx, value=val)
                if col_idx == 2:  # Severity column — color coded
                    cell.fill = severity_fill(sev)
                    cell.font = severity_font(sev)
                    cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
                    cell.border = thin
                else:
                    dat(cell, fill=row_fill)
            ws2.row_dimensions[row_idx].height = max(40, len(features.split("\n")) * 14)
    else:
        empty_row(ws2, len(m_headers))

    # ════════════════════════════════════════════════════════
    # SHEET 3: Configurations
    # ════════════════════════════════════════════════════════
    ws3 = wb.create_sheet("Configurations")
    ws3.freeze_panes = "A2"

    c_headers = ["Config Area", "Module", "Severity", "Description", "Action Required", "Navigation Path"]
    c_widths = {1: 28, 2: 20, 3: 12, 4: 50, 5: 45, 6: 45}
    for col_idx, h in enumerate(c_headers, 1):
        hdr(ws3.cell(row=1, column=col_idx, value=h), fill=blue_fill)
    ws3.row_dimensions[1].height = 28
    set_widths(ws3, c_widths)

    if configs:
        for row_idx, cfg in enumerate(configs, 2):
            sev = cfg.get("severity", "Medium")
            row_fill = white_fill if row_idx % 2 == 0 else pink_fill
            row_data = [
                cfg.get("config_area", ""),
                cfg.get("module", ""),
                sev,
                cfg.get("description", ""),
                cfg.get("action_required", ""),
                cfg.get("navigation_path", ""),
            ]
            for col_idx, val in enumerate(row_data, 1):
                cell = ws3.cell(row=row_idx, column=col_idx, value=val)
                if col_idx == 3:
                    cell.fill = severity_fill(sev)
                    cell.font = severity_font(sev)
                    cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
                    cell.border = thin
                else:
                    dat(cell, fill=row_fill)
            ws3.row_dimensions[row_idx].height = 40
    else:
        empty_row(ws3, len(c_headers))

    # ════════════════════════════════════════════════════════
    # SHEET 4: Integrations
    # ════════════════════════════════════════════════════════
    ws4 = wb.create_sheet("Integrations")
    ws4.freeze_panes = "A2"

    i_headers = ["Integration / API", "Module", "Change Type", "Severity", "Description", "Recommended Action"]
    i_widths = {1: 30, 2: 20, 3: 14, 4: 12, 5: 50, 6: 45}
    for col_idx, h in enumerate(i_headers, 1):
        hdr(ws4.cell(row=1, column=col_idx, value=h), fill=orange_fill)
    ws4.row_dimensions[1].height = 28
    set_widths(ws4, i_widths)

    if integrations:
        for row_idx, intg in enumerate(integrations, 2):
            sev = intg.get("severity", "Medium")
            change_type = intg.get("change_type", "Enhanced")
            ct_color = CHANGE_TYPE_COLORS.get(change_type, "888888")
            row_fill = white_fill if row_idx % 2 == 0 else PatternFill("solid", fgColor="FFF3E8")
            row_data = [
                intg.get("integration_name", ""),
                intg.get("module", ""),
                change_type,
                sev,
                intg.get("description", ""),
                intg.get("recommended_action", ""),
            ]
            for col_idx, val in enumerate(row_data, 1):
                cell = ws4.cell(row=row_idx, column=col_idx, value=val)
                if col_idx == 3:  # Change type
                    cell.fill = PatternFill("solid", fgColor=ct_color)
                    cell.font = Font(bold=True, size=9, color="FFFFFF")
                    cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
                    cell.border = thin
                elif col_idx == 4:  # Severity
                    cell.fill = severity_fill(sev)
                    cell.font = severity_font(sev)
                    cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
                    cell.border = thin
                else:
                    dat(cell, fill=row_fill)
            ws4.row_dimensions[row_idx].height = 40
    else:
        empty_row(ws4, len(i_headers))

    # ════════════════════════════════════════════════════════
    # SHEET 5: Regression Test Plan
    # ════════════════════════════════════════════════════════
    ws5 = wb.create_sheet("Regression Test Plan")
    ws5.freeze_panes = "A2"

    r_headers = ["Test Area", "Module", "Priority", "Test Scope", "Rationale", "Est. Cycles", "Status"]
    r_widths = {1: 35, 2: 20, 3: 10, 4: 55, 5: 45, 6: 12, 7: 16}
    for col_idx, h in enumerate(r_headers, 1):
        hdr(ws5.cell(row=1, column=col_idx, value=h), fill=PatternFill("solid", fgColor="1A7A3C"))
    ws5.row_dimensions[1].height = 28
    set_widths(ws5, r_widths)

    if regression:
        for row_idx, reg in enumerate(regression, 2):
            priority = reg.get("priority", "P2")
            p_color = PRIORITY_COLORS.get(priority, "888888")
            row_fill = white_fill if row_idx % 2 == 0 else PatternFill("solid", fgColor="EDF7F0")
            row_data = [
                reg.get("area", ""),
                reg.get("module", ""),
                priority,
                reg.get("test_scope", ""),
                reg.get("rationale", ""),
                reg.get("estimated_cycles", 1),
                "Not Started",
            ]
            for col_idx, val in enumerate(row_data, 1):
                cell = ws5.cell(row=row_idx, column=col_idx, value=val)
                if col_idx == 3:
                    cell.fill = PatternFill("solid", fgColor=p_color)
                    cell.font = Font(bold=True, size=9, color="FFFFFF")
                    cell.alignment = Alignment(horizontal="center", vertical="top")
                    cell.border = thin
                else:
                    dat(cell, fill=row_fill)
            ws5.row_dimensions[row_idx].height = 45
    else:
        empty_row(ws5, len(r_headers))

    # ════════════════════════════════════════════════════════
    # SHEET 6: Action Plan
    # ════════════════════════════════════════════════════════
    ws6 = wb.create_sheet("Action Plan")
    ws6.freeze_panes = "A2"

    a_headers = ["Action ID", "Title", "Priority", "Category", "Description", "Owner Role", "Effort", "Pre-Go-Live", "Status"]
    a_widths = {1: 12, 2: 35, 3: 14, 4: 16, 5: 55, 6: 25, 7: 12, 8: 12, 9: 16}
    for col_idx, h in enumerate(a_headers, 1):
        hdr(ws6.cell(row=1, column=col_idx, value=h), fill=PatternFill("solid", fgColor="7C3AED"))
    ws6.row_dimensions[1].height = 28
    set_widths(ws6, a_widths)

    if actions:
        for row_idx, act in enumerate(actions, 2):
            priority = act.get("priority", "Short-Term")
            p_color = PRIORITY_COLORS.get(priority, "888888")
            row_fill = white_fill if row_idx % 2 == 0 else PatternFill("solid", fgColor="F5F0FF")
            pre_go_live = "✓ Yes" if act.get("due_before_go_live", False) else "No"
            row_data = [
                act.get("action_id", ""),
                act.get("title", ""),
                priority,
                act.get("category", ""),
                act.get("description", ""),
                act.get("owner_role", ""),
                act.get("effort", ""),
                pre_go_live,
                "Open",
            ]
            for col_idx, val in enumerate(row_data, 1):
                cell = ws6.cell(row=row_idx, column=col_idx, value=val)
                if col_idx == 3:
                    cell.fill = PatternFill("solid", fgColor=p_color)
                    cell.font = Font(bold=True, size=9, color="FFFFFF")
                    cell.alignment = Alignment(horizontal="center", vertical="top")
                    cell.border = thin
                elif col_idx == 8:
                    dat(cell, fill=PatternFill("solid", fgColor="E8F5EE") if pre_go_live.startswith("✓") else row_fill)
                else:
                    dat(cell, fill=row_fill)
            ws6.row_dimensions[row_idx].height = 45
    else:
        empty_row(ws6, len(a_headers))

    # Save
    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"ReleaseImpact_{release}_{module_hint}_{timestamp}.xlsx"
    filepath = os.path.join(output_dir, filename)
    wb.save(filepath)
    return filepath


def build_impact_json(analysis: dict, params: dict, output_dir: str, elapsed_seconds: float = 0) -> str:
    """Build structured JSON export for impact analysis. Returns file path."""
    output = {
        "meta": {
            "generated_by": "Oracle Fusion Release Impact Analyzer",
            "generated_by_company": INFOBEANS,
            "generated_at": _now_iso(),
            "oracle_release": params.get("oracle_release", "26A"),
            "module_focus": params.get("module", "All"),
            "ai_provider": params.get("provider", ""),
            "ai_model": params.get("model", ""),
            "elapsed_seconds": round(elapsed_seconds, 2),
            "version": "1.0.0",
        },
        "analysis": analysis,
    }

    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    release = params.get("oracle_release", "26A")
    module_hint = params.get("module", "All")
    filename = f"ReleaseImpact_{release}_{module_hint}_{timestamp}.json"
    filepath = os.path.join(output_dir, filename)
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    return filepath


# ─── Word Builder ──────────────────────────────────────────────────────────────

def build_impact_word(analysis: dict, params: dict, job_id: str, output_dir: str) -> str:
    """Build a formatted Word (.docx) Impact Analysis report. Returns file path."""
    from docx import Document
    from docx.shared import Pt, RGBColor, Inches
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    doc = Document()

    for section in doc.sections:
        section.top_margin = Inches(0.75)
        section.bottom_margin = Inches(0.75)
        section.left_margin = Inches(0.9)
        section.right_margin = Inches(0.9)

    RED = RGBColor(0xC5, 0x00, 0x34)
    BLUE = RGBColor(0x1E, 0x3C, 0x78)
    DARK = RGBColor(0x22, 0x22, 0x33)
    GRAY = RGBColor(0x55, 0x55, 0x66)

    modules = analysis.get("impacted_modules", [])
    configs = analysis.get("impacted_configurations", [])
    integrations = analysis.get("impacted_integrations", [])
    regression = analysis.get("regression_test_areas", [])
    actions = analysis.get("recommended_actions", [])
    stats = analysis.get("stats", {})
    overall_risk = analysis.get("overall_risk", "Medium")
    release = params.get("oracle_release", "26A")
    module_hint = params.get("module", "All")

    def _heading(text, level=1, color=None):
        p = doc.add_heading(text, level=level)
        for run in p.runs:
            run.font.color.rgb = color or (RED if level == 1 else BLUE)
            run.font.size = Pt(16 if level == 1 else 13 if level == 2 else 11)
        p.paragraph_format.space_before = Pt(12 if level == 1 else 8)
        p.paragraph_format.space_after = Pt(4)
        return p

    def _para(text, bold=False, italic=False, color=None, size=10, indent=0):
        p = doc.add_paragraph()
        run = p.add_run(str(text))
        run.bold = bold
        run.italic = italic
        run.font.size = Pt(size)
        run.font.color.rgb = color or DARK
        p.paragraph_format.space_after = Pt(2)
        if indent:
            p.paragraph_format.left_indent = Inches(indent)
        return p

    def _kv(label, value):
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(2)
        r_lbl = p.add_run(f"{label}: ")
        r_lbl.bold = True
        r_lbl.font.size = Pt(9.5)
        r_lbl.font.color.rgb = GRAY
        r_val = p.add_run(str(value))
        r_val.font.size = Pt(9.5)
        r_val.font.color.rgb = DARK

    def _table_header(tbl, headers):
        from docx.oxml.ns import qn
        from docx.oxml import OxmlElement
        row = tbl.add_row()
        for cell_obj, h in zip(row.cells, headers):
            cell_obj.text = h
            for para in cell_obj.paragraphs:
                for run in para.runs:
                    run.bold = True
                    run.font.size = Pt(8.5)
                    run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            trPr = row._tr.get_or_add_trPr()
            shd = OxmlElement('w:shd')
            shd.set(qn('w:fill'), 'C50034')
            shd.set(qn('w:color'), 'auto')
            shd.set(qn('w:val'), 'clear')
            trPr.append(shd)

    def _table_row(tbl, cells):
        row = tbl.add_row()
        for cell_obj, val in zip(row.cells, cells):
            cell_obj.text = str(val)
            for para in cell_obj.paragraphs:
                for run in para.runs:
                    run.font.size = Pt(8.5)
        return row

    # ── Title ──
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run(f"ORACLE FUSION CLOUD {release} — RELEASE IMPACT ANALYSIS")
    run.bold = True
    run.font.size = Pt(18)
    run.font.color.rgb = RED

    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    risk_color = {"High": RGBColor(0xC5,0x00,0x34), "Medium": RGBColor(0xE8,0x52,0x0A), "Low": RGBColor(0x1A,0x7A,0x3C)}.get(overall_risk, RED)
    r = sub.add_run(f"Module Focus: {module_hint}  |  Overall Risk: {overall_risk.upper()}  |  {_today_str()}")
    r.font.size = Pt(11)
    r.font.color.rgb = risk_color
    sub.paragraph_format.space_after = Pt(8)

    doc.add_paragraph()

    # ── Stats ──
    _heading("Executive Summary", level=2)
    _kv("Oracle Release", release)
    _kv("Module Focus", module_hint)
    _kv("Overall Risk", overall_risk)
    _kv("Impacted Modules", str(stats.get("total_impacted_modules", len(modules))))
    _kv("High Severity Items", str(stats.get("high_severity_count", 0)))
    _kv("Breaking Changes", str(stats.get("breaking_changes", 0)))
    _kv("Regression Test Areas", str(stats.get("total_regression_areas", len(regression))))
    _kv("Recommended Actions", str(stats.get("total_actions", len(actions))))
    _kv("Generated By", f"{INFOBEANS} — Oracle Fusion AI Portal")

    exec_summary = analysis.get("executive_summary", "")
    if exec_summary:
        doc.add_paragraph()
        _para(exec_summary, size=9.5)

    # ── Impacted Modules ──
    if modules:
        doc.add_paragraph()
        _heading("Impacted Modules", level=2)
        tbl = doc.add_table(rows=0, cols=4)
        tbl.style = "Table Grid"
        _table_header(tbl, ["Module", "Severity", "Impact Description", "Effort"])
        for mod in modules:
            _table_row(tbl, [
                mod.get("module_name", ""),
                mod.get("severity", ""),
                mod.get("impact_description", "")[:300],
                mod.get("effort_estimate", ""),
            ])

    # ── Configurations ──
    if configs:
        doc.add_paragraph()
        _heading("Configuration Changes Required", level=2)
        tbl2 = doc.add_table(rows=0, cols=4)
        tbl2.style = "Table Grid"
        _table_header(tbl2, ["Config Area", "Severity", "Description", "Action Required"])
        for cfg in configs:
            _table_row(tbl2, [
                cfg.get("config_area", ""),
                cfg.get("severity", ""),
                cfg.get("description", "")[:200],
                cfg.get("action_required", "")[:200],
            ])

    # ── Integrations ──
    if integrations:
        doc.add_paragraph()
        _heading("Integration & API Impact", level=2)
        tbl3 = doc.add_table(rows=0, cols=4)
        tbl3.style = "Table Grid"
        _table_header(tbl3, ["Integration / API", "Change Type", "Severity", "Recommended Action"])
        for intg in integrations:
            _table_row(tbl3, [
                intg.get("integration_name", ""),
                intg.get("change_type", ""),
                intg.get("severity", ""),
                intg.get("recommended_action", "")[:200],
            ])

    # ── Regression Areas ──
    if regression:
        doc.add_paragraph()
        _heading("Regression Test Plan", level=2)
        for reg in regression:
            _heading(reg.get("area", ""), level=3)
            _kv("Module", reg.get("module", ""))
            _kv("Priority", reg.get("priority", ""))
            _kv("Rationale", reg.get("rationale", ""))
            _para(reg.get("test_scope", ""), size=9, indent=0.2)

    # ── Actions ──
    if actions:
        doc.add_paragraph()
        _heading("Recommended Actions", level=2)
        tbl4 = doc.add_table(rows=0, cols=5)
        tbl4.style = "Table Grid"
        _table_header(tbl4, ["Action ID", "Title", "Priority", "Category", "Owner"])
        for act in actions:
            _table_row(tbl4, [
                act.get("action_id", ""),
                act.get("title", ""),
                act.get("priority", ""),
                act.get("category", ""),
                act.get("owner_role", ""),
            ])
        doc.add_paragraph()
        for act in actions:
            _heading(f"[{act.get('action_id', '')}] {act.get('title', '')}", level=3)
            _para(act.get("description", ""), size=9, indent=0.2)

    # ── Footer ──
    doc.add_paragraph()
    footer_p = doc.add_paragraph()
    footer_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer_p.paragraph_format.space_before = Pt(20)
    r = footer_p.add_run(f"Generated by {INFOBEANS} | Oracle Fusion AI Portal | {_today_str()}")
    r.italic = True
    r.font.size = Pt(8)
    r.font.color.rgb = GRAY

    # ── Save ──
    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"ReleaseImpact_{release}_{module_hint}_{timestamp}.docx"
    filepath = os.path.join(output_dir, filename)
    doc.save(filepath)
    return filepath
