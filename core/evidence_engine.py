"""
Evidence status engine (Phase 4, Track A).

Pure, deterministic functions — no LLM, no scoring, no invented confidence.
Every status returned here traces to a real row or edge queried via
core/knowledge_graph/evidence_queries.py; the raw evidence dict that
justified the status is always returned alongside it, so a caller (API,
UI, or an optional AI narration layer) can show its work.

Status vocabulary (evaluated in the documented priority order below —
first matching rule wins, so precedence encodes severity, not an
arbitrary ordering):

    NO_DESIGNED_COVERAGE   — no test case exists at all for this scope
    UNKNOWN_REQUIRES_REVIEW — data is genuinely contradictory (conflicting
                              observations); a human must look, not a model
    FAILED_EVIDENCE        — most recent execution (any source) failed
    STALE_EVIDENCE         — most recent execution predates the freshness
                              threshold, regardless of its result
    DESIGNED_NOT_EXECUTED  — a test case exists, nothing has ever run
    PARTIAL_EVIDENCE       — some evidence exists but it's incomplete
                              (e.g. blocked-only, or mixed child statuses
                              at requirement/process level)
    CURRENT_PASSING_EVIDENCE — most recent execution passed and is fresh
    UNVERIFIED             — the graph fact itself (not its execution) has
                              never been human-confirmed
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from core.knowledge_graph import evidence_queries as eq

DEFAULT_STALENESS_DAYS = 90

# Severity rank for attention-queue ordering — lower number sorts first.
# This is the one and only place ordering is decided; it is a fixed,
# readable table, not a weighted/learned score. ENVIRONMENT_BLOCKED and
# SUITE_EXECUTION_FAILURE (Packet UX-1 Part 2, Packet C) sort ahead of every
# test-case-level status: a release-assurance blocker at the environment or
# suite level affects every test that depends on it, not just one.
_SEVERITY_RANK = {
    "ENVIRONMENT_BLOCKED": 0,
    "SUITE_EXECUTION_FAILURE": 1,
    "UNKNOWN_REQUIRES_REVIEW": 2,
    "FAILED_EVIDENCE": 3,
    "REGRESSED_EVIDENCE": 4,
    "STALE_EVIDENCE": 5,
    "DESIGNED_NOT_EXECUTED": 6,
    "NO_DESIGNED_COVERAGE": 7,
    "PARTIAL_EVIDENCE": 8,
    "UNVERIFIED": 9,
    "CURRENT_PASSING_EVIDENCE": 10,
}

# Same 14-day/expired/unapproved/inactive rule static/portal.js's
# _automationRenderEnvironmentReadiness() already uses in the Automation
# Operations readiness panel (Packet A) — one rule, two surfaces, not a
# second independently-drifting threshold.
_ENVIRONMENT_APPROVAL_WARNING_DAYS = 14


async def get_release_assurance_attention_items(project_id: int) -> List[Dict]:
    """The release-assurance half of the attention queue that
    get_project_attention_queue() (test-case/requirement level, sync,
    KG-backed) cannot cover — environment blockers and automation-suite
    execution failures. Kept as a separate async function (rather than
    folded into get_project_attention_queue) because both underlying
    sources are async (core.database), while get_project_attention_queue
    is synchronous and run via asyncio.to_thread — merging the two lists
    is the caller's (app.py route) job, sorted by the shared _SEVERITY_RANK
    table so there is still exactly one ordering decision, not two."""
    import time as _time
    from core.database import list_environment_profiles, get_automation_suites

    items: List[Dict] = []
    now = _time.time()

    profiles = await list_environment_profiles(project_id, active_only=False)
    for p in profiles:
        reason = None
        if not p.get("is_active"):
            reason = f"{p['name']} is deactivated — no run here can become verified evidence"
        elif not p.get("approval_owner_id"):
            reason = f"{p['name']} is active but was never explicitly approved"
        elif p.get("approval_expires_at") and p["approval_expires_at"] < now:
            reason = f"{p['name']}'s approval expired"
        elif p.get("approval_expires_at") and (p["approval_expires_at"] - now) / 86400 <= _ENVIRONMENT_APPROVAL_WARNING_DAYS:
            days_left = round((p["approval_expires_at"] - now) / 86400)
            reason = f"{p['name']}'s approval expires in {days_left} day{'s' if days_left != 1 else ''}"
        if reason:
            items.append({"status": "ENVIRONMENT_BLOCKED", "reason": reason, "entity_type": "environment",
                           "entity_id": str(p["id"]), "name": p["name"], "release_exposure": True, "recency": 0})

    suites = await get_automation_suites(project_id)
    for s in suites:
        if s.get("execution_evidence") == "REAL_EXECUTION_FAILURE":
            items.append({"status": "SUITE_EXECUTION_FAILURE",
                           "reason": "Most recent real execution did not pass", "entity_type": "automation_suite",
                           "entity_id": str(s["id"]), "name": s["name"], "release_exposure": True,
                           "recency": s.get("last_run") or 0})
    return items


@dataclass
class EvidenceStatus:
    status: str
    entity_id: str
    entity_type: str
    name: str
    evidence: Dict = field(default_factory=dict)


def compute_test_case_evidence_status(tc_entity: dict, execution_rows: List[dict],
                                        has_conflicting_observations: bool,
                                        staleness_days: int = DEFAULT_STALENESS_DAYS,
                                        now: Optional[float] = None) -> EvidenceStatus:
    """execution_rows: all test_execution_records rows for this (job_id, tc_id),
    most-recent-first is NOT assumed — sorted here. has_conflicting_observations:
    precomputed via evidence_queries.find_conflicting_observations for this
    (job_id, tc_id) pair, passed in rather than re-queried per test case."""
    import time as _time
    now = now or _time.time()
    props = tc_entity.get("props", {})

    if has_conflicting_observations:
        status = "UNKNOWN_REQUIRES_REVIEW"
    elif not execution_rows:
        verified = bool(props.get("_meta", {}).get("verified"))
        status = "UNVERIFIED" if not verified else "DESIGNED_NOT_EXECUTED"
    else:
        latest = max(execution_rows, key=lambda r: r.get("executed_at") or 0)
        is_stale = (now - (latest.get("executed_at") or 0)) > (staleness_days * 86400)
        if latest.get("result") == "fail":
            status = "FAILED_EVIDENCE"
        elif is_stale:
            status = "STALE_EVIDENCE"
        elif latest.get("result") == "pass":
            status = "CURRENT_PASSING_EVIDENCE"
        else:  # blocked, or an unrecognized result value
            status = "PARTIAL_EVIDENCE"

    return EvidenceStatus(
        status=status, entity_id=tc_entity.get("id", ""), entity_type="test_case",
        name=tc_entity.get("name", ""),
        evidence={
            "execution_count": len(execution_rows),
            "latest_result": execution_rows[-1]["result"] if execution_rows else None,
            "latest_executed_at": max((r.get("executed_at") or 0) for r in execution_rows) if execution_rows else None,
            "has_conflicting_observations": has_conflicting_observations,
        },
    )


def _aggregate_child_statuses(child_statuses: List[str]) -> str:
    """Requirement/process-level status derived purely from its children's
    already-computed statuses — no independent re-derivation, so a
    requirement's status can never disagree with what its own test cases
    show."""
    if not child_statuses:
        return "NO_DESIGNED_COVERAGE"
    s = set(child_statuses)
    if "UNKNOWN_REQUIRES_REVIEW" in s:
        return "UNKNOWN_REQUIRES_REVIEW"
    if "FAILED_EVIDENCE" in s:
        return "FAILED_EVIDENCE"
    if s == {"CURRENT_PASSING_EVIDENCE"}:
        return "CURRENT_PASSING_EVIDENCE"
    if "STALE_EVIDENCE" in s:
        return "STALE_EVIDENCE"
    if s <= {"DESIGNED_NOT_EXECUTED", "UNVERIFIED"}:
        return "DESIGNED_NOT_EXECUTED"
    return "PARTIAL_EVIDENCE"


def compute_requirement_evidence_status(req_entity: dict, child_test_case_statuses: List[str]) -> EvidenceStatus:
    return EvidenceStatus(
        status=_aggregate_child_statuses(child_test_case_statuses),
        entity_id=req_entity.get("id", ""), entity_type="requirement",
        name=req_entity.get("name", ""),
        evidence={"child_test_case_count": len(child_test_case_statuses),
                  "child_statuses": child_test_case_statuses},
    )


def compute_process_evidence_status(process_entity: dict, child_requirement_statuses: List[str]) -> EvidenceStatus:
    return EvidenceStatus(
        status=_aggregate_child_statuses(child_requirement_statuses),
        entity_id=process_entity.get("id", ""), entity_type="process",
        name=process_entity.get("name", ""),
        evidence={"child_requirement_count": len(child_requirement_statuses),
                  "child_statuses": child_requirement_statuses,
                  "execution_summary": process_entity.get("props", {}).get("execution_summary")},
    )


def get_project_attention_queue(project_id: str, int_project_id: int,
                                  staleness_days: int = DEFAULT_STALENESS_DAYS,
                                  active_release: Optional[str] = None) -> List[Dict]:
    """Assembles findings from evidence_queries into one ordered list. Sort
    key is (severity_rank, has_release_exposure desc, recency asc) — fixed
    and documented, not a weighted score. int_project_id is the integer
    copilot_projects id test_execution_records uses; project_id is the
    string form the KG uses — both are needed because the two tables were
    built with different id types (see execution_records' bp_key docstring,
    core/database.py). active_release is optional (e.g. "26B") — release-
    exposure findings are skipped entirely when not supplied, rather than
    querying against a meaningless empty-string release."""
    items: List[Dict] = []

    if active_release:
        for tc in eq.find_release_impacted_without_evidence(project_id, active_release):
            items.append({"status": "DESIGNED_NOT_EXECUTED",
                           "reason": f"Release {active_release} impacted, no evidence", "entity_type": "test_case",
                           "entity_id": tc["id"], "name": tc.get("name", ""),
                           "release_exposure": True, "recency": 0})

    for row in eq.find_tests_with_only_failed_results(int_project_id):
        items.append({"status": "FAILED_EVIDENCE", "reason": "Every recorded execution failed",
                       "entity_type": "test_case", "entity_id": f"{row['job_id']}:{row['tc_id']}",
                       "name": row.get("tc_name", ""), "release_exposure": False,
                       "recency": row.get("last_attempt") or 0})

    for row in eq.find_regressed_tests(int_project_id):
        items.append({"status": "REGRESSED_EVIDENCE", "reason": "Passed previously, latest execution failed",
                       "entity_type": "test_case", "entity_id": f"{row['job_id']}:{row['tc_id']}",
                       "name": row.get("tc_name", ""), "release_exposure": False,
                       "recency": row.get("last_attempt") or 0})

    for row in eq.find_conflicting_observations(int_project_id):
        items.append({"status": "UNKNOWN_REQUIRES_REVIEW", "reason": "Manual/automated results disagree",
                       "entity_type": "test_case", "entity_id": f"{row['job_id']}:{row['tc_id']}",
                       "name": row.get("tc_name", ""), "release_exposure": False, "recency": 0})

    for row in eq.find_stale_evidence(int_project_id, staleness_days):
        items.append({"status": "STALE_EVIDENCE", "reason": f"No execution in {staleness_days}+ days",
                       "entity_type": "test_case", "entity_id": f"{row['job_id']}:{row['tc_id']}",
                       "name": row.get("tc_name", ""), "release_exposure": False,
                       "recency": row.get("last_run") or 0})

    for tc in eq.find_tests_never_executed(project_id):
        items.append({"status": "DESIGNED_NOT_EXECUTED", "reason": "Generated, never executed",
                       "entity_type": "test_case", "entity_id": tc["id"], "name": tc.get("name", ""),
                       "release_exposure": False, "recency": 0})

    for req in eq.find_requirements_without_tests(project_id):
        items.append({"status": "NO_DESIGNED_COVERAGE", "reason": "Requirement has no test case",
                       "entity_type": "requirement", "entity_id": req["id"], "name": req.get("name", ""),
                       "release_exposure": False, "recency": 0})

    items.sort(key=lambda i: (
        _SEVERITY_RANK.get(i["status"], 99),
        0 if i["release_exposure"] else 1,
        i["recency"],
    ))
    return items
