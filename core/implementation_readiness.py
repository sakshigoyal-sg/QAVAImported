"""
Phase 5: implementation readiness, built only from stored records (design
requirements, change requests and their events, verification checks,
integration assessments). Nothing here is inferred or simulated: a number is
a count of real rows, and a status follows core/verification_status.py's rule
that configuration readback alone never makes a process VALIDATED.

build_report()        overall counts, a process-level view, traceability
                      answers and outstanding actions.
to_markdown()/to_xlsx() exports of the same report.
"""
from __future__ import annotations

import io
import time
from collections import defaultdict
from typing import Dict, List

from core import config_testing, integration_readiness
from core.config_platform import store
from core.configuration_review import canon_value as canonical_value
from core.verification_status import (BLOCKED, FAIL, NEEDS_MANUAL_VALIDATION, NOT_EXECUTED, PASS,
                                      process_readiness)

# Configuration object -> the business process it supports. Extend per slice.
PROCESS_OF_OBJECT = {"department": "Hire to Retire: organisation structures (HCM)"}


def _process_for(obj: str) -> str:
    return PROCESS_OF_OBJECT.get((obj or "").lower(), f"Other: {obj or 'unassigned'}")


def build_report(project_id: int) -> Dict:
    reqs = store.list_requirements(project_id)
    changes = store.list_change_requests(project_id)
    checks = config_testing.latest_by_subject(store.list_checks(project_id))
    integrations = integration_readiness.assess(project_id)

    by_state = defaultdict(int)
    for c in changes:
        by_state[c["state"]] += 1
    configured_fields = defaultdict(dict)  # object -> {field: the value a VERIFIED change set}
    for c in changes:
        if c["state"] == "VERIFIED":
            plan = c["plan"] or {}
            for f, v in (plan.get("target") or {}).items():
                configured_fields[(plan.get("object") or "Department").lower()][f.lower()] = v

    def _satisfied(r) -> bool:
        """Configured AND verified means a verified change set this field to the value the
        requirement asks for. Counting a requirement as done because the same field was touched
        (to a different value) overstated readiness."""
        done = configured_fields.get(r["target_object"].lower(), {})
        field_key = r["target_field"].lower()
        if field_key not in done:
            return False
        expected = r.get("expected_value")
        if expected in (None, ""):
            return True        # the requirement states no value: the field was configured and verified
        return canonical_value(done[field_key]) == canonical_value(expected)

    config_reqs = [r for r in reqs if r["target_object"] and r["target_field"] and r["status"] != "outdated"]
    configured = [r for r in config_reqs if _satisfied(r)]
    unconfigured = [r for r in config_reqs if r not in configured]
    fn_checks = [c for c in checks if c["check_type"] in ("functional", "regression", "e2e")]

    def count(status, types=("functional", "regression", "e2e")):
        return sum(1 for c in checks if c["check_type"] in types and c["status"] == status)

    overall = {
        "requirements_identified": len([r for r in reqs if r["status"] != "outdated"]),
        "requirements_with_config_values": len(config_reqs),
        "requirements_configured_and_verified": len(configured),
        "requirements_open": sum(1 for r in reqs if r["status"] in ("open_question", "assumption", "conflict")),
        "changes_by_state": dict(by_state),
        "changes_verified": by_state.get("VERIFIED", 0),
        "changes_failed_or_partial": by_state.get("FAILED", 0) + by_state.get("PARTIAL", 0),
        "changes_outcome_unknown": by_state.get("OUTCOME_UNKNOWN", 0) + by_state.get("RECONCILIATION_REQUIRED", 0),
        "tests_passed": count(PASS),
        "tests_failed": count(FAIL),
        "tests_blocked_or_not_executed": count(BLOCKED) + count(NOT_EXECUTED) + count(NEEDS_MANUAL_VALIDATION),
        "integrations_identified": len(integrations),
        "integrations_verified": sum(1 for i in integrations if i["readiness"] == "CONFIGURED_AND_VERIFIED"),
        "integrations_pending": sum(1 for i in integrations if i["readiness"] != "CONFIGURED_AND_VERIFIED"),
    }

    processes: Dict[str, Dict] = {}
    objects = {r["target_object"] for r in config_reqs} | {((c["plan"] or {}).get("object") or "Department")
                                                           for c in changes}
    for obj in sorted(o for o in objects if o):
        name = _process_for(obj)
        obj_changes = [c for c in changes if ((c["plan"] or {}).get("object") or "Department").lower() == obj.lower()]
        obj_change_ids = {c["id"] for c in obj_changes}
        obj_checks = [c for c in checks if c["request_id"] in obj_change_ids]
        cfg = ("Working" if any(c["state"] == "VERIFIED" for c in obj_changes)
               else "Failed" if any(c["state"] in ("FAILED", "PARTIAL") for c in obj_changes)
               else "In progress" if obj_changes else "Not started")
        func = [c for c in obj_checks if c["check_type"] in ("functional", "regression", "e2e")]
        func_status = ("Fail" if any(c["status"] == FAIL for c in func) else
                       "Pass" if func and all(c["status"] == PASS for c in func) else
                       "Blocked" if any(c["status"] == BLOCKED for c in func) else
                       "Not executed")
        deps = [i for i in integrations if obj.lower() in f"{i['name']} {i['data_mapping']}".lower()]
        integ = ("Ready" if deps and all(i["readiness"] == "CONFIGURED_AND_VERIFIED" for i in deps)
                 else "Not required by the documents" if not deps
                 else "Blocked" if any(i["readiness"] in ("MISSING_ENDPOINT", "EXTERNAL_SYSTEM_UNAVAILABLE",
                                                          "MAPPING_INCOMPLETE") for i in deps)
                 else "Pending")
        sec = [c for c in obj_checks if "role" in c["subject"].lower()]
        security = "Verified" if sec and all(c["status"] == PASS for c in sec) else "Pending"
        e2e = process_readiness(obj_checks)
        processes[name] = {
            "object": obj, "configuration": cfg, "functional_testing": func_status, "integration": integ,
            "security": security, "end_to_end": e2e,
            "end_to_end_label": {"VALIDATED": "Ready", "CONFIGURED_NOT_PROCESS_TESTED": "Partial: configured, "
                                 "not process-tested", "FAILED": "Blocked: a test failed",
                                 "BLOCKED": "Blocked", "NOT_STARTED": "Not started"}[e2e],
            "integrations": [{"name": i["name"], "readiness": i["readiness"], "missing": i["missing_fields"]}
                             for i in deps],
        }

    outstanding: List[str] = []
    for r in reqs:
        if r["status"] == "conflict":
            outstanding.append(f"Resolve conflict on {r['target_object']}.{r['target_field']} "
                               f"({r['document_title']} p.{r['page']}): record an authorised decision")
        elif r["status"] in ("open_question", "assumption"):
            outstanding.append(f"Confirm {r['status'].replace('_', ' ')}: {r['text'][:120]} "
                               f"({r['document_title']} p.{r['page']})")
    for c in changes:
        if c["state"] in ("OUTCOME_UNKNOWN", "RECONCILIATION_REQUIRED"):
            outstanding.append(f"Reconcile change #{c['id']} ({c['title']}) before anything else")
        elif c["state"] == "PARTIAL":
            outstanding.append(f"Review partial readback on change #{c['id']} and follow its recovery procedure")
    for i in integrations:
        for o in i["outstanding"]:
            outstanding.append(f"{i['name']}: {o}")
    for c in fn_checks:
        if c["status"] in (NOT_EXECUTED, NEEDS_MANUAL_VALIDATION):
            outstanding.append(f"Run or record: {c['subject'][:140]}")

    trace = {
        "requirements_configured": [_r(r) for r in configured],
        "requirements_without_configuration": [_r(r) for r in unconfigured],
        "changes_applied_successfully": [_c(c) for c in changes if c["state"] == "VERIFIED"],
        "changes_not_yet_tested": [_c(c) for c in changes if c["state"] in ("VERIFIED", "APPLIED_UNVERIFIED")
                                   and not any(k["request_id"] == c["id"] and k["check_type"] in ("functional", "e2e")
                                               and k["status"] == PASS for k in checks)],
        "tests_failed": [_k(c) for c in fn_checks if c["status"] == FAIL],
        "tests_blocked": [_k(c) for c in fn_checks if c["status"] == BLOCKED],
        "integrations_pending": [{"name": i["name"], "readiness": i["readiness"]} for i in integrations
                                 if i["readiness"] != "CONFIGURED_AND_VERIFIED"],
        "processes_passed_testing": [p for p, v in processes.items() if v["end_to_end"] == "VALIDATED"],
    }
    return {"project_id": project_id, "generated_at": time.time(), "overall": overall, "processes": processes,
            "traceability": trace, "outstanding_actions": outstanding,
            "basis": ("Counts and statuses come from stored requirements, change requests, Fusion readbacks "
                      "and recorded test and integration results. A configuration readback PASS is not "
                      "treated as proof that a process works.")}


def _r(r):
    return {"id": r["id"], "text": r["text"][:160], "object": r["target_object"], "field": r["target_field"],
            "document": r["document_title"], "page": r["page"], "status": r["status"]}


def _c(c):
    return {"id": c["id"], "title": c["title"], "state": c["state"]}


def _k(c):
    return {"id": c["id"], "subject": c["subject"], "status": c["status"], "evidence": c["evidence_ref"]}


def to_markdown(rep: Dict, project_name: str = "") -> str:
    o = rep["overall"]
    lines = [f"# Implementation readiness{(': ' + project_name) if project_name else ''}", "",
             time.strftime("Generated %Y-%m-%d %H:%M UTC", time.gmtime(rep["generated_at"])), "",
             rep["basis"], "", "## Overall", ""]
    lines += [f"- {k.replace('_', ' ').capitalize()}: {v}" for k, v in o.items() if k != "changes_by_state"]
    lines += [f"- Changes by state: {', '.join(f'{k} {v}' for k, v in o['changes_by_state'].items()) or 'none'}",
              "", "## Processes", ""]
    for name, p in rep["processes"].items():
        lines += [f"### {name}", "", "| Area | Status |", "|---|---|",
                  f"| Configuration | {p['configuration']} |", f"| Functional testing | {p['functional_testing']} |",
                  f"| Integration | {p['integration']} |", f"| Security | {p['security']} |",
                  f"| End to end | {p['end_to_end_label']} |", ""]
    lines += ["## Outstanding actions", ""] + [f"{i}. {a}" for i, a in enumerate(rep["outstanding_actions"], 1)]
    if not rep["outstanding_actions"]:
        lines.append("None recorded.")
    return "\n".join(lines) + "\n"


def to_xlsx(rep: Dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from core.excel_safety import harden_workbook
    from core.export_helpers import apply_print_setup, clean_cell, safe_sheet_title

    head_fill = PatternFill("solid", fgColor="2F2F39")
    head_font = Font(bold=True, color="FFFFFF")

    def finish(ws, widths):
        """Header styling, widths, wrapping, freeze panes and print setup for one sheet."""
        for c in ws[1]:
            c.fill, c.font = head_fill, head_font
            c.alignment = Alignment(vertical="center", wrap_text=True)
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = Alignment(vertical="top", wrap_text=True)
        ws.freeze_panes = "A2"
        apply_print_setup(ws, header_rows=1)

    wb = Workbook()
    ws = wb.active
    ws.title = "Overall"
    ws.append(["Measure", "Value"])
    for k, v in rep["overall"].items():
        ws.append([k.replace("_", " ").capitalize(), clean_cell(str(v) if isinstance(v, dict) else v)])
    finish(ws, [44, 40])
    ws2 = wb.create_sheet("Processes")
    ws2.append(["Process", "Configuration", "Functional testing", "Integration", "Security", "End to end"])
    for name, p in rep["processes"].items():
        ws2.append([clean_cell(name), p["configuration"], p["functional_testing"], p["integration"], p["security"],
                    p["end_to_end_label"]])
    finish(ws2, [46, 18, 20, 26, 14, 34])
    ws3 = wb.create_sheet("Outstanding")
    ws3.append(["#", "Action"])
    for i, a in enumerate(rep["outstanding_actions"], 1):
        ws3.append([i, clean_cell(a)])
    finish(ws3, [6, 120])
    for key, rows in rep["traceability"].items():
        sheet = wb.create_sheet(safe_sheet_title(key))
        rows = rows if isinstance(rows, list) else []
        if rows and isinstance(rows[0], dict):
            keys = list(rows[0].keys())
            sheet.append(keys)
            for r in rows:
                sheet.append([clean_cell(str(r.get(k, ""))) for k in keys])
            finish(sheet, [max(14, min(60, len(k) * 3)) for k in keys])
        else:
            sheet.append(["Item"])
            for r in rows:
                sheet.append([clean_cell(str(r))])
            if not rows:
                sheet.append(["None recorded."])
            finish(sheet, [80])
    harden_workbook(wb)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
