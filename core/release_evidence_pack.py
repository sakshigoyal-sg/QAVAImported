"""
Release Cycle Evidence Pack (Phase 6, 2026-09-27) — openpyxl workbook, same
Oracle-branded style primitives as core/impact_output_builder.py, built
entirely from data other modules in this feature already computed. No sheet
here re-derives anything; each one is a formatted dump of an existing query's
real result, so this file can never disagree with what the app itself shows.

There is no PDF builder for this pack (Word already covers a text-first
export elsewhere) — a plain openpyxl Excel workbook is the whole deliverable,
matching the plan's own stated "PDF is out of scope."
"""
import asyncio
import json
import os
import re
from datetime import datetime
from pathlib import Path

from .excel_safety import harden_workbook
from .output_builder import ORACLE_RED, ORACLE_BLUE


def _style_header_row(ws, row: int, ncols: int):
    from openpyxl.styles import Font, PatternFill, Alignment
    fill = PatternFill("solid", fgColor=ORACLE_RED)
    for col in range(1, ncols + 1):
        cell = ws.cell(row=row, column=col)
        cell.fill = fill
        cell.font = Font(bold=True, size=10, color="FFFFFF")
        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)


def _write_table(ws, headers: list, rows: list, start_row: int = 1):
    """Header + rows with wrapped cells, content-sized columns (bounded), a header
    filter and — for sheets that start at row 1 — a frozen header. Widths used to
    come from the header text alone (max 40), so every long value ran into its
    neighbour and the sheet was only readable after resizing by hand."""
    from openpyxl.styles import Alignment
    from openpyxl.utils import get_column_letter
    for c, h in enumerate(headers, start=1):
        ws.cell(row=start_row, column=c, value=h)
    _style_header_row(ws, start_row, len(headers))
    wrap = Alignment(wrap_text=True, vertical="top")
    widths = [len(str(h)) + 4 for h in headers]
    for r, row in enumerate(rows, start=start_row + 1):
        for c, value in enumerate(row, start=1):
            cell = ws.cell(row=r, column=c, value=value if value is not None else "")
            cell.alignment = wrap
            if c <= len(widths):
                widths[c - 1] = max(widths[c - 1], len(str(value)) if value is not None else 0)
    for c, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(c)].width = max(14, min(60, w + 2))
    if rows:
        ws.auto_filter.ref = f"A{start_row}:{get_column_letter(len(headers))}{start_row + len(rows)}"
    if start_row == 1:
        ws.freeze_panes = "A2"


def _read_json_file(path: str):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_workbook(wb, out_path: str) -> None:
    harden_workbook(wb)  # user rationales / observed messages must never become live formulas
    wb.save(out_path)


async def build_release_evidence_pack(
    project: dict, cycle: dict, release: str, output_dir: str,
) -> str:
    """Gathers every real, already-computed source this pack needs, then
    writes one Excel workbook. Sheets: Cycle, Findings, Opt-in Decisions,
    Suite Lineage, Runs, Triage, Sign-off History. A sheet with no real data
    yet (e.g. no suite run) says so explicitly rather than being blank with
    no explanation."""
    from openpyxl import Workbook
    from core import database as db

    wb = Workbook()
    ws_cycle = wb.active
    ws_cycle.title = "Cycle"

    ws_cycle.cell(row=1, column=1, value=f"Oracle {release} Release Cycle — {project.get('name', '')}")
    ws_cycle["A1"].font = __import__("openpyxl").styles.Font(bold=True, size=14, color=ORACLE_BLUE)
    ws_cycle.cell(row=2, column=1, value=f"Client: {project.get('client_name', '')}")
    ws_cycle.cell(row=3, column=1, value=f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}")

    _write_table(ws_cycle, ["Field", "Value"], [
        ["Release", cycle.get("release")],
        ["Test pod date", cycle.get("test_pod_date")],
        ["Production date", cycle.get("production_date")],
        ["Date source", cycle.get("date_source")],
        ["Confirmed by (user id)", cycle.get("confirmed_by")],
        ["Status", cycle.get("status")],
        ["Impact analysis job", cycle.get("impact_job_id")],
        ["Suite", cycle.get("suite_id")],
        ["Last suite run", cycle.get("last_suite_run_id")],
    ], start_row=5)

    # ── Findings ──────────────────────────────────────────────────────────
    ws_findings = wb.create_sheet("Findings")
    findings_rows = []
    if cycle.get("impact_job_id"):
        job_row = await db.get_job_by_id(cycle["impact_job_id"])
        if job_row and job_row.get("output_json_path"):
            if os.path.exists(job_row["output_json_path"]):
                # The analysis JSON can be several MB: read it off the event loop.
                full = await asyncio.to_thread(_read_json_file, job_row["output_json_path"])
                analysis = full.get("analysis", {}) if isinstance(full, dict) else {}
                for m in analysis.get("impacted_modules", []):
                    findings_rows.append([
                        m.get("module_name"), m.get("pillar"), m.get("change_type"),
                        m.get("severity"), m.get("effort_estimate"), m.get("impact_description", "")[:300],
                    ])
    if findings_rows:
        _write_table(ws_findings, ["Module", "Pillar", "Type", "Severity", "Effort", "Description"], findings_rows)
    else:
        ws_findings.cell(row=1, column=1, value="No completed impact analysis for this cycle yet.")

    # ── Opt-in decisions (full audit trail) ──────────────────────────────
    ws_optin = wb.create_sheet("Opt-in Decisions")
    history = await db.get_opt_in_decision_history(cycle["id"])
    if history:
        _write_table(ws_optin, ["Feature ID", "Decision", "Rationale", "Decided By (user id)", "Decided At"], [
            [h["feature_id"], h["decision"], h["rationale"], h["decided_by"],
             datetime.fromtimestamp(h["decided_at"]).strftime("%Y-%m-%d %H:%M")]
            for h in history
        ])
    else:
        ws_optin.cell(row=1, column=1, value="No opt-in decisions recorded yet for this cycle.")

    # ── Suite lineage ─────────────────────────────────────────────────────
    ws_lineage = wb.create_sheet("Suite Lineage")
    lineage = None
    if cycle.get("impact_job_id"):
        lineage = await db.get_regression_suite_lineage(cycle["impact_job_id"], project["id"])
    if lineage:
        _write_table(ws_lineage, ["Field", "Value"], [[k, v] for k, v in lineage.items()])
    else:
        ws_lineage.cell(row=1, column=1, value="No regression suite has been approved from this cycle's analysis yet.")

    # ── Runs ──────────────────────────────────────────────────────────────
    ws_runs = wb.create_sheet("Runs")
    runs = await db.get_execution_runs_for_release_cycle(cycle["id"])
    if runs:
        _write_table(ws_runs, ["Run ID", "TC ID", "Adapter", "Environment", "Status", "Started"], [
            [r["run_id"], r.get("tc_id"), r.get("adapter"), r.get("environment"), r.get("overall_status"),
             datetime.fromtimestamp(r["started_at"]).strftime("%Y-%m-%d %H:%M") if r.get("started_at") else ""]
            for r in runs
        ])
    else:
        ws_runs.cell(row=1, column=1, value="No runs tagged to this release cycle yet.")

    # ── Triage ────────────────────────────────────────────────────────────
    ws_triage = wb.create_sheet("Triage")
    triage_rows = []
    if cycle.get("suite_id"):
        triage = await db.get_suite_failure_triage(project["id"], cycle["suite_id"])
        for g in triage.get("groups", []):
            for r in g["runs"]:
                triage_rows.append([g["cause"], r.get("tc_id"), r.get("overall_status"), r.get("observed_message", "")[:300]])
    if triage_rows:
        _write_table(ws_triage, ["Cause", "TC ID", "Status", "Observed Message"], triage_rows)
    else:
        ws_triage.cell(row=1, column=1, value="No failures to triage for this cycle's last run.")

    # ── Sign-off history ──────────────────────────────────────────────────
    ws_signoff = wb.create_sheet("Sign-off History")
    signoff_rows = []
    if cycle.get("assessment_id"):
        from core import assurance_engine as ae
        history = await ae.get_history(cycle["assessment_id"], str(project["id"]))
        for h in history:
            signoff_rows.append([
                h.get("version"), h.get("status"), h.get("approved_by"),
                datetime.fromtimestamp(h["approved_at"]).strftime("%Y-%m-%d %H:%M") if h.get("approved_at") else "",
                h.get("override_reason") or "",
            ])
    if signoff_rows:
        _write_table(ws_signoff, ["Version", "Status", "Approved By", "Approved At", "Override Reason"], signoff_rows)
    else:
        ws_signoff.cell(row=1, column=1, value="No sign-off recorded for this cycle yet.")

    Path(output_dir).mkdir(parents=True, exist_ok=True)
    safe_release = re.sub(r"[^A-Za-z0-9._-]+", "-", str(release))[:20] or "release"
    safe_name = f"ReleaseCycleEvidence_{safe_release}_{project['id']}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    out_path = str(Path(output_dir) / safe_name)
    await asyncio.to_thread(_save_workbook, wb, out_path)
    return out_path
