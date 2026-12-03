"""The project Integrations tab: real records first, demo data only for demo.

Before 2026-11-15 the tab always showed ``core.integration_status``'s demo
catalogue (real touchpoint names padded with synthetic pairs, three fixed
failures, no check behind any status). It now has three sources, never mixed:

``project``  the project has integration records extracted from its own design
             documents (``core.integration_readiness``). Each row's status comes
             from the latest recorded end-to-end result: an Automation Studio
             run of a test linked to that integration, or a result a person
             recorded. No result = "Not verified", never "Connected".
``demo``     no real records and the viewer is a demo account (or the project
             belongs to one): the demo catalogue, unchanged.
``none``     no real records, not a demo: an honest empty list.

The demo module itself is untouched (other code reads its grounded entries).
"""
from __future__ import annotations

import hashlib
import time
from typing import Dict, List, Optional

from core.verification_status import FAIL, PASS


def _id(subject: str) -> str:
    return hashlib.new("sha1", subject.encode("utf-8")).hexdigest()[:12]


def _latest(checks: List[dict], check_type: str, subject: str) -> Optional[dict]:
    hits = [c for c in checks if c["check_type"] == check_type and c["subject"] == subject]
    return hits[-1] if hits else None


def real_rows(project_id: int) -> List[Dict]:
    """One row per integration documented for this project, with its latest evidence."""
    from core import integration_readiness as ir
    from core.config_platform import store as cp_store
    try:
        items = ir.assess(project_id)
    except Exception:
        return []
    if not items:
        return []
    checks = cp_store.list_checks(project_id)
    links: Dict[str, List[dict]] = {}
    try:
        from core.automation_studio import store as st_store
        for link in st_store.list_integration_links(project_id):
            t = st_store.get_test(project_id, link["test_id"])
            if t and not t.get("deleted_at"):
                links.setdefault(link["subject"], []).append(
                    {"id": t["id"], "test_key": t.get("test_key"), "name": t.get("name")})
    except Exception:
        links = {}
    from core.integration_defects import get_defect
    rows = []
    for it in items:
        subject = it["subject"]
        txn = _latest(checks, "integration_transaction", subject)
        conn = _latest(checks, "integration_connectivity", subject)
        if txn and txn["status"] == PASS and txn["executed"]:
            status = "pass"
        elif (txn and txn["status"] == FAIL) or (conn and conn["status"] == FAIL and not txn):
            status = "fail"
        else:
            status = "unverified"
        ev = txn or conn
        row = {
            "id": _id(subject), "subject": subject, "name": it["name"],
            "source_module": it["source_system"], "target_module": it["target_system"],
            "direction": "" if it["direction"] == "MISSING" else it["direction"],
            "description": f"{it['interface']} interface" if it["interface"] != "MISSING" else "",
            "status": status, "grounded": True, "readiness": it["readiness"],
            "last_checked_at": (ev or {}).get("created_at"),
            "evidence_ref": (txn or {}).get("evidence_ref", ""),
            "evidence_kind": ("automated" if str((txn or {}).get("evidence_ref", "")).startswith("studio_run:")
                              else "recorded by a person" if txn else "connectivity check" if conn else ""),
            "linked_tests": links.get(subject, []),
            "outstanding": it.get("outstanding") or [],
        }
        if status == "fail":
            row["failure_reason"] = (ev or {}).get("note") or "The last recorded check of this integration failed."
            row["detailed_analysis"] = ("The latest end-to-end result recorded for this integration is a failure. "
                                        + (f"Evidence: {row['evidence_ref']}." if row["evidence_ref"] else ""))
            row["recommended_action"] = ("Open the linked Automation Studio run for the failing step and its API "
                                         "response, fix the cause, then run the test again."
                                         if row["evidence_kind"] == "automated" else
                                         "Check the integration and record a new result, or link an automated test to it.")
            row["defect"] = get_defect(row["id"], str(project_id))
        rows.append(row)
    return rows


def dashboard(project_id: int, demo_allowed: bool, modules_scope=None) -> Dict:
    rows = real_rows(project_id)
    if rows:
        source, message = "project", ""
    elif demo_allowed:
        from core.integration_status import get_integration_status_dashboard
        d = get_integration_status_dashboard(str(project_id), modules_scope)
        d.update({"source": "demo", "unverified": 0, "message": ""})
        return d
    else:
        source = "none"
        message = ("No integrations are recorded for this project yet. Upload the design documents that describe "
                   "them in Config Studio; each integration then appears here with the result of its tests.")
    return {
        "project_id": str(project_id), "source": source, "message": message,
        "total": len(rows),
        "passing": sum(1 for r in rows if r["status"] == "pass"),
        "failing": sum(1 for r in rows if r["status"] == "fail"),
        "unverified": sum(1 for r in rows if r["status"] == "unverified"),
        "grounded_count": len(rows), "modeled_count": 0, "scanned_at": time.time(),
        "integrations": rows,
    }


def record_studio_run(project_id: int, test_id: int, run: dict, test_key: str = "", environment: Optional[dict] = None) -> int:
    """Write the outcome of a finished Automation Studio run against every
    integration its test is linked to. The automated counterpart of a person
    typing the result in Config Studio. Returns how many results were written.

    Only a run against a real (non-fixture) environment can be evidence that an
    integration works; anything else is recorded as needing manual validation."""
    from core.automation_studio import store as st_store
    from core.config_platform import store as cp_store
    from core.verification_status import BLOCKED, NEEDS_MANUAL_VALIDATION
    links = st_store.list_integration_links(project_id, test_id)
    if not links:
        return 0
    env = environment or {}
    status_in = run.get("status")
    fixture = bool(env.get("is_fixture"))
    if status_in == "PASSED" and not fixture:
        status, executed = PASS, True
    elif status_in == "FAILED" and not fixture:
        status, executed = FAIL, True
    elif status_in == "BLOCKED":
        status, executed = BLOCKED, False
    else:
        status, executed = NEEDS_MANUAL_VALIDATION, False
    note = (f"automated: Automation Studio run #{run.get('id')} of {test_key or 'test ' + str(test_id)}"
            f" on {env.get('name') or 'an environment'} finished {status_in}"
            + ("; fixture environment, not evidence against the real system" if fixture else ""))
    n = 0
    for link in links:
        cp_store.add_check(project_id, None, "integration_transaction", link["subject"], status, executed=executed,
                           actual={"run_status": status_in, "run_id": run.get("id"), "test_id": test_id},
                           evidence_ref=f"studio_run:{run.get('id')}", note=note[:500])
        n += 1
    return n
