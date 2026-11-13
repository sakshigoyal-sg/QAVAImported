"""
Phase 3: testing after a configuration change, reusing QAVA's existing test
library and execution records instead of a second test engine.

select_tests()     After a change is applied, picks the project's existing
                   TEST_CASE entities whose name or module mentions the changed
                   object (keyword match, explained per test), plus scenario
                   outlines derived from the change itself (positive, duplicate,
                   boundary, role). Everything starts NOT_EXECUTED.
collect_results()  Imports real results recorded after the change was applied:
                   manual results (test_execution_records) and automated runs
                   (execution_runs). A mock-adapter run maps to NOT_EXECUTED,
                   never PASS (core/verification_status.runner_status_to_check).

Scenario outlines are prompts for a tester or for Test Generation, not tests
that ran; they stay NEEDS_MANUAL_VALIDATION until a real result exists.
"""
from __future__ import annotations

import sqlite3
from typing import Dict, List

from core.config_platform import store
from core.verification_status import (BLOCKED, FAIL, NEEDS_MANUAL_VALIDATION, NOT_EXECUTED, PASS,
                                      runner_status_to_check)

_OBJECT_TERMS = {
    "Department": ("department", "organization", "organisation", "workforce structure"),
}
_MOCK_ADAPTERS = {"mock", "mock_adapter", "MockAdapter", ""}


def _applied_at(request: dict) -> float:
    for e in store.list_change_events(request["project_id"], request["id"]):
        if e["to_state"] == "APPLIED_UNVERIFIED":
            return e["at"]
    return request["updated_at"]


def scenario_outlines(request: dict) -> List[Dict]:
    t = request["plan"].get("target") or {}
    name = t.get("Name", "the department")
    start = t.get("EffectiveStartDate", "its start date")
    return [
        {"subject": f"Scenario: {name} is available when assigning a worker", "check_type": "functional",
         "detail": f"As an HR specialist, assign a worker to {name!r} effective on or after {start}; expect success."},
        {"subject": f"Scenario: duplicate department name is rejected", "check_type": "functional",
         "detail": f"Attempt to create a second department named {name!r}; expect Fusion to refuse it."},
        {"subject": f"Scenario: not selectable before {start}", "check_type": "functional",
         "detail": f"Assign a worker with an effective date before {start}; expect {name!r} not to be offered."},
        {"subject": "Scenario: role without department setup access", "check_type": "functional",
         "detail": "As a user without the Manage Departments privilege, open the task; expect access to be denied."},
    ]


def _library_matches(project_id: int, obj: str) -> List[Dict]:
    from core.knowledge_graph.evidence_queries import find_test_cases_for_project

    terms = _OBJECT_TERMS.get(obj, (obj.lower(),))
    out = []
    for tc in find_test_cases_for_project(str(project_id)):
        props = tc.get("props") or {}
        hay = " ".join(str(x) for x in (tc.get("name"), props.get("module"), props.get("title"),
                                        props.get("description"))).lower()
        hit = next((t for t in terms if t in hay), None)
        if hit:
            out.append({"tc_entity_id": tc["id"], "tc_id": props.get("tc_id", ""), "job_id": props.get("job_id", ""),
                        "name": tc.get("name", ""), "reason": f"mentions '{hit}'"})
    return out[:50]


def select_tests(request: dict) -> Dict:
    if request["state"] not in ("APPLIED_UNVERIFIED", "VERIFIED", "PARTIAL"):
        raise ValueError("tests are selected after a change has been applied")
    obj = request["plan"].get("object") or "Department"
    library = _library_matches(request["project_id"], obj)
    existing = {c["subject"] for c in store.list_checks(request["project_id"], request["id"])}
    for tc in library:
        subject = f"TC {tc['tc_id'] or tc['tc_entity_id']}: {tc['name'][:120]}"
        if subject not in existing:
            store.add_check(request["project_id"], request["id"], "regression", subject, NOT_EXECUTED,
                            executed=False, expected={"tc_entity_id": tc["tc_entity_id"], "job_id": tc["job_id"],
                                                      "tc_id": tc["tc_id"]}, note=tc["reason"])
    for s in scenario_outlines(request):
        if s["subject"] not in existing:
            store.add_check(request["project_id"], request["id"], s["check_type"], s["subject"],
                            NEEDS_MANUAL_VALIDATION, executed=False, expected={"detail": s["detail"]},
                            note="scenario outline: needs a real test run or a recorded manual result")
    return {"library_tests": len(library), "scenarios": len(scenario_outlines(request))}


def _manual_status(result: str) -> str:
    return {"pass": PASS, "fail": FAIL, "blocked": BLOCKED}.get((result or "").lower(), NEEDS_MANUAL_VALIDATION)


def collect_results(request: dict) -> Dict:
    """Append a new check for every selected library test that has a real
    result recorded after the change was applied. Returns counts."""
    since = _applied_at(request)
    import core.database as _db

    selected = [c for c in store.list_checks(request["project_id"], request["id"])
                if c["check_type"] == "regression" and (c.get("expected") or {}).get("tc_entity_id")]
    seen = set()
    imported = 0
    conn = sqlite3.connect(str(_db.DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        for c in selected:
            key = c["expected"]["tc_entity_id"]
            if key in seen:
                continue
            seen.add(key)
            tc_id, job_id = c["expected"].get("tc_id"), c["expected"].get("job_id")
            manual = conn.execute(
                "SELECT result, executed_at, id FROM test_execution_records WHERE project_id=? AND tc_id=? "
                "AND job_id=? AND executed_at>? ORDER BY executed_at DESC LIMIT 1",
                (request["project_id"], tc_id, job_id, since)).fetchone()
            run = conn.execute(
                "SELECT overall_status, adapter, run_id, completed_at FROM execution_runs WHERE project_id=? "
                "AND tc_entity_id=? AND completed_at>? ORDER BY completed_at DESC LIMIT 1",
                (request["project_id"], key, since)).fetchone()
            if run is not None:
                live = run["adapter"] not in _MOCK_ADAPTERS and "mock" not in (run["adapter"] or "").lower()
                status = runner_status_to_check(run["overall_status"], executed_against_live=live)
                store.add_check(request["project_id"], request["id"], "regression", c["subject"], status,
                                executed=status in (PASS, FAIL), actual={"run_status": run["overall_status"],
                                                                         "adapter": run["adapter"]},
                                evidence_ref=f"execution_run:{run['run_id']}",
                                note="" if live else "mock adapter run: not evidence against Fusion")
                imported += 1
            elif manual is not None:
                status = _manual_status(manual["result"])
                store.add_check(request["project_id"], request["id"], "regression", c["subject"], status,
                                executed=status in (PASS, FAIL), actual={"result": manual["result"]},
                                evidence_ref=f"test_execution_record:{manual['id']}", note="manual result")
                imported += 1
    except sqlite3.OperationalError:
        pass  # execution tables absent in a minimal DB: nothing to import
    finally:
        conn.close()
    return {"selected": len(seen), "imported": imported}


def latest_by_subject(checks: List[dict]) -> List[dict]:
    latest: Dict[str, dict] = {}
    for c in checks:
        latest[(c["check_type"], c["subject"])] = c
    return list(latest.values())
