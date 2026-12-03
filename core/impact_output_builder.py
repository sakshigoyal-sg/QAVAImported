"""
Impact Output Builder — Generates Excel and JSON reports for Release Impact Analysis.
6-sheet Excel workbook with Oracle branding.
"""

import json
import math
import os
import re
from datetime import datetime
from typing import Any, Optional

# Reuse color constants from output_builder
from .output_builder import (
    ORACLE_RED, ORACLE_BLUE, ORACLE_ORANGE, ORACLE_LIGHT_GRAY,
    ORACLE_PINK_ALT, ORACLE_BLUE_ALT, INFOBEANS,
    _today_str, _now_iso,
)
from .excel_safety import harden_workbook
from .excel_styles import (
    set_col_widths, solid, style_badge, style_banner, style_data, style_label, thin_border,
    write_empty_row, write_header_row, write_stat_tile, write_styled_rows,
)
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


# Citation trust tier — set on findings by core/impact_analyzer.py's
# _ground_citations_from_kb (VERIFIED/SUPPORTED, real KB match) and
# _enforce_source_citations (INFERRED, no match — LLM guess only).
# Older entries predating this field render as INFERRED, which is the
# correct default: unmatched-until-proven-otherwise, not an error state.
_TIER_COLORS = {
    "VERIFIED":  ("1A7A3C", "FFFFFF"),  # green — same-module, high-confidence KB match
    "SUPPORTED": ("E8520A", "FFFFFF"),  # amber — weaker or cross-module KB match
    "INFERRED":  ("888888", "FFFFFF"),  # grey — no KB match, verify manually
}
_INFERRED_CITATION = "Inferred — verify against Oracle docs"
_SHEET_HEADER_COLORS = {  # header fill colours of the sheets that do not use a brand constant
    "dark_red": "8B0000", "green": "1A7A3C", "purple": "7C3AED", "slate": "374151",
}


# ── Per-column style overrides ───────────────────────────────────────────────

def _sev_override(sev: str):
    """Override that colours a cell by severity (grey for an unknown value)."""
    fill, font = SEVERITY_COLORS.get(sev, ("CCCCCC", "000000"))
    return lambda cell: style_badge(cell, fill, font)


def _tier_override(tier: str):
    """Override that colours an Evidence cell by citation tier (INFERRED when unknown)."""
    fill, font = _TIER_COLORS.get(tier, _TIER_COLORS["INFERRED"])
    return lambda cell: style_badge(cell, fill, font)


def _badge_override(color: str, wrap: bool = True):
    """Override that paints a white-on-`color` badge."""
    return lambda cell: style_badge(cell, color, wrap=wrap)


def _add_table_sheet(wb, title: str, headers: list, widths: dict, header_color: str, entries: list,
                     empty_message: str = "No items identified for this release.",
                     tab_color: Optional[str] = None):
    """Create a data sheet: frozen header row, header, body rows or the 'no data' row."""
    ws = wb.create_sheet(title)
    ws.freeze_panes = "A2"
    if tab_color:
        ws.sheet_properties.tabColor = tab_color
    write_header_row(ws, headers, solid(header_color), widths)
    if entries:
        write_styled_rows(ws, entries)
    else:
        write_empty_row(ws, len(headers), empty_message)
    return ws


# ── Executive Summary sheet ──────────────────────────────────────────────────

def _analysis_completeness(analysis: dict) -> tuple:
    """(analysis_status, analysis_complete) as the report banners need them."""
    status = analysis.get("analysis_status", "complete")
    return status, analysis.get("analysis_complete", True) is not False and status == "complete"


def _write_summary_banners(ws, analysis: dict, params: dict) -> None:
    """Rows 1-5: title, subtitle, validation flag, overall risk, completeness warning."""
    from openpyxl.styles import Alignment, Font
    release = params.get("oracle_release", "26A")
    ws.merge_cells("A1:G1")
    c = ws["A1"]
    c.value = f"ORACLE FUSION CLOUD {release} — RELEASE IMPACT ANALYSIS"
    style_banner(c, ORACLE_RED, 14)
    ws.row_dimensions[1].height = 32

    ws.merge_cells("A2:G2")
    c = ws["A2"]
    c.value = f"Module Focus: {params.get('module', 'All')}  |  Analysis Date: {_today_str()}  |  {INFOBEANS}"
    c.font = Font(size=10, color=ORACLE_BLUE)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    # AI output validation banner — row 3 is otherwise blank whitespace between
    # the subtitle and the risk banner, so this never displaces existing rows.
    # Only rendered when validate_impact_output() (validation/validator.py,
    # only active with ENABLE_AI_VALIDATION=true) flagged this specific result.
    validation_summary = analysis.get("validation_summary") or {}
    if validation_summary and not validation_summary.get("valid", True):
        ws.merge_cells("A3:G3")
        vcell = ws["A3"]
        errs = "; ".join(validation_summary.get("errors", [])) or "See job logs for details"
        vcell.value = (
            f"⚠ AI OUTPUT VALIDATION FLAGGED THIS REPORT — "
            f"Confidence {validation_summary.get('confidence', 0):.2f}. Review before acting: {errs}"
        )
        style_banner(vcell, "C50034", 10, wrap=True)
        ws.row_dimensions[3].height = 26

    overall_risk = analysis.get("overall_risk", "Medium")
    ws.merge_cells("A4:G4")
    risk_cell = ws["A4"]
    risk_cell.value = f"OVERALL RISK LEVEL: {overall_risk.upper()}"
    style_banner(risk_cell, SEVERITY_COLORS.get(overall_risk, ("CCCCCC", "000000"))[0], 16)
    ws.row_dimensions[4].height = 36

    # Analysis-completeness banner (row 5 is otherwise blank). A partial or
    # empty analysis must never read as an all-clear: when passes failed or the
    # model returned nothing, say so in red directly under the risk level.
    analysis_status, analysis_complete = _analysis_completeness(analysis)
    if not analysis_complete:
        ws.merge_cells("A5:G5")
        pc = ws["A5"]
        warnings_text = " ".join(analysis.get("analysis_warnings") or [])
        pc.value = (
            ("⚠ PARTIAL ANALYSIS — " if analysis_status == "partial" else "⚠ NOT ASSESSED — ")
            + (warnings_text or "The analysis did not complete; do not treat missing findings as 'not impacted'.")
        )
        style_banner(pc, "B45309", 10, wrap=True)
        ws.row_dimensions[5].height = 44


def _write_summary_stat_cards(ws, analysis: dict) -> None:
    """Rows 6-7 (core counts) and 12-13 (critical / AI / opt-in / Redwood counts)."""
    stats = analysis.get("stats", {})
    modules = analysis.get("impacted_modules", [])
    regression = analysis.get("regression_test_areas", [])
    actions = analysis.get("recommended_actions", [])
    core_stats = [
        ("Impacted Modules",    stats.get("total_impacted_modules", len(modules)),    ORACLE_RED),
        ("High Severity",       stats.get("high_severity_count", 0),                  "C50034"),
        ("Breaking Changes",    stats.get("breaking_changes", 0),                     "8B0000"),
        ("Regression Areas",    stats.get("total_regression_areas", len(regression)), ORACLE_BLUE),
        ("Actions Required",    stats.get("total_actions", len(actions)),             "1A7A3C"),
        ("Deprecated Items",    stats.get("deprecated_items", 0),                     ORACLE_ORANGE),
    ]
    ws.row_dimensions[6].height = 18
    ws.row_dimensions[7].height = 38
    for col_idx, (label, value, color) in enumerate(core_stats, 1):
        write_stat_tile(ws, col_idx, 6, label, value, solid(color), 22)

    ext_stats = [
        ("Critical Items", stats.get("critical_count", 0), "8B0000"),
        ("AI Capabilities", stats.get("ai_capabilities_count", 0), "7C3AED"),
        ("Opt-In Required", stats.get("opt_in_required_count", 0), ORACLE_ORANGE),
        ("Redwood Changes", stats.get("redwood_changes_count", 0), ORACLE_BLUE),
    ]
    ws.row_dimensions[12].height = 18
    ws.row_dimensions[13].height = 38
    for col_idx, (label, value, color) in enumerate(ext_stats, 1):
        write_stat_tile(ws, col_idx, 12, label, value, solid(color), 22)


def _write_summary_text_rows(ws, analysis: dict) -> None:
    """Rows 9-10: the executive summary and the document summary."""
    from openpyxl.styles import Alignment, Font
    gray_fill = solid(ORACLE_LIGHT_GRAY)
    for row, label, key, wrap_label, height in (
        (9, "Executive Summary", "executive_summary", True, 80),
        (10, "Document Summary", "document_summary", None, 50),
    ):
        style_label(ws.cell(row=row, column=1, value=label), gray_fill, wrap=wrap_label)
        ws.merge_cells(f"B{row}:G{row}")
        cell = ws.cell(row=row, column=2, value=analysis.get(key, ""))
        cell.font = Font(size=9)
        cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        cell.border = thin_border()
        ws.row_dimensions[row].height = height


def _write_summary_list_row(ws, row: int, label: str, lines: list) -> None:
    """One 'Key Points' / 'What To Do Next' row: grey label, merged B:G text of `lines`."""
    from openpyxl.styles import Alignment, Font
    style_label(ws.cell(row=row, column=1, value=label), solid(ORACLE_LIGHT_GRAY), wrap=None)
    ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=7)
    cell = ws.cell(row=row, column=2, value="\n".join(lines))
    cell.font = Font(size=9)
    cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
    cell.border = thin_border()


def _write_summary_key_points(ws, analysis: dict) -> None:
    """Rows 15+: plain sentences read back from the finished result, ordered by what matters most."""
    kp_row = 15
    summary_lines = analysis.get("summary_lines") or []
    next_steps = analysis.get("next_steps") or []
    if summary_lines:
        point_lines = [f"• {line}" for line in summary_lines]
        _write_summary_list_row(ws, kp_row, "Key Points", point_lines)
        ws.row_dimensions[kp_row].height = min(
            300, 16 + 14 * sum(max(1, math.ceil(len(s) / 125)) for s in summary_lines))
        kp_row += 1
    if next_steps:
        lines = []
        for step in next_steps:
            owner = f" — {step['owner_role']}" if step.get("owner_role") else ""
            lines.append(f"{step.get('order')}. [{step.get('priority', '')}] {step.get('title', '')}{owner}")
        _write_summary_list_row(ws, kp_row, "What To Do Next", lines)
        ws.row_dimensions[kp_row].height = min(
            300, 16 + 14 * sum(max(1, math.ceil(len(s) / 125)) for s in lines))


def _build_summary_sheet(ws, analysis: dict, params: dict) -> None:
    """Executive Summary sheet: banners, stat tiles, summaries, key points, next steps."""
    ws.title = "Executive Summary"
    _write_summary_banners(ws, analysis, params)
    _write_summary_stat_cards(ws, analysis)
    _write_summary_text_rows(ws, analysis)
    set_col_widths(ws, {1: 22, 2: 30, 3: 18, 4: 18, 5: 18, 6: 18, 7: 18})
    _write_summary_key_points(ws, analysis)


# ── Data sheets ──────────────────────────────────────────────────────────────

def _breaking_change_rows(analysis: dict) -> list:
    """Breaking/removed/deprecated integrations plus High-severity modules and configurations."""
    rows = []
    for intg in analysis.get("impacted_integrations", []):
        ct = intg.get("change_type", "")
        if ct in ("Breaking", "Removed", "Deprecated"):
            rows.append({
                "category": "Integration / API",
                "item": intg.get("integration_name", ""),
                "change_type": ct,
                "severity": intg.get("severity", "High"),
                "description": intg.get("description", ""),
                "action": intg.get("recommended_action", ""),
            })
    for mod in analysis.get("impacted_modules", []):
        if mod.get("severity") == "High":
            rows.append({
                "category": "Module",
                "item": mod.get("module_name", ""),
                "change_type": "High Impact",
                "severity": "High",
                "description": mod.get("impact_description", ""),
                "action": "; ".join(mod.get("key_changes", []))[:300],
            })
    for cfg in analysis.get("impacted_configurations", []):
        if cfg.get("severity") == "High":
            rows.append({
                "category": "Configuration",
                "item": cfg.get("config_area", ""),
                "change_type": "Mandatory",
                "severity": "High",
                "description": cfg.get("description", ""),
                "action": cfg.get("action_required", ""),
            })
    return rows


def _build_breaking_changes_sheet(wb, analysis: dict, analysis_complete: bool) -> Any:
    """Consolidated high-visibility tab of everything breaking, removed, deprecated or High."""
    from openpyxl.styles import Font
    pink_row = solid("FFF5F5")
    entries = []
    for row_idx, bc in enumerate(_breaking_change_rows(analysis), 2):
        ct, sev = bc["change_type"], bc["severity"]
        values = [bc["category"], bc["item"], ct, sev, bc["description"], bc["action"]]
        overrides = {3: _badge_override(CHANGE_TYPE_COLORS.get(ct, "C50034")), 4: _sev_override(sev)}
        entries.append((row_idx, values, pink_row, 45, overrides))
    # A tick only when the analysis actually completed — after a partial /
    # empty analysis "none identified" is not evidence of none.
    empty_message = ("No breaking changes identified for this release. ✓" if analysis_complete
                     else "None identified in the analysed content — analysis was incomplete (see Executive Summary).")
    ws = _add_table_sheet(
        wb, "⚠ Breaking Changes",
        ["Category", "Item / Module", "Change Type", "Severity", "Description", "Immediate Action Required"],
        {1: 18, 2: 28, 3: 14, 4: 12, 5: 55, 6: 50}, _SHEET_HEADER_COLORS["dark_red"], entries,
        empty_message, tab_color="C50034")
    if not entries:
        ws.cell(row=2, column=1).font = Font(italic=True, size=9, color="1A7A3C" if analysis_complete else "B45309")
    return ws


def _module_columns(analysis: dict) -> tuple:
    """(headers, widths, has_client_context, has_confidence, evidence_col) for the modules sheet."""
    modules = analysis.get("impacted_modules", [])
    has_client_context = bool((analysis.get("client_context") or {}).get("active_modules"))
    # Additive column, present only when at least one finding carries it —
    # old entries/jobs from before this field existed render unchanged (same
    # discipline as every other conditional column in this codebase).
    has_confidence = any(mod.get("impact_confidence") for mod in modules)
    headers = ["Module Name", "Severity", "Impact Description", "Affected Features", "Effort", "Navigation Path"]
    widths = {1: 22, 2: 12, 3: 50, 4: 40, 5: 12, 6: 45}
    next_col = 7
    if has_client_context:
        headers.append("Client Relevant")
        widths[next_col] = 16
        next_col += 1
    if has_confidence:
        headers.append("Impact Confidence")
        widths[next_col] = 20
        next_col += 1
    headers += ["Source Citation", "Evidence"]
    widths[next_col] = 45
    widths[next_col + 1] = 14
    return headers, widths, has_client_context, has_confidence, next_col + 1


def _build_modules_sheet(wb, analysis: dict) -> Any:
    """Impacted Modules sheet; Client Relevant / Impact Confidence columns appear only with data."""
    headers, widths, has_client_context, has_confidence, evidence_col = _module_columns(analysis)
    entries = []
    for row_idx, mod in enumerate(analysis.get("impacted_modules", []), 2):
        sev = mod.get("severity", "Medium")
        features = "\n".join(f"• {f}" for f in mod.get("affected_features", []))
        impact_desc = mod.get("impact_description", "")
        if mod.get("cross_pillar_note"):
            impact_desc = f"{impact_desc}\n\n⚠ {mod['cross_pillar_note']}"
        tier = mod.get("citation_tier", "INFERRED")
        values = [mod.get("module_name", ""), sev, impact_desc, features,
                  mod.get("effort_estimate", ""), mod.get("navigation_path", "")]
        if has_client_context:
            values.append("✅ Yes" if mod.get("client_relevant") else "— No")
        if has_confidence:
            values.append(_confidence_label(mod.get("impact_confidence", "")))
        values += [mod.get("source_citation", ""), tier]
        fill = solid("FFFFFF") if row_idx % 2 == 0 else solid(ORACLE_BLUE_ALT)
        height = max(40, len(features.split("\n")) * 14)
        entries.append((row_idx, values, fill, height, {2: _sev_override(sev), evidence_col: _tier_override(tier)}))
    return _add_table_sheet(wb, "Impacted Modules", headers, widths, ORACLE_RED, entries)


def _build_configurations_sheet(wb, analysis: dict) -> Any:
    """Configurations sheet."""
    entries = []
    for row_idx, cfg in enumerate(analysis.get("impacted_configurations", []), 2):
        sev = cfg.get("severity", "Medium")
        tier = cfg.get("citation_tier", "INFERRED")
        values = [cfg.get("config_area", ""), cfg.get("module", ""), sev, cfg.get("description", ""),
                  cfg.get("action_required", ""), cfg.get("navigation_path", ""),
                  cfg.get("source_citation", ""), tier]
        fill = solid("FFFFFF") if row_idx % 2 == 0 else solid(ORACLE_PINK_ALT)
        entries.append((row_idx, values, fill, 40, {3: _sev_override(sev), 8: _tier_override(tier)}))
    return _add_table_sheet(
        wb, "Configurations",
        ["Config Area", "Module", "Severity", "Description", "Action Required", "Navigation Path",
         "Source Citation", "Evidence"],
        {1: 28, 2: 20, 3: 12, 4: 50, 5: 45, 6: 45, 7: 45, 8: 14}, ORACLE_BLUE, entries)


def _build_integrations_sheet(wb, analysis: dict) -> Any:
    """Integrations sheet."""
    entries = []
    for row_idx, intg in enumerate(analysis.get("impacted_integrations", []), 2):
        sev = intg.get("severity", "Medium")
        change_type = intg.get("change_type", "Enhanced")
        tier = intg.get("citation_tier", "INFERRED")
        values = [intg.get("integration_name", ""), intg.get("module", ""), change_type, sev,
                  intg.get("description", ""), intg.get("recommended_action", ""),
                  intg.get("source_citation", ""), tier]
        fill = solid("FFFFFF") if row_idx % 2 == 0 else solid("FFF3E8")
        overrides = {3: _badge_override(CHANGE_TYPE_COLORS.get(change_type, "888888")),
                     4: _sev_override(sev), 8: _tier_override(tier)}
        entries.append((row_idx, values, fill, 40, overrides))
    return _add_table_sheet(
        wb, "Integrations",
        ["Integration / API", "Module", "Change Type", "Severity", "Description", "Recommended Action",
         "Source Citation", "Evidence"],
        {1: 30, 2: 20, 3: 14, 4: 12, 5: 50, 6: 45, 7: 45, 8: 14}, ORACLE_ORANGE, entries)


def _build_regression_sheet(wb, analysis: dict) -> Any:
    """Regression Test Plan sheet."""
    entries = []
    for row_idx, reg in enumerate(analysis.get("regression_test_areas", []), 2):
        priority = reg.get("priority", "P2")
        values = [reg.get("area", ""), reg.get("module", ""), priority, reg.get("test_scope", ""),
                  reg.get("rationale", ""), reg.get("estimated_cycles", 1), "Not Started"]
        fill = solid("FFFFFF") if row_idx % 2 == 0 else solid("EDF7F0")
        entries.append((row_idx, values, fill, 45,
                        {3: _badge_override(PRIORITY_COLORS.get(priority, "888888"), wrap=False)}))
    return _add_table_sheet(
        wb, "Regression Test Plan",
        ["Test Area", "Module", "Priority", "Test Scope", "Rationale", "Est. Cycles", "Status"],
        {1: 35, 2: 20, 3: 10, 4: 55, 5: 45, 6: 12, 7: 16}, _SHEET_HEADER_COLORS["green"], entries)


def _build_action_plan_sheet(wb, analysis: dict) -> Any:
    """Action Plan sheet."""
    entries = []
    for row_idx, act in enumerate(analysis.get("recommended_actions", []), 2):
        priority = act.get("priority", "Short-Term")
        pre_go_live = "✓ Yes" if act.get("due_before_go_live", False) else "No"
        values = [act.get("action_id", ""), act.get("title", ""), priority, act.get("category", ""),
                  act.get("description", ""), act.get("owner_role", ""), act.get("effort", ""),
                  pre_go_live, "Open"]
        fill = solid("FFFFFF") if row_idx % 2 == 0 else solid("F5F0FF")
        go_live_fill = solid("E8F5EE") if pre_go_live.startswith("✓") else fill
        overrides = {3: _badge_override(PRIORITY_COLORS.get(priority, "888888"), wrap=False),
                     8: lambda cell, f=go_live_fill: style_data(cell, fill=f)}
        entries.append((row_idx, values, fill, 45, overrides))
    return _add_table_sheet(
        wb, "Action Plan",
        ["Action ID", "Title", "Priority", "Category", "Description", "Owner Role", "Effort",
         "Pre-Go-Live", "Status"],
        {1: 12, 2: 35, 3: 14, 4: 16, 5: 55, 6: 25, 7: 12, 8: 12, 9: 16},
        _SHEET_HEADER_COLORS["purple"], entries)


def _build_ai_sheet(wb, analysis: dict) -> Any:
    """AI Capabilities sheet (detected agentic features)."""
    entries = []
    for row_idx, ai in enumerate(analysis.get("ai_capabilities", []), 2):
        risk = ai.get("risk_level", "High")
        tier = ai.get("citation_tier", "INFERRED")
        values = [ai.get("agent_name", ""), ai.get("module", ""), ai.get("enablement", "Opt-in Required"),
                  ai.get("config_required", ""), ai.get("automation_conflict", ""), risk,
                  ai.get("source_citation", _INFERRED_CITATION), tier, _ai_source_label(ai)]
        fill = solid("F5F0FF") if row_idx % 2 == 0 else solid("FFFFFF")
        entries.append((row_idx, values, fill, 40, {6: _sev_override(risk), 8: _tier_override(tier)}))
    return _add_table_sheet(
        wb, "🤖 AI Capabilities",
        ["Agent / Feature", "Module", "Enablement", "Config Required", "Automation Conflict", "Risk Level",
         "Source Citation", "Evidence", "Detected By"],
        {1: 30, 2: 20, 3: 18, 4: 40, 5: 45, 6: 12, 7: 50, 8: 14, 9: 30},
        _SHEET_HEADER_COLORS["purple"], entries,
        analysis.get("ai_detection_note") or "No AI/agentic features detected in this release.",
        tab_color="7C3AED")


def _build_opt_in_sheet(wb, analysis: dict) -> Any:
    """Opt-In Tracker sheet."""
    entries = []
    for row_idx, oi in enumerate(analysis.get("opt_in_tracker", []), 2):
        tier = oi.get("citation_tier", "INFERRED")
        required = "✓ Yes" if oi.get("opt_in_required") else "No"
        values = [oi.get("feature", ""), oi.get("module", ""), required, oi.get("business_impact", ""),
                  oi.get("action_required", ""), oi.get("effort", "Medium"), oi.get("upgrade_dependency", ""),
                  oi.get("source_citation", _INFERRED_CITATION), tier]
        fill = solid("FFF3E8") if row_idx % 2 == 0 else solid("FFFFFF")
        required_color = "C50034" if required.startswith("✓") else "1A7A3C"
        entries.append((row_idx, values, fill, 40,
                        {3: _badge_override(required_color, wrap=False), 9: _tier_override(tier)}))
    return _add_table_sheet(
        wb, "⚙ Opt-In Tracker",
        ["Feature", "Module", "Opt-In Required", "Business Impact", "Action Required", "Effort",
         "Upgrade Dependency", "Source Citation", "Evidence"],
        {1: 30, 2: 20, 3: 14, 4: 45, 5: 45, 6: 10, 7: 35, 8: 50, 9: 14}, ORACLE_ORANGE, entries,
        "No opt-in required features detected.", tab_color="E8520A")


def _build_redwood_sheet(wb, analysis: dict) -> Any:
    """Redwood Impact sheet."""
    productivity_colors = {"High": "C50034", "Medium": "E8520A", "Low": "1A7A3C"}
    entries = []
    for row_idx, rw in enumerate(analysis.get("redwood_impacts", []), 2):
        roles = rw.get("impacted_roles", [])
        roles_str = "\n".join(f"• {r}" for r in roles) if isinstance(roles, list) else str(roles)
        training = rw.get("training_required", "Yes")
        prod_impact = rw.get("productivity_impact", "Medium")
        tier = rw.get("citation_tier", "INFERRED")
        values = [rw.get("feature", ""), rw.get("module", ""), rw.get("ui_change_type", ""),
                  rw.get("navigation_change", ""), roles_str, training, prod_impact,
                  rw.get("source_citation", _INFERRED_CITATION), tier]
        fill = solid(ORACLE_BLUE_ALT) if row_idx % 2 == 0 else solid("FFFFFF")
        overrides = {
            6: _badge_override("C50034" if training == "Yes" else "1A7A3C", wrap=False),
            7: _badge_override(productivity_colors.get(prod_impact, "888888"), wrap=False),
            9: _tier_override(tier),
        }
        entries.append((row_idx, values, fill, max(40, len(roles) * 14 + 12), overrides))
    return _add_table_sheet(
        wb, "🎨 Redwood Impact",
        ["Feature", "Module", "UI Change Type", "Navigation Change", "Impacted Roles", "Training Required",
         "Productivity Impact", "Source Citation", "Evidence"],
        {1: 30, 2: 20, 3: 22, 4: 40, 5: 35, 6: 16, 7: 18, 8: 50, 9: 14}, ORACLE_BLUE, entries,
        "No Redwood UI changes detected in this release.", tab_color="1E3C78")


def _build_coverage_gaps_sheet(wb, analysis: dict) -> Any:
    """Coverage Gaps sheet (pillar validation)."""
    status_colors = {"Not Analyzed": "C50034", "Not In Scope": "888888", "Covered": "1A7A3C"}
    entries = []
    for row_idx, gap in enumerate(analysis.get("coverage_gaps", []), 2):
        status = gap.get("status", "Not In Scope")
        values = [gap.get("pillar", ""), status, gap.get("reason", ""), gap.get("recommendation", ""),
                  gap.get("risk", "")]
        fill = solid("FFF5F5") if status == "Not Analyzed" else solid("F9F9F9")
        entries.append((row_idx, values, fill, 36,
                        {2: _badge_override(status_colors.get(status, "888888"), wrap=False)}))
    return _add_table_sheet(
        wb, "📊 Coverage Gaps", ["Pillar", "Status", "Reason", "Recommendation", "Risk Assessment"],
        {1: 18, 2: 16, 3: 45, 4: 50, 5: 30}, _SHEET_HEADER_COLORS["slate"], entries,
        "All pillars covered in this analysis. ✓")


def _finish_workbook(wb, data_sheets: tuple) -> None:
    """Usability pass: wrapped-text row heights, header filters and print setup (landscape,
    one page wide, header row repeated) — the sheets are 8-9 columns wide and used to print
    across several pages sideways."""
    from openpyxl.worksheet.properties import PageSetupProperties
    for ws_ in data_sheets:
        _autosize_rows(ws_)
        _add_filter(ws_, ws_.max_column)
        ws_.print_title_rows = "1:1"
    for ws_ in wb.worksheets:
        ws_.page_setup.orientation = "landscape"
        ws_.page_setup.fitToWidth = 1
        ws_.page_setup.fitToHeight = 0
        ws_.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)


def build_impact_excel(analysis: dict, params: dict, job_id: str, output_dir: str) -> str:
    """Build 6-sheet Impact Analysis Excel workbook. Returns file path."""
    from openpyxl import Workbook

    wb = Workbook()
    _build_summary_sheet(wb.active, analysis, params)
    _, analysis_complete = _analysis_completeness(analysis)
    data_sheets = (
        _build_breaking_changes_sheet(wb, analysis, analysis_complete),
        _build_modules_sheet(wb, analysis),
        _build_configurations_sheet(wb, analysis),
        _build_integrations_sheet(wb, analysis),
        _build_regression_sheet(wb, analysis),
        _build_action_plan_sheet(wb, analysis),
        _build_ai_sheet(wb, analysis),
        _build_opt_in_sheet(wb, analysis),
        _build_redwood_sheet(wb, analysis),
        _build_coverage_gaps_sheet(wb, analysis),
    )
    _finish_workbook(wb, data_sheets)

    # Save
    release = params.get("oracle_release", "26A")
    module_hint = params.get("module", "All")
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
