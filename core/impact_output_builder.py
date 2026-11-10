"""
Impact Output Builder — Generates Excel and JSON reports for Release Impact Analysis.
6-sheet Excel workbook with Oracle branding.
"""

import json
import math
import os
import re
from datetime import datetime
from pathlib import Path

# Reuse color constants from output_builder
from .output_builder import (
    ORACLE_RED, ORACLE_BLUE, ORACLE_ORANGE, ORACLE_LIGHT_GRAY,
    ORACLE_PINK_ALT, ORACLE_BLUE_ALT, INFOBEANS,
    _today_str, _now_iso, _safe,
)
from .excel_safety import harden_workbook
from .export_helpers import strip_internal_fields


def _file_part(value, default: str = "All") -> str:
    """Filename-safe fragment of a user-supplied release / module value. The
    module field is free text (Form(default="All")); a value such as "AP/AR"
    or "..\\x" used to be interpolated straight into the output filename, making
    open() fail with ENOENT *after* the LLM spend, or write outside output_dir."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value if value not in (None, "") else default)).strip("-._")
    return (cleaned or default)[:40]


def _autosize_rows(ws, first_row: int = 2, min_height: float = 30.0, max_height: float = 300.0,
                   line_height: float = 12.5) -> None:
    """Row heights from the wrapped length of the longest cell. The sheets used a
    fixed 40/45pt height whatever the text, so a 3-sentence impact description in a
    50-wide column was cut off at ~3 lines and readable only by resizing rows."""
    widths = {letter: (dim.width or 10) for letter, dim in ws.column_dimensions.items()}
    merged_rows = {r for rng in ws.merged_cells.ranges for r in range(rng.min_row, rng.max_row + 1)}
    for row in ws.iter_rows(min_row=first_row):
        if not row or row[0].row in merged_rows:
            continue
        lines = 1
        for cell in row:
            if cell.value is None:
                continue
            per_line = max(1, int(widths.get(cell.column_letter, 10) * 1.15))
            needed = sum(max(1, math.ceil(len(part) / per_line)) for part in str(cell.value).split("\n"))
            lines = max(lines, needed)
        ws.row_dimensions[row[0].row].height = min(max_height, max(min_height, lines * line_height + 4))


def _add_filter(ws, ncols: int) -> None:
    """Header-row filter over the data block (skipped for the one-row 'nothing
    found' placeholder, which is a merged cell)."""
    if ws.max_row >= 2 and not ws.merged_cells.ranges:
        from openpyxl.utils import get_column_letter
        ws.auto_filter.ref = f"A1:{get_column_letter(ncols)}{ws.max_row}"


_AI_SOURCE_LABELS = {
    "llm_flag": "Flagged by the model",
    "llm_text": "AI keywords in a finding",
    "release_text_scan": "Found in your release text",
    "known_agent_registry": "QAVA known-agent registry",
    "discovered_agents_file": "Ingested-agents file",
}


def _ai_source_label(ai: dict) -> str:
    label = _AI_SOURCE_LABELS.get(ai.get("detection_source", ""), "")
    if ai.get("detection_source") in ("known_agent_registry", "discovered_agents_file") \
            and ai.get("mentioned_in_release_text") is False:
        label += " — not named in your release text"
    return label or "—"

SEVERITY_COLORS = {
    "Critical": ("7F1D1D", "FFFFFF"),  # dark red (the model may rate above High)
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

# Display labels for the impact_confidence field — the raw enum values
# (DIRECT/NOT_APPLICABLE/etc.) stay as-is in the JSON output for programmatic
# consumers, but "NOT_APPLICABLE" read as an alarming all-caps error message
# in the report itself (live feedback: confused with the unrelated Coverage
# Gaps sheet's "Not Analyzed" status, which is a different concept — module
# coverage vs. active-modules relevance). These labels say what the field
# actually means: relevance to the active-modules list the user supplied,
# not whether the finding itself was analyzed.
IMPACT_CONFIDENCE_LABELS = {
    "DIRECT":                  "Direct — Confirmed",
    "CONFIGURATION_DEPENDENT": "Configuration-Dependent",
    "INTEGRATION":             "Integration-Related",
    "POTENTIAL":               "Potential — Unconfirmed",
    "NOT_APPLICABLE":          "Not in Your Active Modules",
    "INFORMATIONAL":           "Informational",
}


def _confidence_label(value: str) -> str:
    return IMPACT_CONFIDENCE_LABELS.get(value, value)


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

    # Citation trust tier — set on findings by core/impact_analyzer.py's
    # _ground_citations_from_kb (VERIFIED/SUPPORTED, real KB match) and
    # _enforce_source_citations (INFERRED, no match — LLM guess only).
    # Older entries predating this field render as INFERRED, which is the
    # correct default: unmatched-until-proven-otherwise, not an error state.
    TIER_COLORS = {
        "VERIFIED":  ("1A7A3C", "FFFFFF"),  # green — same-module, high-confidence KB match
        "SUPPORTED": ("E8520A", "FFFFFF"),  # amber — weaker or cross-module KB match
        "INFERRED":  ("888888", "FFFFFF"),  # grey — no KB match, verify manually
    }

    def tier_fill(tier: str) -> PatternFill:
        c = TIER_COLORS.get(tier, TIER_COLORS["INFERRED"])
        return PatternFill("solid", fgColor=c[0])

    def tier_font(tier: str):
        c = TIER_COLORS.get(tier, TIER_COLORS["INFERRED"])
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
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin
        ws.row_dimensions[2].height = 28 if len(message) < 160 else 44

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

    # AI output validation banner — row 3 is otherwise blank whitespace between
    # the subtitle and the risk banner, so this never displaces existing rows.
    # Only rendered when validate_impact_output() (validation/validator.py,
    # only active with ENABLE_AI_VALIDATION=true) flagged this specific result.
    validation_summary = analysis.get("validation_summary") or {}
    if validation_summary and not validation_summary.get("valid", True):
        ws1.merge_cells("A3:G3")
        vcell = ws1["A3"]
        errs = "; ".join(validation_summary.get("errors", [])) or "See job logs for details"
        vcell.value = (
            f"⚠ AI OUTPUT VALIDATION FLAGGED THIS REPORT — "
            f"Confidence {validation_summary.get('confidence', 0):.2f}. Review before acting: {errs}"
        )
        vcell.fill = PatternFill("solid", fgColor="C50034")
        vcell.font = Font(bold=True, size=10, color="FFFFFF")
        vcell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws1.row_dimensions[3].height = 26

    # Overall risk banner
    ws1.merge_cells("A4:G4")
    risk_cell = ws1["A4"]
    risk_cell.value = f"OVERALL RISK LEVEL: {overall_risk.upper()}"
    risk_cell.fill = PatternFill("solid", fgColor=risk_color)
    risk_cell.font = Font(bold=True, size=16, color="FFFFFF")
    risk_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws1.row_dimensions[4].height = 36

    # Analysis-completeness banner (row 5 is otherwise blank). A partial or
    # empty analysis must never read as an all-clear: when passes failed or the
    # model returned nothing, say so in red directly under the risk level.
    analysis_status = analysis.get("analysis_status", "complete")
    analysis_complete = analysis.get("analysis_complete", True) is not False and analysis_status == "complete"
    if not analysis_complete:
        ws1.merge_cells("A5:G5")
        pc = ws1["A5"]
        warnings_text = " ".join(analysis.get("analysis_warnings") or [])
        pc.value = (
            ("⚠ PARTIAL ANALYSIS — " if analysis_status == "partial" else "⚠ NOT ASSESSED — ")
            + (warnings_text or "The analysis did not complete; do not treat missing findings as 'not impacted'.")
        )
        pc.fill = PatternFill("solid", fgColor="B45309")
        pc.font = Font(bold=True, size=10, color="FFFFFF")
        pc.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws1.row_dimensions[5].height = 44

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
        # A tick only when the analysis actually completed — after a partial /
        # empty analysis "none identified" is not evidence of none.
        empty_row(ws_bc, len(bc_headers),
                  "No breaking changes identified for this release. ✓" if analysis_complete
                  else "None identified in the analysed content — analysis was incomplete (see Executive Summary).")
        ws_bc.cell(row=2, column=1).font = Font(italic=True, size=9, color="1A7A3C" if analysis_complete else "B45309")

    # ════════════════════════════════════════════════════════
    # SHEET 3: Impacted Modules
    # ════════════════════════════════════════════════════════
    ws2 = wb.create_sheet("Impacted Modules")
    ws2.freeze_panes = "A2"

    client_ctx = analysis.get("client_context", {})
    has_client_context = bool(client_ctx.get("active_modules"))
    # Additive column, present only when at least one finding carries it —
    # old entries/jobs from before this field existed render unchanged (same
    # discipline as every other conditional column in this codebase).
    has_confidence = any(mod.get("impact_confidence") for mod in modules)
    m_headers = ["Module Name", "Severity", "Impact Description", "Affected Features", "Effort", "Navigation Path"]
    m_widths = {1: 22, 2: 12, 3: 50, 4: 40, 5: 12, 6: 45}
    next_col = 7
    if has_client_context:
        m_headers.append("Client Relevant")
        m_widths[next_col] = 16
        next_col += 1
    if has_confidence:
        m_headers.append("Impact Confidence")
        m_widths[next_col] = 20
        next_col += 1
    m_headers += ["Source Citation", "Evidence"]
    m_widths[next_col] = 45
    m_widths[next_col + 1] = 14
    m_citation_col, m_evidence_col = next_col, next_col + 1
    for col_idx, h in enumerate(m_headers, 1):
        hdr(ws2.cell(row=1, column=col_idx, value=h))
    ws2.row_dimensions[1].height = 28
    set_widths(ws2, m_widths)

    if modules:
        for row_idx, mod in enumerate(modules, 2):
            sev = mod.get("severity", "Medium")
            row_fill = white_fill if row_idx % 2 == 0 else blue_alt
            features = "\n".join(f"• {f}" for f in mod.get("affected_features", []))
            impact_desc = mod.get("impact_description", "")
            if mod.get("cross_pillar_note"):
                impact_desc = f"{impact_desc}\n\n⚠ {mod['cross_pillar_note']}"
            tier = mod.get("citation_tier", "INFERRED")
            row_data = [
                mod.get("module_name", ""),
                sev,
                impact_desc,
                features,
                mod.get("effort_estimate", ""),
                mod.get("navigation_path", ""),
            ]
            if has_client_context:
                row_data.append("✅ Yes" if mod.get("client_relevant") else "— No")
            if has_confidence:
                row_data.append(_confidence_label(mod.get("impact_confidence", "")))
            row_data += [mod.get("source_citation", ""), tier]
            for col_idx, val in enumerate(row_data, 1):
                cell = ws2.cell(row=row_idx, column=col_idx, value=val)
                if col_idx == 2:  # Severity column — color coded
                    cell.fill = severity_fill(sev)
                    cell.font = severity_font(sev)
                    cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
                    cell.border = thin
                elif col_idx == m_evidence_col:
                    cell.fill = tier_fill(tier)
                    cell.font = tier_font(tier)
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

    c_headers = ["Config Area", "Module", "Severity", "Description", "Action Required", "Navigation Path",
                 "Source Citation", "Evidence"]
    c_widths = {1: 28, 2: 20, 3: 12, 4: 50, 5: 45, 6: 45, 7: 45, 8: 14}
    c_evidence_col = 8
    for col_idx, h in enumerate(c_headers, 1):
        hdr(ws3.cell(row=1, column=col_idx, value=h), fill=blue_fill)
    ws3.row_dimensions[1].height = 28
    set_widths(ws3, c_widths)

    if configs:
        for row_idx, cfg in enumerate(configs, 2):
            sev = cfg.get("severity", "Medium")
            tier = cfg.get("citation_tier", "INFERRED")
            row_fill = white_fill if row_idx % 2 == 0 else pink_fill
            row_data = [
                cfg.get("config_area", ""),
                cfg.get("module", ""),
                sev,
                cfg.get("description", ""),
                cfg.get("action_required", ""),
                cfg.get("navigation_path", ""),
                cfg.get("source_citation", ""),
                tier,
            ]
            for col_idx, val in enumerate(row_data, 1):
                cell = ws3.cell(row=row_idx, column=col_idx, value=val)
                if col_idx == 3:
                    cell.fill = severity_fill(sev)
                    cell.font = severity_font(sev)
                    cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
                    cell.border = thin
                elif col_idx == c_evidence_col:
                    cell.fill = tier_fill(tier)
                    cell.font = tier_font(tier)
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

    i_headers = ["Integration / API", "Module", "Change Type", "Severity", "Description", "Recommended Action",
                 "Source Citation", "Evidence"]
    i_widths = {1: 30, 2: 20, 3: 14, 4: 12, 5: 50, 6: 45, 7: 45, 8: 14}
    i_evidence_col = 8
    for col_idx, h in enumerate(i_headers, 1):
        hdr(ws4.cell(row=1, column=col_idx, value=h), fill=orange_fill)
    ws4.row_dimensions[1].height = 28
    set_widths(ws4, i_widths)

    if integrations:
        for row_idx, intg in enumerate(integrations, 2):
            sev = intg.get("severity", "Medium")
            change_type = intg.get("change_type", "Enhanced")
            ct_color = CHANGE_TYPE_COLORS.get(change_type, "888888")
            tier = intg.get("citation_tier", "INFERRED")
            row_fill = white_fill if row_idx % 2 == 0 else PatternFill("solid", fgColor="FFF3E8")
            row_data = [
                intg.get("integration_name", ""),
                intg.get("module", ""),
                change_type,
                sev,
                intg.get("description", ""),
                intg.get("recommended_action", ""),
                intg.get("source_citation", ""),
                tier,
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
                elif col_idx == i_evidence_col:
                    cell.fill = tier_fill(tier)
                    cell.font = tier_font(tier)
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

    # ════════════════════════════════════════════════════════
    # SHEET 7: AI Capabilities (new — detected agentic features)
    # ════════════════════════════════════════════════════════
    ai_capabilities = analysis.get("ai_capabilities", [])
    ws_ai = wb.create_sheet("🤖 AI Capabilities")
    ws_ai.freeze_panes = "A2"
    ws_ai.sheet_properties.tabColor = "7C3AED"  # purple tab

    ai_headers = ["Agent / Feature", "Module", "Enablement", "Config Required",
                  "Automation Conflict", "Risk Level", "Source Citation", "Evidence", "Detected By"]
    ai_widths = {1: 30, 2: 20, 3: 18, 4: 40, 5: 45, 6: 12, 7: 50, 8: 14, 9: 30}
    ai_evidence_col = 8
    purple_fill = PatternFill("solid", fgColor="7C3AED")
    for col_idx, h in enumerate(ai_headers, 1):
        hdr(ws_ai.cell(row=1, column=col_idx, value=h), fill=purple_fill)
    ws_ai.row_dimensions[1].height = 28
    set_widths(ws_ai, ai_widths)

    if ai_capabilities:
        for row_idx, ai in enumerate(ai_capabilities, 2):
            risk = ai.get("risk_level", "High")
            tier = ai.get("citation_tier", "INFERRED")
            row_fill = PatternFill("solid", fgColor="F5F0FF") if row_idx % 2 == 0 else white_fill
            row_data = [
                ai.get("agent_name", ""),
                ai.get("module", ""),
                ai.get("enablement", "Opt-in Required"),
                ai.get("config_required", ""),
                ai.get("automation_conflict", ""),
                risk,
                ai.get("source_citation", "Inferred — verify against Oracle docs"),
                tier,
                _ai_source_label(ai),
            ]
            for col_idx, val in enumerate(row_data, 1):
                cell = ws_ai.cell(row=row_idx, column=col_idx, value=val)
                if col_idx == 6:
                    cell.fill = severity_fill(risk)
                    cell.font = severity_font(risk)
                    cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
                    cell.border = thin
                elif col_idx == ai_evidence_col:
                    cell.fill = tier_fill(tier)
                    cell.font = tier_font(tier)
                    cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
                    cell.border = thin
                else:
                    dat(cell, fill=row_fill)
            ws_ai.row_dimensions[row_idx].height = 40
    else:
        empty_row(ws_ai, len(ai_headers),
                  analysis.get("ai_detection_note") or "No AI/agentic features detected in this release.")

    # ════════════════════════════════════════════════════════
    # SHEET 8: Opt-In Tracker
    # ════════════════════════════════════════════════════════
    opt_in_tracker = analysis.get("opt_in_tracker", [])
    ws_oi = wb.create_sheet("⚙ Opt-In Tracker")
    ws_oi.freeze_panes = "A2"
    ws_oi.sheet_properties.tabColor = "E8520A"

    oi_headers = ["Feature", "Module", "Opt-In Required", "Business Impact",
                  "Action Required", "Effort", "Upgrade Dependency", "Source Citation", "Evidence"]
    oi_widths = {1: 30, 2: 20, 3: 14, 4: 45, 5: 45, 6: 10, 7: 35, 8: 50, 9: 14}
    oi_evidence_col = 9
    for col_idx, h in enumerate(oi_headers, 1):
        hdr(ws_oi.cell(row=1, column=col_idx, value=h), fill=orange_fill)
    ws_oi.row_dimensions[1].height = 28
    set_widths(ws_oi, oi_widths)

    if opt_in_tracker:
        for row_idx, oi in enumerate(opt_in_tracker, 2):
            row_fill = PatternFill("solid", fgColor="FFF3E8") if row_idx % 2 == 0 else white_fill
            tier = oi.get("citation_tier", "INFERRED")
            row_data = [
                oi.get("feature", ""),
                oi.get("module", ""),
                "✓ Yes" if oi.get("opt_in_required") else "No",
                oi.get("business_impact", ""),
                oi.get("action_required", ""),
                oi.get("effort", "Medium"),
                oi.get("upgrade_dependency", ""),
                oi.get("source_citation", "Inferred — verify against Oracle docs"),
                tier,
            ]
            for col_idx, val in enumerate(row_data, 1):
                cell = ws_oi.cell(row=row_idx, column=col_idx, value=val)
                if col_idx == 3:
                    cell.fill = PatternFill("solid", fgColor="C50034") if val.startswith("✓") else PatternFill("solid", fgColor="1A7A3C")
                    cell.font = Font(bold=True, size=9, color="FFFFFF")
                    cell.alignment = Alignment(horizontal="center", vertical="top")
                    cell.border = thin
                elif col_idx == oi_evidence_col:
                    cell.fill = tier_fill(tier)
                    cell.font = tier_font(tier)
                    cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
                    cell.border = thin
                else:
                    dat(cell, fill=row_fill)
            ws_oi.row_dimensions[row_idx].height = 40
    else:
        empty_row(ws_oi, len(oi_headers), "No opt-in required features detected.")

    # ════════════════════════════════════════════════════════
    # SHEET 9: Redwood Impact
    # ════════════════════════════════════════════════════════
    redwood_impacts = analysis.get("redwood_impacts", [])
    ws_rw = wb.create_sheet("🎨 Redwood Impact")
    ws_rw.freeze_panes = "A2"
    ws_rw.sheet_properties.tabColor = "1E3C78"

    rw_headers = ["Feature", "Module", "UI Change Type", "Navigation Change",
                  "Impacted Roles", "Training Required", "Productivity Impact", "Source Citation", "Evidence"]
    rw_widths = {1: 30, 2: 20, 3: 22, 4: 40, 5: 35, 6: 16, 7: 18, 8: 50, 9: 14}
    rw_evidence_col = 9
    for col_idx, h in enumerate(rw_headers, 1):
        hdr(ws_rw.cell(row=1, column=col_idx, value=h), fill=blue_fill)
    ws_rw.row_dimensions[1].height = 28
    set_widths(ws_rw, rw_widths)

    if redwood_impacts:
        for row_idx, rw in enumerate(redwood_impacts, 2):
            row_fill = blue_alt if row_idx % 2 == 0 else white_fill
            roles = rw.get("impacted_roles", [])
            roles_str = "\n".join(f"• {r}" for r in roles) if isinstance(roles, list) else str(roles)
            training = rw.get("training_required", "Yes")
            prod_impact = rw.get("productivity_impact", "Medium")
            tier = rw.get("citation_tier", "INFERRED")
            row_data = [
                rw.get("feature", ""),
                rw.get("module", ""),
                rw.get("ui_change_type", ""),
                rw.get("navigation_change", ""),
                roles_str,
                training,
                prod_impact,
                rw.get("source_citation", "Inferred — verify against Oracle docs"),
                tier,
            ]
            for col_idx, val in enumerate(row_data, 1):
                cell = ws_rw.cell(row=row_idx, column=col_idx, value=val)
                if col_idx == 6:
                    cell.fill = PatternFill("solid", fgColor="C50034") if training == "Yes" else PatternFill("solid", fgColor="1A7A3C")
                    cell.font = Font(bold=True, size=9, color="FFFFFF")
                    cell.alignment = Alignment(horizontal="center", vertical="top")
                    cell.border = thin
                elif col_idx == 7:
                    color_map = {"High": "C50034", "Medium": "E8520A", "Low": "1A7A3C"}
                    cell.fill = PatternFill("solid", fgColor=color_map.get(prod_impact, "888888"))
                    cell.font = Font(bold=True, size=9, color="FFFFFF")
                    cell.alignment = Alignment(horizontal="center", vertical="top")
                    cell.border = thin
                elif col_idx == rw_evidence_col:
                    cell.fill = tier_fill(tier)
                    cell.font = tier_font(tier)
                    cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
                    cell.border = thin
                else:
                    dat(cell, fill=row_fill)
            ws_rw.row_dimensions[row_idx].height = max(40, len(roles) * 14 + 12)
    else:
        empty_row(ws_rw, len(rw_headers), "No Redwood UI changes detected in this release.")

    # ════════════════════════════════════════════════════════
    # SHEET 10: Coverage Gaps (pillar validation)
    # ════════════════════════════════════════════════════════
    coverage_gaps = analysis.get("coverage_gaps", [])
    ws_cg = wb.create_sheet("📊 Coverage Gaps")
    ws_cg.freeze_panes = "A2"

    cg_headers = ["Pillar", "Status", "Reason", "Recommendation", "Risk Assessment"]
    cg_widths = {1: 18, 2: 16, 3: 45, 4: 50, 5: 30}
    slate_fill = PatternFill("solid", fgColor="374151")
    for col_idx, h in enumerate(cg_headers, 1):
        hdr(ws_cg.cell(row=1, column=col_idx, value=h), fill=slate_fill)
    ws_cg.row_dimensions[1].height = 28
    set_widths(ws_cg, cg_widths)

    if coverage_gaps:
        status_colors = {
            "Not Analyzed": "C50034",
            "Not In Scope": "888888",
            "Covered": "1A7A3C",
        }
        for row_idx, gap in enumerate(coverage_gaps, 2):
            status = gap.get("status", "Not In Scope")
            s_color = status_colors.get(status, "888888")
            row_fill = PatternFill("solid", fgColor="FFF5F5") if status == "Not Analyzed" else PatternFill("solid", fgColor="F9F9F9")
            row_data = [gap.get("pillar", ""), status, gap.get("reason", ""),
                        gap.get("recommendation", ""), gap.get("risk", "")]
            for col_idx, val in enumerate(row_data, 1):
                cell = ws_cg.cell(row=row_idx, column=col_idx, value=val)
                if col_idx == 2:
                    cell.fill = PatternFill("solid", fgColor=s_color)
                    cell.font = Font(bold=True, size=9, color="FFFFFF")
                    cell.alignment = Alignment(horizontal="center", vertical="top")
                    cell.border = thin
                else:
                    dat(cell, fill=row_fill)
            ws_cg.row_dimensions[row_idx].height = 36
    else:
        empty_row(ws_cg, len(cg_headers), "All pillars covered in this analysis. ✓")

    # Update Executive Summary sheet with new stats
    # Add AI/Opt-In/Redwood stats row to Sheet 1
    ai_count = stats.get("ai_capabilities_count", 0)
    opt_count = stats.get("opt_in_required_count", 0)
    rw_count  = stats.get("redwood_changes_count", 0)
    cr_count  = stats.get("critical_count", 0)

    ext_stats = [
        ("Critical Items", cr_count, "8B0000"),
        ("AI Capabilities", ai_count, "7C3AED"),
        ("Opt-In Required", opt_count, ORACLE_ORANGE),
        ("Redwood Changes", rw_count, ORACLE_BLUE),
    ]
    ws1.row_dimensions[12].height = 18
    ws1.row_dimensions[13].height = 38
    for col_idx, (label, value, color) in enumerate(ext_stats, 1):
        fill = PatternFill("solid", fgColor=color)
        lc = ws1.cell(row=12, column=col_idx, value=label)
        lc.fill = fill
        lc.font = Font(bold=True, size=9, color="FFFFFF")
        lc.alignment = Alignment(horizontal="center", vertical="center")
        lc.border = thin
        vc = ws1.cell(row=13, column=col_idx, value=value)
        vc.fill = fill
        vc.font = Font(bold=True, size=22, color="FFFFFF")
        vc.alignment = Alignment(horizontal="center", vertical="center")
        vc.border = thin

    # Key points + "what to do next" (rows 15+ of the Executive Summary): plain
    # sentences read back from the finished result, ordered by what matters most.
    kp_row = 15
    summary_lines = analysis.get("summary_lines") or []
    next_steps = analysis.get("next_steps") or []
    if summary_lines:
        kp_label = ws1.cell(row=kp_row, column=1, value="Key Points")
        kp_label.fill = gray_fill
        kp_label.font = Font(bold=True, size=9)
        kp_label.border = thin
        kp_label.alignment = Alignment(horizontal="left", vertical="top")
        ws1.merge_cells(start_row=kp_row, start_column=2, end_row=kp_row, end_column=7)
        kp_cell = ws1.cell(row=kp_row, column=2, value="\n".join(f"• {line}" for line in summary_lines))
        kp_cell.font = Font(size=9)
        kp_cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        kp_cell.border = thin
        ws1.row_dimensions[kp_row].height = min(300, 16 + 14 * sum(max(1, math.ceil(len(s) / 125)) for s in summary_lines))
        kp_row += 1
    if next_steps:
        ns_label = ws1.cell(row=kp_row, column=1, value="What To Do Next")
        ns_label.fill = gray_fill
        ns_label.font = Font(bold=True, size=9)
        ns_label.border = thin
        ns_label.alignment = Alignment(horizontal="left", vertical="top")
        ws1.merge_cells(start_row=kp_row, start_column=2, end_row=kp_row, end_column=7)
        lines = []
        for step in next_steps:
            owner = f" — {step['owner_role']}" if step.get("owner_role") else ""
            lines.append(f"{step.get('order')}. [{step.get('priority', '')}] {step.get('title', '')}{owner}")
        ns_cell = ws1.cell(row=kp_row, column=2, value="\n".join(lines))
        ns_cell.font = Font(size=9)
        ns_cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        ns_cell.border = thin
        ws1.row_dimensions[kp_row].height = min(300, 16 + 14 * sum(max(1, math.ceil(len(s) / 125)) for s in lines))

    # Usability pass over the data sheets: wrapped-text row heights, header filters,
    # and print setup (landscape, one page wide, header row repeated) — the sheets
    # are 8-9 columns wide and used to print across several pages sideways.
    for ws_ in (ws_bc, ws2, ws3, ws4, ws5, ws6, ws_ai, ws_oi, ws_rw, ws_cg):
        _autosize_rows(ws_)
        _add_filter(ws_, ws_.max_column)
        ws_.print_title_rows = "1:1"
    from openpyxl.worksheet.properties import PageSetupProperties
    for ws_ in wb.worksheets:
        ws_.page_setup.orientation = "landscape"
        ws_.page_setup.fitToWidth = 1
        ws_.page_setup.fitToHeight = 0
        ws_.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)

    # Save
    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"ReleaseImpact_{_file_part(release, '26A')}_{_file_part(module_hint)}_{timestamp}.xlsx"
    filepath = os.path.join(output_dir, filename)
    harden_workbook(wb)  # neutralise any LLM/user text that Excel would parse as a formula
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
            "provider": params.get("provider", ""),
            "model": params.get("model", ""),
            "elapsed_seconds": round(elapsed_seconds, 2),
            "version": "1.0.0",
        },
        # SEC-081: the stats.diagnostics block (hostname, git commit, KB state,
        # LLM call trace with prompt previews) stays server-side.
        "analysis": strip_internal_fields(analysis),
    }

    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    release = params.get("oracle_release", "26A")
    module_hint = params.get("module", "All")
    filename = f"ReleaseImpact_{_file_part(release, '26A')}_{_file_part(module_hint)}_{timestamp}.json"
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
    ai_capabilities = analysis.get("ai_capabilities", [])
    opt_in_tracker = analysis.get("opt_in_tracker", [])
    redwood_impacts = analysis.get("redwood_impacts", [])
    coverage_gaps = analysis.get("coverage_gaps", [])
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
    _kv("Generated By", f"{INFOBEANS} — QAVA")

    exec_summary = analysis.get("executive_summary", "")
    if exec_summary:
        doc.add_paragraph()
        _para(exec_summary, size=9.5)

    # Completeness first: a partial / empty analysis must not read as an all-clear.
    if analysis.get("analysis_status", "complete") != "complete":
        doc.add_paragraph()
        _para(
            ("PARTIAL ANALYSIS — " if analysis.get("analysis_status") == "partial" else "NOT ASSESSED — ")
            + (" ".join(analysis.get("analysis_warnings") or []) or "The analysis did not complete."),
            bold=True, color=RED, size=10,
        )
    summary_lines = analysis.get("summary_lines") or []
    if summary_lines:
        doc.add_paragraph()
        _heading("Key Points", level=3)
        for line in summary_lines:
            _para(f"• {line}", size=9.5, indent=0.15)
    next_steps = analysis.get("next_steps") or []
    if next_steps:
        _heading("What To Do Next", level=3)
        for step in next_steps:
            owner = f" — {step['owner_role']}" if step.get("owner_role") else ""
            _para(f"{step.get('order')}. [{step.get('priority', '')}] {step.get('title', '')}{owner}",
                  size=9.5, indent=0.15)

    # ── Impacted Modules ──
    if modules:
        doc.add_paragraph()
        _heading("Impacted Modules", level=2)
        tbl = doc.add_table(rows=0, cols=5)
        tbl.style = "Table Grid"
        _table_header(tbl, ["Module", "Severity", "Confidence", "Impact Description", "Effort"])
        for mod in modules:
            word_desc = mod.get("impact_description", "")[:300]
            if mod.get("cross_pillar_note"):
                word_desc = f"{word_desc} ⚠ {mod['cross_pillar_note']}"
            _table_row(tbl, [
                mod.get("module_name", ""),
                mod.get("severity", ""),
                _confidence_label(mod.get("impact_confidence", "")),
                word_desc,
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
            source = reg.get("source", "")
            if source:
                _kv("Coverage", "Existing test case" if source == "existing_test_case" else "Coverage gap — new scenario")
            _kv("Rationale", reg.get("rationale", ""))
            _para(reg.get("test_scope", ""), size=9, indent=0.2)
            existing_tcs = reg.get("existing_test_cases", [])
            if existing_tcs:
                for tc in existing_tcs:
                    _para(f"• {tc.get('tc_name', '')} ({tc.get('test_type', '')})", size=8.5, indent=0.35, color=GRAY)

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

    # ── AI Capabilities ── (previously only in Excel/JSON — Word silently
    # dropped this and the next three sections, an inconsistent deliverable
    # from the same job; this closes that gap.)
    if ai_capabilities:
        doc.add_paragraph()
        _heading("AI Capabilities", level=2)
        tbl5 = doc.add_table(rows=0, cols=4)
        tbl5.style = "Table Grid"
        _table_header(tbl5, ["Agent / Feature", "Module", "Enablement", "Risk Level"])
        for ai in ai_capabilities:
            _table_row(tbl5, [
                ai.get("agent_name", ""),
                ai.get("module", ""),
                ai.get("enablement", "Opt-in Required"),
                ai.get("risk_level", "High"),
            ])

    # ── Opt-In Tracker ──
    if opt_in_tracker:
        doc.add_paragraph()
        _heading("Opt-In Tracker", level=2)
        tbl6 = doc.add_table(rows=0, cols=4)
        tbl6.style = "Table Grid"
        _table_header(tbl6, ["Feature", "Module", "Opt-In Required", "Action Required"])
        for oi in opt_in_tracker:
            _table_row(tbl6, [
                oi.get("feature", ""),
                oi.get("module", ""),
                "Yes" if oi.get("opt_in_required") else "No",
                oi.get("action_required", "")[:200],
            ])

    # ── Redwood Impact ──
    if redwood_impacts:
        doc.add_paragraph()
        _heading("Redwood UI Impact", level=2)
        tbl7 = doc.add_table(rows=0, cols=4)
        tbl7.style = "Table Grid"
        _table_header(tbl7, ["Feature", "Module", "UI Change Type", "Training Required"])
        for rw in redwood_impacts:
            _table_row(tbl7, [
                rw.get("feature", ""),
                rw.get("module", ""),
                rw.get("ui_change_type", ""),
                rw.get("training_required", "Yes"),
            ])

    # ── Coverage Gaps ──
    if coverage_gaps:
        doc.add_paragraph()
        _heading("Coverage Gaps", level=2)
        tbl8 = doc.add_table(rows=0, cols=3)
        tbl8.style = "Table Grid"
        _table_header(tbl8, ["Pillar", "Status", "Reason"])
        for gap in coverage_gaps:
            _table_row(tbl8, [
                gap.get("pillar", ""),
                gap.get("status", ""),
                gap.get("reason", "")[:200],
            ])

    # ── Footer ──
    doc.add_paragraph()
    footer_p = doc.add_paragraph()
    footer_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer_p.paragraph_format.space_before = Pt(20)
    r = footer_p.add_run(f"Generated by {INFOBEANS} | QAVA | {_today_str()}")
    r.italic = True
    r.font.size = Pt(8)
    r.font.color.rgb = GRAY

    # ── Save ──
    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"ReleaseImpact_{_file_part(release, '26A')}_{_file_part(module_hint)}_{timestamp}.docx"
    filepath = os.path.join(output_dir, filename)
    doc.save(filepath)
    return filepath
