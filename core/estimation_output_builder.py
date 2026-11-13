"""
Estimation Output Builder — Excel workbook for Oracle Fusion Test Estimation.
Follows the same openpyxl pattern as core/output_builder.py and core/impact_output_builder.py.

Every minute, percentage and multiplier a note in this workbook states is read from
the result's ``assumptions`` block (written by core.estimation_engine from the same
constants the calculation used), so the notes cannot drift from, or contradict, the
figures beside them. A result produced by an older engine without that block falls
back to the engine's current constants.
"""
import uuid
from pathlib import Path
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

from core import estimation_engine as _eng
from core.excel_safety import harden_workbook
from core.export_helpers import apply_print_setup, clean_cell, est_row_height


# ─── Style Helpers ────────────────────────────────────────────────────────────

def _thin_border():
    s = Side(style="thin", color="CCCCCC")
    return Border(left=s, right=s, top=s, bottom=s)


def _hdr_font():  return Font(name="Calibri", bold=True, color="FFFFFF", size=11)
def _body_font(): return Font(name="Calibri", size=10)
def _title_font():return Font(name="Calibri", bold=True, size=12, color="1F2937")
def _wrap():      return Alignment(wrap_text=True, vertical="top")
def _center():    return Alignment(horizontal="center", vertical="center", wrap_text=True)

HDR_FILL   = PatternFill("solid", fgColor="C50034")   # InfoBeans red
ALT_FILL   = PatternFill("solid", fgColor="FFF0F2")   # light red tint
WHITE_FILL = PatternFill("solid", fgColor="FFFFFF")
BLUE_FILL  = PatternFill("solid", fgColor="1E3C78")   # InfoBeans dark blue
GREY_FILL  = PatternFill("solid", fgColor="F3F4F6")
TOTAL_FILL = PatternFill("solid", fgColor="FFF0F2")


def _write_header_row(ws, headers: list, widths: list, row: int = 1):
    for c, (h, w) in enumerate(zip(headers, widths), 1):
        cell = ws.cell(row=row, column=c, value=h)
        cell.font      = _hdr_font()
        cell.fill      = HDR_FILL
        cell.border    = _thin_border()
        cell.alignment = _center()
        ws.column_dimensions[cell.column_letter].width = w


def _write_row(ws, row_idx: int, values: list, alt: bool = False, widths: list = None):
    fill = ALT_FILL if alt else WHITE_FILL
    for c, val in enumerate(values, 1):
        cell = ws.cell(row=row_idx, column=c, value=clean_cell(val))
        cell.font      = _body_font()
        cell.fill      = fill
        cell.border    = _thin_border()
        cell.alignment = _wrap()
    if widths:
        # Excel does not auto-fit a row whose height was set, so size it for the notes column.
        ws.row_dimensions[row_idx].height = est_row_height(values, widths, font_pt=10)


def _section_label(ws, row: int, text: str, ncols: int):
    cell = ws.cell(row=row, column=1, value=text)
    cell.font      = Font(name="Calibri", bold=True, size=10, color="FFFFFF")
    cell.fill      = BLUE_FILL
    cell.alignment = Alignment(horizontal="left", vertical="center")
    cell.border    = _thin_border()
    ws.row_dimensions[row].height = 18
    for c in range(2, ncols + 1):
        cell = ws.cell(row=row, column=c)
        cell.fill   = BLUE_FILL
        cell.border = _thin_border()


# ─── Assumption text (derived, never retyped) ────────────────────────────────

def _num(x) -> str:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return str(x)
    return str(int(f)) if f == int(f) else f"{f:g}"


def _pct(x) -> str:
    try:
        return f"{float(x) * 100:g}%"
    except (TypeError, ValueError):
        return str(x)


def _assumptions(result: dict) -> dict:
    """The assumptions the figures were computed with (see module docstring)."""
    given = result.get("assumptions")
    if isinstance(given, dict) and given:
        return given
    inputs = result.get("inputs") or {}
    cov = inputs.get("coverage") if inputs.get("coverage") in _eng.COVERAGE_MULTIPLIERS else "full"
    exp = inputs.get("team_experience") if inputs.get("team_experience") in _eng.EXPERIENCE_MULTIPLIERS else "experienced"
    sme = inputs.get("sme_availability") if inputs.get("sme_availability") in _eng.SME_MULTIPLIERS else "good"
    return _eng.assumptions_used(bool(inputs.get("ai_assisted", True)), cov, exp, sme)


def _exp_note(a: dict) -> str:
    m = a.get("experience_multiplier", 1.0)
    return "" if float(m) == 1.0 else f" Scaled by the team-experience factor {_num(m)}."


# ─── Sheet 1: Summary Dashboard ───────────────────────────────────────────────

def _build_summary_sheet(ws, result: dict):
    ws.title = "Summary"
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 44

    combined = result.get("combined") or {}
    inputs   = result.get("inputs") or {}
    a        = _assumptions(result)
    phases   = list(inputs.get("phases") or combined.get("phases") or [])
    row = 1

    # Title
    title = ws.cell(row=row, column=1, value="Oracle Fusion Test Effort Estimation")
    title.font      = Font(name="Calibri", bold=True, size=14, color="C50034")
    title.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[row].height = 24
    row += 1

    sub = ws.cell(row=row, column=1, value=f"Generated: {datetime.now().strftime('%d %b %Y %H:%M')}")
    sub.font = Font(name="Calibri", size=10, color="6B7280")
    row += 2

    def kv(label, value):
        nonlocal row
        la = ws.cell(row=row, column=1, value=clean_cell(label))
        va = ws.cell(row=row, column=2, value=clean_cell(value))
        la.font  = Font(name="Calibri", bold=True, size=10)
        va.font  = Font(name="Calibri", size=10)
        la.fill  = GREY_FILL
        la.border = _thin_border()
        va.border = _thin_border()
        la.alignment = Alignment(vertical="top", wrap_text=True)
        va.alignment = Alignment(vertical="top", wrap_text=True, horizontal="left")
        ws.row_dimensions[row].height = est_row_height([label, value], [34, 44], font_pt=10, min_height=16)
        row += 1

    coverage = str(inputs.get("coverage", "full"))
    _section_label(ws, row, "ENGAGEMENT PARAMETERS", 2);  row += 1
    kv("Phases in scope",      ", ".join(p.upper() for p in phases) or "—")
    if combined.get("script_count_mode") == "manual":
        kv("SIT script count", f"Manual override: {combined.get('manual_script_count', 0):,} scripts (coverage depth not applied)")
    else:
        kv("Coverage depth",   coverage.replace("_", " ").title())
    kv("Script writing",       f"{a.get('write_mode', 'AI-assisted')} ({_num(a.get('write_mins_per_script'))} min per script)")
    kv("Team experience",      str(inputs.get("team_experience", "experienced")).title())
    kv("OIC integration flows", inputs.get("oic_flows", combined.get("oic_flows", 0)))
    kv("Conversion/FBDI objects", inputs.get("fbdi_objects", combined.get("fbdi_objects", 0)))
    if "uat" in phases:
        kv("SME availability (UAT)", str(inputs.get("sme_availability", "good")).title())
        kv("UAT cycles",             inputs.get("uat_cycles", 1))
        kv("UAT business personas",  inputs.get("uat_personas", ""))
    row += 1

    _section_label(ws, row, "KEY METRICS", 2);  row += 1
    kv("Test scripts (SIT basis)", combined.get("total_scripts", 0))
    kv("Total person-days",    combined.get("total_days", 0))
    kv("Calendar weeks",       combined.get("calendar_weeks", 0))
    kv("Team size",            combined.get("team_size", 0))
    if combined.get("ai_saving_vs_manual_percent"):
        kv("AI saving on script-writing time",
           f"{combined['ai_saving_vs_manual_percent']}% ({_num(a.get('write_mins_ai'))} vs "
           f"{_num(a.get('write_mins_manual'))} min per script; applies to authoring only, not review or execution)")
    row += 1

    # Team composition
    _section_label(ws, row, "RECOMMENDED TEAM", 2);  row += 1
    for member in combined.get("team_composition") or []:
        kv(member.get("role", ""), f"{member.get('count', '')} × {member.get('utilization', '')} utilization")
    row += 1

    # Phase totals
    _section_label(ws, row, "PHASE TOTALS", 2);  row += 1
    for phase in ["sit", "e2e", "uat"]:
        pd = result.get(phase)
        if pd:
            kv(f"{phase.upper()} total", f"{pd.get('total_days', 0)} person-days")
    row += 1
    note = ws.cell(row=row, column=1,
                   value="Planning estimate built from the benchmark assumptions on the Assumptions sheet; "
                         "it is not a quote or a commitment.")
    note.font = Font(name="Calibri", italic=True, size=9, color="6B7280")
    note.alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
    ws.row_dimensions[row].height = 28


# ─── Sheet 2: SIT Detail ──────────────────────────────────────────────────────

def _build_sit_sheet(ws, sit: dict, a: dict):
    ws.title = "SIT"
    ws.sheet_view.showGridLines = False
    widths = [34, 18, 16, 56]

    # Effort breakdown table
    _write_header_row(ws, ["Activity", "Scripts / Units", "Person-Days", "Notes"], widths)
    scripts = sit.get("scripts", 0)
    exp = _exp_note(a)

    rows = [
        (f"Script Writing ({a.get('write_mode', 'AI-assisted')})", scripts, sit.get("write_days", 0),
         f"{_num(a.get('write_mins_per_script'))} min per script ({a.get('write_mode', 'AI-assisted').lower()} authoring).{exp}"),
        ("Analyst Review (all scripts)", scripts, sit.get("review_all_days", 0),
         f"Every script reviewed by an analyst, {_num(a.get('review_mins_all'))} min each.{exp}"),
        ("Lead Review (complex scripts)", int(round(scripts * float(a.get("review_lead_pct", 0)))), sit.get("review_lead_days", 0),
         f"{_pct(a.get('review_lead_pct'))} of scripts also reviewed by the lead, {_num(a.get('review_mins_lead'))} min each.{exp}"),
        ("Test Execution (SIT)", scripts, sit.get("exec_days", 0),
         f"{_num(a.get('exec_sit_mins'))} min per script.{exp}"),
        ("Data Setup (chain model)", len(sit.get("chains") or []), sit.get("data_days", 0),
         "Cross-module data chains — see the Data Chains tab."),
        ("Defect Buffer", f"{_pct(a.get('sit_buffer_pct'))} of execution effort", sit.get("buffer_days", 0),
         "Defect fix and retest cycles."),
    ]
    for i, r in enumerate(rows, 2):
        _write_row(ws, i, list(r), alt=(i % 2 == 0), widths=widths)

    # Total row
    total_row = len(rows) + 2
    cell = ws.cell(row=total_row, column=1, value="TOTAL SIT")
    cell.font = Font(name="Calibri", bold=True, size=10)
    cell.fill = TOTAL_FILL
    cell.border = _thin_border()
    cell = ws.cell(row=total_row, column=3, value=sit.get("total_days", 0))
    cell.font = Font(name="Calibri", bold=True, size=10)
    cell.fill = TOTAL_FILL
    cell.border = _thin_border()
    for c in [2, 4]:
        ws.cell(row=total_row, column=c).fill   = TOTAL_FILL
        ws.cell(row=total_row, column=c).border = _thin_border()

    # L1 script breakdown
    r = total_row + 2
    _section_label(ws, r, "SCRIPTS BY L1 PROCESS", 6); r += 1
    _write_header_row(ws, ["L0 Process", "Code", "L1 Process", "L3 Count", "Scripts/L3", "Scripts"], [34, 18, 36, 12, 12, 12], row=r)
    # (the header above resized columns A-F; restore the effort-table widths for A-D)
    for col, w in zip("ABCD", widths):
        ws.column_dimensions[col].width = max(w, ws.column_dimensions[col].width or 0)
    r += 1
    for i, b in enumerate(sit.get("l1_breakdown") or []):
        _write_row(ws, r, [b.get("l0", ""), b.get("l0_code", ""), b.get("l1", ""), b.get("l3_count", 0),
                           b.get("scripts_per_l3", 0), b.get("scripts", 0)], alt=(i % 2 == 0))
        r += 1

    # Integration / conversion
    if sit.get("integration_scripts") or sit.get("conversion_scripts"):
        r += 1
        _section_label(ws, r, "INTEGRATION & CONVERSION SCRIPTS", 4); r += 1
        _write_header_row(ws, ["Type", "Count", "Scripts"], [34, 18, 16], row=r); r += 1
        per_oic = _eng.SCRIPTS_PER_OIC_FLOW
        per_fbdi = _eng.SCRIPTS_PER_FBDI_OBJECT
        if sit.get("integration_scripts"):
            _write_row(ws, r, ["OIC Integration Flows", sit["integration_scripts"] // per_oic, sit["integration_scripts"]]); r += 1
        if sit.get("conversion_scripts"):
            _write_row(ws, r, ["FBDI/Conversion Objects", sit["conversion_scripts"] // per_fbdi, sit["conversion_scripts"]]); r += 1
    ws.freeze_panes = "A2"
    apply_print_setup(ws, header_rows=1)


# ─── Sheet 3: E2E Detail ──────────────────────────────────────────────────────

def _build_e2e_sheet(ws, e2e: dict, a: dict):
    ws.title = "E2E"
    ws.sheet_view.showGridLines = False
    widths = [44, 14, 16, 56]

    _write_header_row(ws, ["Activity", "Scenarios", "Person-Days", "Notes"], widths)
    exp = _exp_note(a)

    rows = [
        ("Flow Composition (link existing SIT scripts)", e2e.get("scenarios", 0), e2e.get("compose_days", 0),
         f"{_num(a.get('e2e_compose_mins'))} min per scenario to orchestrate existing scripts into an E2E flow.{exp}"),
        (f"Gap Script Writing ({e2e.get('gap_scripts', 0)} new bridging scripts)", e2e.get("gap_scripts", 0), e2e.get("gap_write_days", 0),
         f"About {_pct(a.get('e2e_gap_script_pct'))} of scenarios need 1 new script for a missing transition "
         f"({a.get('write_mode', 'AI-assisted').lower()} authoring, {_num(a.get('write_mins_per_script'))} min each).{exp}"),
        ("Scenario Execution (all scenarios)", e2e.get("scenarios", 0), e2e.get("exec_days", 0),
         f"{_num(a.get('exec_e2e_mins'))} min to execute each end-to-end scenario.{exp}"),
        ("Data Setup (reuse from SIT)", "—", e2e.get("data_days", 0),
         f"Reuses about {_pct(_eng.E2E_DATA_REUSE)} of the SIT data-setup effort."),
        (f"Defect Buffer ({_pct(a.get('e2e_buffer_pct'))})", "—", e2e.get("buffer_days", 0),
         "Cross-module defects are harder to isolate."),
    ]
    for i, r in enumerate(rows, 2):
        _write_row(ws, i, list(r), alt=(i % 2 == 0), widths=widths)

    tr = len(rows) + 2
    for col, val in [(1, "TOTAL E2E"), (2, e2e.get("scenarios", 0)), (3, e2e.get("total_days", 0))]:
        cell = ws.cell(row=tr, column=col, value=val)
        cell.font = Font(name="Calibri", bold=True, size=10)
        cell.fill = TOTAL_FILL
        cell.border = _thin_border()
    ws.cell(row=tr, column=4).fill = TOTAL_FILL
    ws.cell(row=tr, column=4).border = _thin_border()

    # L1 scenario detail
    r = tr + 2
    _section_label(ws, r, "SCENARIOS BY L1 PROCESS", 4); r += 1
    _write_header_row(ws, ["L0 Process", "L1 Process", "Scenarios"], [44, 36, 14], row=r); r += 1
    for col, w in zip("ABCD", widths):
        ws.column_dimensions[col].width = max(w, ws.column_dimensions[col].width or 0)
    for i, d in enumerate(e2e.get("l1_detail") or []):
        _write_row(ws, r, [d.get("l0", ""), d.get("l1", ""), d.get("scenarios", 0)], alt=(i % 2 == 0)); r += 1
    if e2e.get("integration_scenarios"):
        _write_row(ws, r, ["Integration scenarios (OIC flows)", "", e2e["integration_scenarios"]], alt=False); r += 1
    ws.freeze_panes = "A2"
    apply_print_setup(ws, header_rows=1)


# ─── Sheet 4: UAT Detail ──────────────────────────────────────────────────────

def _build_uat_sheet(ws, uat: dict, a: dict):
    ws.title = "UAT"
    ws.sheet_view.showGridLines = False
    widths = [40, 18, 16, 56]

    _write_header_row(ws, ["Activity", "Owner", "Person-Days", "Notes"], widths)
    exp = _exp_note(a)

    facilitation = uat.get("facilitation_days")
    if facilitation is None:   # result from an older engine: derive it from the totals
        facilitation = round(uat.get("your_effort_days", 0) - uat.get("signoff_days", 0) - uat.get("adapt_days", 0)
                             - uat.get("write_days", 0) - uat.get("data_id_days", 0), 1)

    rows = [
        ("Script Adaptation (reused scripts)", "Your team", uat.get("adapt_days", 0),
         f"{_num(a.get('uat_adapt_mins'))} min per reused script — update data references, adjust for the UAT environment.{exp}"),
        ("Data Identification (all scripts)", "Your team", uat.get("data_id_days", 0),
         f"{_num(a.get('uat_data_id_mins'))} min per script — identify which test data to use and where to source it.{exp}"),
        (f"New Script Writing ({uat.get('new_scripts', 0)} scripts)", "Your team", uat.get("write_days", 0),
         f"About {_pct(a.get('uat_new_pct'))} of the reused scripts are added as new scripts beyond SIT/E2E reuse.{exp}"),
        ("Test Facilitation", "Your team", facilitation,
         f"{_pct(_eng.UAT_FACILITATION)} of UAT execution effort. {uat.get('facilitators_needed', '')} facilitator(s) for the stated number of business personas."),
        ("Sign-off per pillar", "Your team", uat.get("signoff_days", 0),
         f"{_num(a.get('signoff_days_per_pillar'))} days per L0 pillar in scope."),
        (f"UAT Execution (×{uat.get('uat_cycles', 1)} cycle)", "Client (SMEs)", uat.get("exec_days", 0),
         f"{_num(a.get('exec_uat_mins'))} min per script, scaled by SME availability factor {_num(a.get('sme_multiplier'))} "
         f"and the number of cycles."),
        (f"Defect Buffer ({_pct(a.get('uat_buffer_pct'))})", "Shared", uat.get("buffer_days", 0),
         "UAT defects and client retesting."),
    ]
    for i, r in enumerate(rows, 2):
        _write_row(ws, i, list(r), alt=(i % 2 == 0), widths=widths)

    tr = len(rows) + 2
    for col, val in [(1, "TOTAL UAT"), (3, uat.get("total_days", 0))]:
        cell = ws.cell(row=tr, column=col, value=val)
        cell.font = Font(name="Calibri", bold=True, size=10)
        cell.fill = TOTAL_FILL
        cell.border = _thin_border()
    for c in [2, 4]:
        ws.cell(row=tr, column=c).fill = TOTAL_FILL
        ws.cell(row=tr, column=c).border = _thin_border()

    r = tr + 2
    _section_label(ws, r, "UAT SCRIPT COMPOSITION", 2); r += 1
    kv_pairs = [
        (f"Reused from SIT (happy path, {_pct(a.get('uat_sit_reuse'))})",  uat.get("sit_reused", 0)),
        (f"Reused from E2E ({_pct(a.get('uat_e2e_reuse'))} of scenarios)", uat.get("e2e_reused", 0)),
        (f"New scripts created (~{_pct(a.get('uat_new_pct'))})",           uat.get("new_scripts", 0)),
        ("Total UAT scripts",                                              uat.get("scripts", 0)),
    ]
    for label, val in kv_pairs:
        lc = ws.cell(row=r, column=1, value=label)
        vc = ws.cell(row=r, column=2, value=val)
        lc.font = Font(name="Calibri", bold=True, size=10)
        vc.font = Font(name="Calibri", size=10)
        lc.fill = GREY_FILL
        lc.border = _thin_border()
        vc.border = _thin_border()
        r += 1

    r += 1
    _section_label(ws, r, "UAT PARAMETERS", 2); r += 1
    kv_pairs2 = [
        ("UAT cycles",              uat.get("uat_cycles", 1)),
        ("Facilitators needed",     uat.get("facilitators_needed", "")),
        ("Your team effort (days)", uat.get("your_effort_days", 0)),
        ("Client effort (days)",    uat.get("client_effort_days", 0)),
    ]
    for label, val in kv_pairs2:
        lc = ws.cell(row=r, column=1, value=label)
        vc = ws.cell(row=r, column=2, value=val)
        lc.font = Font(name="Calibri", bold=True, size=10)
        vc.font = Font(name="Calibri", size=10)
        lc.fill = GREY_FILL
        lc.border = _thin_border()
        vc.border = _thin_border()
        r += 1
    ws.freeze_panes = "A2"
    apply_print_setup(ws, header_rows=1)


# ─── Sheet 5: Data Chains ─────────────────────────────────────────────────────

def _build_chains_sheet(ws, chains: list):
    ws.title = "Data Chains"
    ws.sheet_view.showGridLines = False

    _write_header_row(ws,
        ["Chain", "L0 Processes", "Setup (min)", "Reuse?", "Notes"],
        [20, 40, 14, 10, 36])

    for i, c in enumerate(chains, 2):
        _write_row(ws, i, [
            c.get("name", ""),
            " + ".join(c.get("l0s") or []),
            c.get("minutes", 0),
            "Yes — 0 min" if c.get("reuse") else "No",
            "Reuse existing data — no extra setup" if c.get("reuse") else f"{c.get('minutes', 0)} min master data setup required",
        ], alt=(i % 2 == 0))

    if not chains:
        ws.cell(row=2, column=1, value="No data chains identified for selected modules.").font = Font(
            name="Calibri", size=10, italic=True, color="6B7280"
        )
    ws.freeze_panes = "A2"
    apply_print_setup(ws, header_rows=1)


# ─── Sheet 6: Assumptions ─────────────────────────────────────────────────────

def _build_assumptions_sheet(ws, result: dict, a: dict):
    ws.title = "Assumptions"
    ws.sheet_view.showGridLines = False
    widths = [46, 16, 58]
    _write_header_row(ws, ["Assumption", "Value", "Meaning"], widths)

    inputs = result.get("inputs") or {}
    rows = [
        ("Script authoring time", f"{_num(a.get('write_mins_per_script'))} min", f"{a.get('write_mode', '')} authoring per script (AI-assisted benchmark {_num(a.get('write_mins_ai'))} min, manual benchmark {_num(a.get('write_mins_manual'))} min)."),
        ("Analyst review", f"{_num(a.get('review_mins_all'))} min", "Per script, every script."),
        ("Lead review", f"{_num(a.get('review_mins_lead'))} min", f"Per script, on {_pct(a.get('review_lead_pct'))} of scripts."),
        ("SIT execution", f"{_num(a.get('exec_sit_mins'))} min", "Per script."),
        ("E2E execution", f"{_num(a.get('exec_e2e_mins'))} min", "Per end-to-end scenario."),
        ("E2E flow composition", f"{_num(a.get('e2e_compose_mins'))} min", "Per scenario, linking existing SIT scripts."),
        ("E2E scenarios", _pct(a.get("e2e_pct")), "Of SIT scripts (cross-module flows)."),
        ("E2E gap scripts", _pct(a.get("e2e_gap_script_pct")), "Of scenarios need one new bridging script."),
        ("UAT execution", f"{_num(a.get('exec_uat_mins'))} min", "Per script, business users."),
        ("UAT reuse of SIT scripts", _pct(a.get("uat_sit_reuse")), "Happy-path SIT scripts reused in UAT."),
        ("UAT reuse of E2E scenarios", _pct(a.get("uat_e2e_reuse")), "E2E scenarios reused in UAT."),
        ("UAT new scripts", _pct(a.get("uat_new_pct")), "Added on top of the reused scripts."),
        ("UAT script adaptation", f"{_num(a.get('uat_adapt_mins'))} min", "Per reused script."),
        ("UAT data identification", f"{_num(a.get('uat_data_id_mins'))} min", "Per script."),
        ("Sign-off", f"{_num(a.get('signoff_days_per_pillar'))} days", "Per L0 pillar in scope."),
        ("Defect buffers", f"SIT {_pct(a.get('sit_buffer_pct'))} / E2E {_pct(a.get('e2e_buffer_pct'))} / UAT {_pct(a.get('uat_buffer_pct'))}", "Of the respective execution effort."),
        ("Coverage multiplier", _num(a.get("coverage_multiplier")), f"Coverage depth '{inputs.get('coverage', 'full')}' (scales the derived SIT script count)."),
        ("Team-experience multiplier", _num(a.get("experience_multiplier")), f"Team experience '{inputs.get('team_experience', 'experienced')}'."),
        ("SME-availability multiplier", _num(a.get("sme_multiplier")), f"SME availability '{inputs.get('sme_availability', 'good')}' (UAT execution)."),
        ("Person-day", f"{_num(a.get('mins_per_day'))} min", "One person-day is eight hours."),
    ]
    for i, r in enumerate(rows, 2):
        _write_row(ws, i, list(r), alt=(i % 2 == 0), widths=widths)
    note_row = len(rows) + 3
    note = ws.cell(row=note_row, column=1,
                   value="These are planning benchmarks from core/estimation_engine.py, not measurements of your project. "
                         "Script counts come from the Oracle process taxonomy (L3 processes per selected L1).")
    note.font = Font(name="Calibri", italic=True, size=9, color="6B7280")
    note.alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells(start_row=note_row, start_column=1, end_row=note_row, end_column=3)
    ws.row_dimensions[note_row].height = 30
    ws.freeze_panes = "A2"
    apply_print_setup(ws, header_rows=1)


# ─── Public Entry Point ───────────────────────────────────────────────────────

def build_estimation_excel(result: dict, output_dir: str) -> str:
    """Build the estimation workbook (Summary, SIT/E2E/UAT as requested, Data Chains,
    Assumptions).  Returns the absolute file path."""
    wb = Workbook()
    # Remove default sheet
    wb.remove(wb.active)

    a = _assumptions(result)
    _build_summary_sheet(wb.create_sheet("Summary"), result)

    sit = result.get("sit")
    e2e = result.get("e2e")
    uat = result.get("uat")

    if sit:
        _build_sit_sheet(wb.create_sheet("SIT"), sit, a)
        chains = sit.get("chains") or []
    else:
        chains = []

    if e2e:
        _build_e2e_sheet(wb.create_sheet("E2E"), e2e, a)

    if uat:
        _build_uat_sheet(wb.create_sheet("UAT"), uat, a)

    _build_chains_sheet(wb.create_sheet("Data Chains"), chains)
    _build_assumptions_sheet(wb.create_sheet("Assumptions"), result, a)

    file_id   = str(uuid.uuid4())[:8]
    date_tag  = datetime.now().strftime("%d%b%Y")
    filename  = f"{file_id}_Oracle_TestEstimation_{date_tag}.xlsx"
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    out_path  = str(Path(output_dir) / filename)
    harden_workbook(wb)
    wb.save(out_path)
    return out_path
