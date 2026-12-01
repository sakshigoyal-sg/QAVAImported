"""Characterisation tests for the two big workbook builders (CR-05 refactor).

`build_impact_excel` and `build_excel` are split into one helper per sheet; the workbook they
write must stay identical. Each case builds a workbook from a fixed fixture, loads it with
openpyxl and compares a snapshot (sheet names, dimensions, cell values and key styles, widths,
heights, merges, filters, print setup) against a golden JSON file recorded from the pre-refactor
code. Regenerate the goldens ONLY for an intended output change:

    .venv/bin/python3 tests/test_excel_builders_characterization.py --write
"""
import json
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

GOLDEN_DIR = Path(__file__).resolve().parent / "fixtures" / "excel_golden"
FROZEN_DATE = "01-Jan-2026"


# ─── Snapshot ────────────────────────────────────────────────────────────────

def _rgb(color):
    """Colour as a plain string (or None)."""
    if color is None:
        return None
    return color.rgb if isinstance(color.rgb, str) else f"theme:{color.theme}"


def _cell_snapshot(cell) -> dict:
    """Value plus the styles that matter for one cell."""
    side = cell.border.left
    return {
        "v": cell.value,
        "fill": [cell.fill.fill_type, _rgb(cell.fill.fgColor)] if cell.fill.fill_type else None,
        "font": [cell.font.b, cell.font.i, cell.font.sz, _rgb(cell.font.color)],
        "align": [cell.alignment.horizontal, cell.alignment.vertical, cell.alignment.wrap_text],
        "border": [side.style, _rgb(side.color)] if side and side.style else None,
    }


def snapshot_workbook(path: str) -> dict:
    """Everything observable about a saved workbook that the builders control."""
    from openpyxl import load_workbook
    wb = load_workbook(path)
    out = {"sheets": []}
    for ws in wb.worksheets:
        cells = {}
        for row in ws.iter_rows():
            for cell in row:
                snap = _cell_snapshot(cell)
                if snap["v"] is None and snap["fill"] is None and snap["border"] is None:
                    continue
                cells[cell.coordinate] = snap
        out["sheets"].append({
            "title": ws.title,
            "dimensions": ws.dimensions,
            "freeze": ws.freeze_panes,
            "tab": _rgb(ws.sheet_properties.tabColor),
            "filter": ws.auto_filter.ref,
            "print_titles": ws.print_title_rows,
            "merged": sorted(str(r) for r in ws.merged_cells.ranges),
            "widths": {k: d.width for k, d in sorted(ws.column_dimensions.items())},
            "heights": {str(k): d.height for k, d in sorted(ws.row_dimensions.items()) if d.height},
            "page": [ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight,
                     bool(ws.sheet_properties.pageSetUpPr and ws.sheet_properties.pageSetUpPr.fitToPage)],
            "cells": cells,
        })
    return out


# ─── Fixtures ────────────────────────────────────────────────────────────────

def _impact_full() -> tuple:
    analysis = {
        "validation_summary": {"valid": False, "confidence": 0.42, "errors": ["bad a", "bad b"]},
        "analysis_status": "partial", "analysis_complete": False,
        "analysis_warnings": ["2 of 4 passes failed", "tail condensed"],
        "overall_risk": "High",
        "executive_summary": "Exec summary text.", "document_summary": "Doc summary text.",
        "stats": {"total_impacted_modules": 4, "high_severity_count": 3, "breaking_changes": 2,
                  "total_regression_areas": 3, "total_actions": 2, "deprecated_items": 1,
                  "ai_capabilities_count": 2, "opt_in_required_count": 2, "redwood_changes_count": 3,
                  "critical_count": 1},
        "client_context": {"active_modules": ["Payables"]},
        "impacted_modules": [
            {"module_name": "Payables", "severity": "High", "impact_description": "Invoice change",
             "cross_pillar_note": "Outside selected scope", "affected_features": ["Invoices", "Holds"],
             "effort_estimate": "Medium", "navigation_path": "Nav > AP", "client_relevant": True,
             "impact_confidence": "DIRECT", "source_citation": "https://oracle.example/a",
             "citation_tier": "VERIFIED", "key_changes": ["k1", "k2"]},
            {"module_name": "Receivables", "severity": "Medium", "impact_description": "AR",
             "affected_features": [], "impact_confidence": "NOT_APPLICABLE", "citation_tier": "SUPPORTED"},
            {"module_name": "General Ledger", "severity": "Weird", "impact_description": "GL",
             "affected_features": ["X"], "impact_confidence": "ODD"},
            {"module_name": "Tax", "impact_description": "no severity"},
        ],
        "impacted_configurations": [
            {"config_area": "Approvals", "module": "Payables", "severity": "High", "description": "d",
             "action_required": "a", "navigation_path": "n", "source_citation": "s", "citation_tier": "SUPPORTED"},
            {"config_area": "Calendars", "module": "GL", "severity": "Low", "description": "d2"},
        ],
        "impacted_integrations": [
            {"integration_name": "Bank API", "module": "Cash", "change_type": "Breaking", "severity": "High",
             "description": "api", "recommended_action": "ra", "source_citation": "s", "citation_tier": "VERIFIED"},
            {"integration_name": "Old SOAP", "module": "AP", "change_type": "Removed"},
            {"integration_name": "Legacy", "module": "AR", "change_type": "Deprecated", "severity": "Medium"},
            {"integration_name": "Feed", "module": "GL", "change_type": "Enhanced", "severity": "Low"},
            {"integration_name": "Odd", "module": "GL", "change_type": "Mystery"},
        ],
        "regression_test_areas": [
            {"area": "Invoice entry", "module": "AP", "priority": "P1", "test_scope": "ts", "rationale": "r",
             "estimated_cycles": 3},
            {"area": "Close", "module": "GL", "priority": "Short-Term"},
            {"area": "Other", "priority": "Unknown"},
        ],
        "recommended_actions": [
            {"action_id": "A1", "title": "Do it", "priority": "Immediate", "category": "Config",
             "description": "desc", "owner_role": "Admin", "effort": "Low", "due_before_go_live": True},
            {"action_id": "A2", "title": "Later", "priority": "Long-Term", "due_before_go_live": False},
            {"title": "Default priority"},
        ],
        "ai_capabilities": [
            {"agent_name": "Payables Agent", "module": "AP", "enablement": "Opt-in", "config_required": "c",
             "automation_conflict": "ac", "risk_level": "High", "source_citation": "s", "citation_tier": "VERIFIED",
             "detection_source": "known_agent_registry", "mentioned_in_release_text": False},
            {"agent_name": "Other", "detection_source": "llm_flag"},
            {"agent_name": "Third"},
        ],
        "opt_in_tracker": [
            {"feature": "F1", "module": "AP", "opt_in_required": True, "business_impact": "bi",
             "action_required": "ar", "effort": "High", "upgrade_dependency": "ud", "citation_tier": "SUPPORTED"},
            {"feature": "F2", "opt_in_required": False},
        ],
        "redwood_impacts": [
            {"feature": "R1", "module": "AP", "ui_change_type": "New UI", "navigation_change": "nc",
             "impacted_roles": ["Clerk", "Manager"], "training_required": "Yes", "productivity_impact": "High",
             "source_citation": "s", "citation_tier": "VERIFIED"},
            {"feature": "R2", "impacted_roles": "Everyone", "training_required": "No", "productivity_impact": "Low"},
            {"feature": "R3", "impacted_roles": [], "productivity_impact": "Medium"},
            {"feature": "R4", "productivity_impact": "Strange"},
        ],
        "coverage_gaps": [
            {"pillar": "HCM", "status": "Not Analyzed", "reason": "r", "recommendation": "rec", "risk": "High"},
            {"pillar": "SCM", "status": "Covered"},
            {"pillar": "CX"},
        ],
        "summary_lines": ["First point " * 20, "Second"],
        "next_steps": [{"order": 1, "priority": "P1", "title": "Fix", "owner_role": "Admin"},
                       {"order": 2, "priority": "P2", "title": "Review"}],
    }
    return analysis, {"oracle_release": "26D", "module": "All"}


def _impact_empty() -> tuple:
    return {}, {}


def _impact_complete_minimal() -> tuple:
    analysis = {
        "overall_risk": "Low", "executive_summary": "ok",
        "stats": {},
        "impacted_modules": [{"module_name": "Tax", "severity": "Low", "impact_description": "x",
                              "affected_features": ["a"]}],
        "next_steps": [{"order": 1, "priority": "P3", "title": "Look"}],
        "ai_detection_note": "No AI found here.",
    }
    return analysis, {"oracle_release": "26C", "module": "Financials"}


def _impact_no_findings() -> tuple:
    analysis = {"analysis_status": "no_findings", "analysis_complete": False, "overall_risk": "Critical"}
    return analysis, {"oracle_release": "26A", "module": "HCM"}


def _tc(tc_id, name, **kw) -> dict:
    base = {"tc_id": tc_id, "tc_name": name, "test_type": "Positive", "requirement_id": "FR-1",
            "scenario_id": "SC-1", "priority": "P1", "steps": [
                {"action": "Open", "navigation_path": "Nav", "ui_element": "btn", "test_data": "d",
                 "expected_result": "ok", "test_data_value": "v1"},
                "plain string step"]}
    base.update(kw)
    return base


def _testgen_full() -> tuple:
    requirements = {
        "process_name": "P2P Flow", "summary": "S" * 400,
        "functional_requirements": [
            {"id": "FR-1", "description": "Create invoice", "business_rules": ["r"]},
            {"id": "FR-2", "description": "Pay invoice", "validation_rules": ["v"]},
            {"id": "FR-3", "description": "Uncovered requirement"},
            "not-a-dict",
        ],
        "integrations": [{"system": "Bank"}, "Payroll"],
    }
    test_data = {
        "generation_stats": {"scenarios_count": 2, "warnings": ["warn one", "warn two"]},
        "test_scenarios": [
            {"scenario_id": "SC-1", "scenario_name": "Happy", "process_id": "P1", "test_type": "Positive",
             "priority": "P1", "description": "d", "estimated_duration_mins": 10},
            {"scenario_id": "SC-2", "scenario_name": "Sad", "priority": "Critical"},
            "skip-me",
        ],
        "test_cases": [
            _tc("TC-1", "Create invoice", quality_gate_verdict="CONFIRMED", preconditions=["a", "b"],
                navigation_confidence="HIGH", navigation_source="kb", navigation_drift=True,
                synthetic_test_data=True, test_data={"k": "v", "z": ""}, oracle_notes="note"),
            _tc("TC-1b", "Create invoice", ),  # duplicate by content -> dropped
            _tc("TC-2", "Validate amount", test_type="Validation", requirement_id="FR-2", priority="Critical",
                scenario_id="SC-2", quality_gate_verdict="PLAUSIBLE", preconditions="one; two"),
            _tc("TC-3", "No steps", steps=[], priority="Low", test_type="Boundary", requirement_id=""),
            _tc("TC-4", "Optional std", kb_reuse_mode="OPTIONAL_STANDARD_FUSION", requirement_id="",
                test_type="Security", priority="Medium", automation_feasibility="High",
                quality_gate_verdict="UNKNOWN_REQUIRES_REVIEW"),
            _tc("TC-5", "Integration case", test_type="Integration", execution_system="Bank",
                automation_feasibility="High", priority="p2", test_data="free text"),
            _tc("TC-6", "Formula text", test_type="Reconciliation", priority="weird",
                steps=[{"action": "=1+1", "expected_result": "x\x0cy"}]),
            _tc("TC-7", "Resilience", test_type="Resilience", navigation_conflict=True),
        ],
    }
    params = {"module": "Payables", "oracle_release": "26D", "doc_type": "FDD", "filename": "fdd.docx"}
    return requirements, test_data, params


def _testgen_minimal() -> tuple:
    return {}, {}, {}


def _testgen_no_optional() -> tuple:
    req = {"process_name": "Simple", "integrations": [{"system": "bank"}]}
    td = {"test_cases": [_tc("TC-1", "Bank transfer", execution_system="bank")],
          "test_scenarios": [{"scenario_id": "SC-1", "scenario_name": "x"}]}
    return req, td, {"module": "Cash", "oracle_release": "26B", "doc_type": "TDD"}


# ─── Cases ───────────────────────────────────────────────────────────────────

def _build_impact(case: tuple) -> str:
    from core import impact_output_builder as mod
    mod._today_str = lambda: FROZEN_DATE
    analysis, params = case
    return mod.build_impact_excel(analysis, params, "job1", tempfile.mkdtemp())


def _build_testgen(case: tuple) -> str:
    from core import output_builder as mod
    mod._today_str = lambda: FROZEN_DATE
    requirements, test_data, params = case
    return mod.build_excel(requirements, test_data, params, "job1", tempfile.mkdtemp())


CASES = {
    "impact_full": (_build_impact, _impact_full),
    "impact_empty": (_build_impact, _impact_empty),
    "impact_complete_minimal": (_build_impact, _impact_complete_minimal),
    "impact_no_findings": (_build_impact, _impact_no_findings),
    "testgen_full": (_build_testgen, _testgen_full),
    "testgen_minimal": (_build_testgen, _testgen_minimal),
    "testgen_no_optional": (_build_testgen, _testgen_no_optional),
}


@pytest.fixture(autouse=True)
def _restore_today(monkeypatch):
    """Undo the frozen date after each test."""
    from core import impact_output_builder, output_builder
    monkeypatch.setattr(impact_output_builder, "_today_str", impact_output_builder._today_str)
    monkeypatch.setattr(output_builder, "_today_str", output_builder._today_str)


@pytest.mark.parametrize("name", sorted(CASES))
def test_workbook_matches_golden(name):
    build, fixture = CASES[name]
    actual = snapshot_workbook(build(fixture()))
    golden = json.loads((GOLDEN_DIR / f"{name}.json").read_text(encoding="utf-8"))
    # Compare sheet by sheet first so a failure names the sheet.
    assert [s["title"] for s in actual["sheets"]] == [s["title"] for s in golden["sheets"]]
    for got, want in zip(actual["sheets"], golden["sheets"]):
        assert got == want, f"sheet {want['title']!r} differs from the golden snapshot"


if __name__ == "__main__":
    if "--write" not in sys.argv:
        sys.exit("pass --write to (re)record the golden snapshots")
    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    for case_name, (builder, fix) in CASES.items():
        snap = snapshot_workbook(builder(fix()))
        (GOLDEN_DIR / f"{case_name}.json").write_text(
            json.dumps(snap, indent=1, sort_keys=True, ensure_ascii=False), encoding="utf-8")
        print("wrote", case_name, [s["title"] for s in snap["sheets"]])
