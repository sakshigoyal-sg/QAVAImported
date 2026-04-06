"""
Estimation Output Builder — Excel workbook for Oracle Fusion Test Estimation.
Follows the same openpyxl pattern as core/output_builder.py and core/impact_output_builder.py.
"""
import uuid
from pathlib import Path
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side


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


def _write_header_row(ws, headers: list[str], widths: list[int], row: int = 1):
    for c, (h, w) in enumerate(zip(headers, widths), 1):
        cell = ws.cell(row=row, column=c, value=h)
        cell.font      = _hdr_font()
        cell.fill      = HDR_FILL
        cell.border    = _thin_border()
        cell.alignment = _center()
        ws.column_dimensions[cell.column_letter].width = w


def _write_row(ws, row_idx: int, values: list, alt: bool = False):
    fill = ALT_FILL if alt else WHITE_FILL
    for c, val in enumerate(values, 1):
        cell = ws.cell(row=row_idx, column=c, value=val)
        cell.font      = _body_font()
        cell.fill      = fill
        cell.border    = _thin_border()
        cell.alignment = _wrap()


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


# ─── Sheet 1: Summary Dashboard ───────────────────────────────────────────────

def _build_summary_sheet(ws, result: dict):
    ws.title = "Summary"
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 20

    combined = result["combined"]
    inputs   = result["inputs"]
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
        la = ws.cell(row=row, column=1, value=label)
        va = ws.cell(row=row, column=2, value=value)
        la.font  = Font(name="Calibri", bold=True, size=10)
        va.font  = Font(name="Calibri", size=10)
        la.fill  = GREY_FILL
        la.border = _thin_border()
        va.border = _thin_border()
        la.alignment = Alignment(vertical="center")
        va.alignment = Alignment(vertical="center")
        ws.row_dimensions[row].height = 16
        row += 1

    _section_label(ws, row, "ENGAGEMENT PARAMETERS", 2);  row += 1
    kv("Phases in scope",      ", ".join(p.upper() for p in inputs["phases"]))
    kv("Coverage depth",       inputs["coverage"].replace("_", " ").title())
    kv("AI-assisted writing",  "Yes" if inputs["ai_assisted"] else "No")
    kv("Team experience",      inputs["team_experience"].title())
    kv("OIC integration flows",inputs["oic_flows"])
    kv("Conversion/FBDI objects", inputs["fbdi_objects"])
    row += 1

    _section_label(ws, row, "KEY METRICS", 2);  row += 1
    kv("Total test scripts",   combined["total_scripts"])
    kv("Total person-days",    combined["total_days"])
    kv("Calendar weeks",       combined["calendar_weeks"])
    kv("Peak team size",       combined["team_size"])
    if combined["ai_saving_vs_manual_percent"]:
        kv("AI saving vs manual", f"{combined['ai_saving_vs_manual_percent']}%")
    row += 1

    # Team composition
    _section_label(ws, row, "RECOMMENDED TEAM", 2);  row += 1
    for member in combined["team_composition"]:
        kv(member["role"], f"{member['count']} × {member['utilization']} utilization")
    row += 1

    # Phase totals
    _section_label(ws, row, "PHASE TOTALS", 2);  row += 1
    for phase in ["sit", "e2e", "uat"]:
        pd = result.get(phase)
        if pd:
            kv(f"{phase.upper()} total", f"{pd['total_days']} person-days")


# ─── Sheet 2: SIT Detail ──────────────────────────────────────────────────────

def _build_sit_sheet(ws, sit: dict):
    ws.title = "SIT"
    ws.sheet_view.showGridLines = False

    # Effort breakdown table
    _write_header_row(ws,
        ["Activity", "Scripts / Units", "Person-Days", "Notes"],
        [30, 18, 16, 40])

    rows = [
        ("Script Generation (AI)",          sit["scripts"],            sit["write_days"],       "AI generates script — ~2 min/script"),
        ("Analyst Review (all scripts)",    sit["scripts"],            sit["review_all_days"],  "Every script reviewed by analyst (avg 8 min, range 6–10)"),
        ("Lead Review (complex scripts)",   int(sit["scripts"]*0.30),  sit["review_lead_days"], "30% of scripts reviewed by lead (6 min each)"),
        ("Test Execution (SIT)",            sit["scripts"],            sit["exec_days"],         "30 min/script average"),
        ("Data Setup (chain model)",        len(sit.get("chains",[])), sit["data_days"],         "Cross-module data chains — see Chains tab"),
        ("Defect Buffer",                   "15% of exec effort",      sit["buffer_days"],       "Defect fix + retest cycles"),
    ]
    for i, r in enumerate(rows, 2):
        _write_row(ws, i, list(r), alt=(i % 2 == 0))

    # Total row
    total_row = len(rows) + 2
    cell = ws.cell(row=total_row, column=1, value="TOTAL SIT")
    cell.font = Font(name="Calibri", bold=True, size=10)
    cell.fill = TOTAL_FILL
    cell.border = _thin_border()
    cell = ws.cell(row=total_row, column=3, value=sit["total_days"])
    cell.font = Font(name="Calibri", bold=True, size=10)
    cell.fill = TOTAL_FILL
    cell.border = _thin_border()
    for c in [2, 4]:
        ws.cell(row=total_row, column=c).fill   = TOTAL_FILL
        ws.cell(row=total_row, column=c).border = _thin_border()

    # L1 script breakdown
    r = total_row + 2
    _section_label(ws, r, "SCRIPTS BY L1 PROCESS", 4); r += 1
    _write_header_row(ws, ["L0 Process", "Code", "L1 Process", "L3 Count", "Scripts/L3", "Scripts"], [28, 8, 36, 12, 12, 12], row=r)
    r += 1
    for i, b in enumerate(sit.get("l1_breakdown", [])):
        _write_row(ws, r, [b["l0"], b["l0_code"], b["l1"], b["l3_count"], b["scripts_per_l3"], b["scripts"]], alt=(i%2==0))
        r += 1

    # Integration / conversion
    if sit["integration_scripts"] or sit["conversion_scripts"]:
        r += 1
        _section_label(ws, r, "INTEGRATION & CONVERSION SCRIPTS", 4); r += 1
        _write_header_row(ws, ["Type", "Count", "Scripts"], [30, 12, 12], row=r); r += 1
        if sit["integration_scripts"]:
            _write_row(ws, r, ["OIC Integration Flows", sit["integration_scripts"]//5, sit["integration_scripts"]]); r += 1
        if sit["conversion_scripts"]:
            _write_row(ws, r, ["FBDI/Conversion Objects", sit["conversion_scripts"]//3, sit["conversion_scripts"]]); r += 1


# ─── Sheet 3: E2E Detail ──────────────────────────────────────────────────────

def _build_e2e_sheet(ws, e2e: dict):
    ws.title = "E2E"
    ws.sheet_view.showGridLines = False

    _write_header_row(ws,
        ["Activity", "Scenarios", "Person-Days", "Notes"],
        [30, 14, 16, 40])

    rows = [
        ("Flow Composition (link existing SIT scripts)", e2e["scenarios"],  e2e["compose_days"],    "20 min per scenario to orchestrate existing scripts into E2E flow"),
        (f"Gap Script Writing ({e2e['gap_scripts']} new bridging scripts)", e2e["gap_scripts"], e2e["gap_write_days"], "~15% of scenarios need 1 new script for missing transitions"),
        ("Scenario Execution (all scenarios)",           e2e["scenarios"],  e2e["exec_days"],       "90 min to execute each end-to-end scenario"),
        ("Data Setup (reuse from SIT)",                  "—",               e2e["data_days"],       "Reuses ~50% of SIT data setup effort"),
        ("Defect Buffer (25%)",                          "—",               e2e["buffer_days"],     "Cross-module defects harder to isolate"),
    ]
    for i, r in enumerate(rows, 2):
        _write_row(ws, i, list(r), alt=(i % 2 == 0))

    tr = len(rows) + 2
    for col, val in [(1, "TOTAL E2E"), (2, e2e["scenarios"]), (3, e2e["total_days"])]:
        cell = ws.cell(row=tr, column=col, value=val)
        cell.font = Font(name="Calibri", bold=True, size=10)
        cell.fill = TOTAL_FILL
        cell.border = _thin_border()
    ws.cell(row=tr, column=4).fill = TOTAL_FILL
    ws.cell(row=tr, column=4).border = _thin_border()

    # L1 scenario detail
    r = tr + 2
    _section_label(ws, r, "SCENARIOS BY L1 PROCESS", 4); r += 1
    _write_header_row(ws, ["L0 Process", "L1 Process", "Scenarios"], [28, 36, 14], row=r); r += 1
    for i, d in enumerate(e2e.get("l1_detail", [])):
        _write_row(ws, r, [d["l0"], d["l1"], d["scenarios"]], alt=(i%2==0)); r += 1


# ─── Sheet 4: UAT Detail ──────────────────────────────────────────────────────

def _build_uat_sheet(ws, uat: dict):
    ws.title = "UAT"
    ws.sheet_view.showGridLines = False

    _write_header_row(ws,
        ["Activity", "Owner", "Person-Days", "Notes"],
        [32, 18, 16, 40])

    rows = [
        ("Script Adaptation (reused scripts)",          "Your team",     uat["adapt_days"],   "5 min per reused script — update data refs, adjust for UAT env"),
        ("Data Identification (all scripts)",           "Your team",     uat["data_id_days"], "10 min per script — identify which test data to use, where to source"),
        (f"New Script Writing ({uat['new_scripts']} scripts)", "Your team", uat["write_days"], "~5% new scripts required beyond SIT/E2E reuse"),
        ("Test Facilitation",                           "Your team",     round(uat["your_effort_days"] - uat["signoff_days"] - uat["adapt_days"] - uat["write_days"] - uat["data_id_days"], 1), "1 analyst per 2-3 business users"),
        ("Sign-off per pillar",                         "Your team",     uat["signoff_days"], "2 days per L0 pillar in scope"),
        (f"UAT Execution (×{uat['uat_cycles']} cycle)", "Client (SMEs)", uat["exec_days"],    "50 min/script, SME-paced"),
        ("Defect Buffer (20%)",                         "Shared",        uat["buffer_days"],  "UAT defects + client retesting"),
    ]
    for i, r in enumerate(rows, 2):
        _write_row(ws, i, list(r), alt=(i % 2 == 0))

    tr = len(rows) + 2
    for col, val in [(1, "TOTAL UAT"), (3, uat["total_days"])]:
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
        ("Reused from SIT (happy path, 35%)",  uat["sit_reused"]),
        ("Reused from E2E (all scenarios)",     uat["e2e_reused"]),
        ("New scripts created (~5%)",           uat["new_scripts"]),
        ("Total UAT scripts",                   uat["scripts"]),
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
        ("UAT cycles",              uat["uat_cycles"]),
        ("Facilitators needed",     uat["facilitators_needed"]),
        ("Your team effort (days)", uat["your_effort_days"]),
        ("Client effort (days)",    uat["client_effort_days"]),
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


# ─── Sheet 5: Data Chains ─────────────────────────────────────────────────────

def _build_chains_sheet(ws, chains: list[dict]):
    ws.title = "Data Chains"
    ws.sheet_view.showGridLines = False

    _write_header_row(ws,
        ["Chain", "L0 Processes", "Setup (min)", "Reuse?", "Notes"],
        [20, 40, 14, 10, 36])

    for i, c in enumerate(chains, 2):
        _write_row(ws, i, [
            c["name"],
            " + ".join(c["l0s"]),
            c["minutes"],
            "Yes — 0 min" if c.get("reuse") else "No",
            "Reuse existing data — no extra setup" if c.get("reuse") else f"{c['minutes']} min master data setup required",
        ], alt=(i % 2 == 0))

    if not chains:
        ws.cell(row=2, column=1, value="No data chains identified for selected modules.").font = Font(
            name="Calibri", size=10, italic=True, color="6B7280"
        )


# ─── Public Entry Point ───────────────────────────────────────────────────────

def build_estimation_excel(result: dict, output_dir: str) -> str:
    """Build a 5-sheet estimation workbook.  Returns the absolute file path."""
    wb = Workbook()
    # Remove default sheet
    wb.remove(wb.active)

    _build_summary_sheet(wb.create_sheet("Summary"), result)

    sit = result.get("sit")
    e2e = result.get("e2e")
    uat = result.get("uat")

    if sit:
        _build_sit_sheet(wb.create_sheet("SIT"), sit)
        chains = sit.get("chains", [])
    else:
        chains = []

    if e2e:
        _build_e2e_sheet(wb.create_sheet("E2E"), e2e)

    if uat:
        _build_uat_sheet(wb.create_sheet("UAT"), uat)

    _build_chains_sheet(wb.create_sheet("Data Chains"), chains)

    file_id   = str(uuid.uuid4())[:8]
    date_tag  = datetime.now().strftime("%d%b%Y")
    filename  = f"{file_id}_Oracle_TestEstimation_{date_tag}.xlsx"
    out_path  = str(Path(output_dir) / filename)
    wb.save(out_path)
    return out_path
