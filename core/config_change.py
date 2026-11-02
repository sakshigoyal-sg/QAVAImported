"""
Configuration change requests (Phase 2.1): plan validation, the state machine
and the two approvals.

    DRAFT -> PLAN_PROPOSED -> PLAN_APPROVED -> PREPARING -> EXECUTION_APPROVAL_PENDING
      -> EXECUTION_APPROVED -> EXECUTING -> APPLIED_UNVERIFIED -> VERIFIED | PARTIAL | FAILED
    side states: OUTCOME_UNKNOWN, RECONCILIATION_REQUIRED, APPROVAL_EXPIRED, REJECTED, CANCELLED

Plan approval covers the business change: scope, target values and the
requirement (or recorded decision) behind every value. Execution approval is
separate and binds the exact thing that will run: environment and instance
fingerprint, operation, the recorded command's hash, the bytes of every
workspace artifact it references (FSCR's preflight envelope, which itself binds
the source/DAT/ZIP hashes), the FSCR commit and the baseline snapshot. Any of
those changing, or the time limit passing, expires it.

Every transition is a compare-and-set plus an append-only event
(config_change_events), so two concurrent clicks cannot both move a request.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from typing import Dict, List, Optional, Tuple

from core.config_platform import store
from core.design_extraction import conflict_key
from core.fscr import paths, registry

TRANSITIONS = {
    "DRAFT": {"PLAN_PROPOSED", "CANCELLED"},
    "PLAN_PROPOSED": {"PLAN_APPROVED", "REJECTED", "CANCELLED", "DRAFT"},
    "PLAN_APPROVED": {"PREPARING", "CANCELLED"},
    "PREPARING": {"EXECUTION_APPROVAL_PENDING", "PLAN_APPROVED", "FAILED"},
    "EXECUTION_APPROVAL_PENDING": {"EXECUTION_APPROVED", "REJECTED", "CANCELLED", "APPROVAL_EXPIRED"},
    "EXECUTION_APPROVED": {"EXECUTING", "APPROVAL_EXPIRED", "CANCELLED"},
    "APPROVAL_EXPIRED": {"PREPARING", "CANCELLED"},
    "EXECUTING": {"APPLIED_UNVERIFIED", "OUTCOME_UNKNOWN", "FAILED", "PLAN_APPROVED"},
    "OUTCOME_UNKNOWN": {"APPLIED_UNVERIFIED", "FAILED", "RECONCILIATION_REQUIRED"},
    "RECONCILIATION_REQUIRED": {"APPLIED_UNVERIFIED", "FAILED"},
    "APPLIED_UNVERIFIED": {"VERIFIED", "PARTIAL", "FAILED", "OUTCOME_UNKNOWN"},
}
TERMINAL = {"VERIFIED", "PARTIAL", "FAILED", "REJECTED", "CANCELLED"}

REVERSIBILITY = {
    ("PER_MANAGE_DEPARTMENT", "CREATE"): (
        "CONDITIONALLY_REVERSIBLE",
        "FSCR supports no rollback, and a Department's logical record cannot be deleted. If the created "
        "department must be undone: (1) read it back by exact name to confirm what was created; "
        "(2) raise a new change request to inactivate it through the same Manage Departments workflow, "
        "effective from its start date; (3) the original record stays in history. The pre-change baseline "
        "for this name is stored with this request.",
    ),
}
MANDATORY_FIELDS = {("PER_MANAGE_DEPARTMENT", "CREATE"): ("Name", "EffectiveStartDate")}
_EXECUTABLE_STATUSES = {"confirmed"}


class ChangeError(ValueError):
    pass


def approval_ttl() -> int:
    return int(os.environ.get("CONFIG_EXECUTION_APPROVAL_TTL_SECONDS", "1800"))


def self_approval_allowed() -> bool:
    return os.environ.get("CONFIG_ALLOW_SELF_APPROVAL", "false").lower() == "true"


def plan_sha(plan: dict) -> str:
    return hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()


def _norm(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip().lower()


def _norm_value(v) -> str:
    s = _norm(v)
    m = re.match(r"^(\d{4})[/-](\d{2})[/-](\d{2})$", s)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else s


# ── plan validation ────────────────────────────────────────────────────────────

def validate_plan(project_id: int, plan: dict, snapshot: Optional[dict]) -> Dict[str, List[str]]:
    """Deterministic checks a plan must pass before it can be proposed.
    Returns {"blockers": [...], "manual": [...]} — any blocker stops it."""
    blockers: List[str] = []
    task, op = plan.get("task_code", ""), plan.get("operation", "")
    if not registry.is_executable(task, op):
        blockers.append(f"{task or '?'} {op or '?'} is not an executable operation in this phase; handle it as MANUAL")
    target = plan.get("target") or {}
    for f in MANDATORY_FIELDS.get((task, op), ()):
        if not str(target.get(f) or "").strip():
            blockers.append(f"missing required value: {f}")
    reqs = {r["id"]: r for r in store.list_requirements(project_id)}
    sources = plan.get("field_sources") or {}
    for field, value in target.items():
        src = sources.get(field) or {}
        if src.get("decision_id"):
            d = store._one("SELECT * FROM design_decisions WHERE project_id=? AND id=?",
                           (project_id, src["decision_id"]))
            if not d:
                blockers.append(f"{field}: cited decision not found")
            elif _norm_value(d["chosen_value"]) != _norm_value(value):
                blockers.append(f"{field}: value differs from the recorded decision")
            continue
        r = reqs.get(src.get("requirement_id"))
        if not r:
            blockers.append(f"{field}: no source requirement or recorded decision")
            continue
        if not r.get("quote") or (r.get("page") is None and not r.get("section_path")):
            blockers.append(f"{field}: source requirement has no valid provenance")
        if r["status"] not in _EXECUTABLE_STATUSES:
            decision = decision_for(project_id, r, reqs.values())
            if not decision:
                blockers.append(f"{field}: source requirement is {r['status']}; record an authorised decision first")
                continue
            if _norm_value(decision["chosen_value"]) != _norm_value(value):
                blockers.append(f"{field}: value differs from the recorded decision for this {r['status']}")
            continue
        if r.get("expected_value") and _norm_value(r["expected_value"]) != _norm_value(value):
            blockers.append(f"{field}: value differs from the approved design ({r['expected_value']!r}); "
                            "record an authorised decision to change it")
    if snapshot is None:
        blockers.append("no configuration snapshot: read current Departments from the environment first")
    else:
        name = _norm(target.get("Name"))
        for row in snapshot.get("rows") or []:
            row_name = _norm(row.get("Name") or row.get("name") or row.get("DepartmentName"))
            if name and row_name == name:
                blockers.append(f"a department named {target.get('Name')!r} already exists; this would duplicate it")
    manual = [m.get("text", "") for m in plan.get("manual_items") or [] if isinstance(m, dict)]
    return {"blockers": blockers, "manual": manual}


def decision_for(project_id: int, req: dict, all_reqs) -> Optional[dict]:
    """Latest recorded decision covering this requirement: decided on it
    directly, or on any requirement in the same conflict group (a conflict is
    one decision, whichever side it was recorded against)."""
    members = [req] + [m for m in all_reqs if req.get("conflict_group") and m.get("conflict_group") == req["conflict_group"]]
    keys = {f"req:{m['id']}" for m in members} | {k for k in (conflict_key(m) for m in members) if k}
    found = [d for d in (store.latest_decision(project_id, k) for k in keys) if d]
    return max(found, key=lambda d: d["id"]) if found else None


# ── state machine ──────────────────────────────────────────────────────────────

def transition(request: dict, new_state: str, actor_id: Optional[int], note: str = "",
               payload: Optional[dict] = None, **values) -> dict:
    cur = request["state"]
    if new_state not in TRANSITIONS.get(cur, set()):
        raise ChangeError(f"cannot move from {cur} to {new_state}")
    if not store.compare_and_set_state(request["id"], cur, new_state, **values):
        raise ChangeError("the request changed state concurrently; reload and retry")
    store.add_change_event(request["id"], cur, new_state, actor_id, note, payload)
    return store.get_change_request(request["project_id"], request["id"])


def create_request(project_id: int, environment_id: int, title: str, plan: dict, requested_by: int) -> dict:
    task, op = plan.get("task_code", ""), plan.get("operation", "")
    rev, recovery = REVERSIBILITY.get((task, op), ("IRREVERSIBLE_OR_UNKNOWN", "No recovery procedure is defined."))
    rid = store.create_change_request({
        "project_id": project_id, "environment_id": environment_id, "title": title[:200],
        "task_code": task, "operation": op, "plan_json": json.dumps(plan), "plan_sha256": plan_sha(plan),
        "state": "DRAFT", "reversibility": rev, "recovery_procedure": recovery, "requested_by": requested_by,
    })
    store.add_change_event(rid, "", "DRAFT", requested_by, "created")
    return store.get_change_request(project_id, rid)


def propose(request: dict, actor_id: int, snapshot: Optional[dict]) -> Tuple[dict, dict]:
    result = validate_plan(request["project_id"], request["plan"], snapshot)
    if request["reversibility"] == "IRREVERSIBLE_OR_UNKNOWN":
        result["blockers"].append("operation is irreversible or has no recovery procedure; refused in this phase")
    if result["blockers"]:
        store.add_change_event(request["id"], request["state"], request["state"], actor_id,
                               "proposal blocked", result)
        return request, result
    return transition(request, "PLAN_PROPOSED", actor_id, "plan validated", result,
                      baseline_snapshot_id=snapshot["id"]), result


def approve_plan(request: dict, approver_id: int, note: str = "") -> dict:
    if approver_id == request["requested_by"] and not self_approval_allowed():
        raise ChangeError("the requester cannot approve their own change")
    if plan_sha(request["plan"]) != request["plan_sha256"]:
        raise ChangeError("plan changed after it was proposed")
    return transition(request, "PLAN_APPROVED", approver_id, note or "plan approved",
                      {"plan_sha256": request["plan_sha256"]}, plan_approved_by=approver_id)


# ── execution approval ─────────────────────────────────────────────────────────

def record_pending_command(request: dict, cmd: dict, actor_id: Optional[int]) -> dict:
    return transition(request, "EXECUTION_APPROVAL_PENDING", actor_id, f"FSCR prepared {cmd['operation']}",
                      {"argv_sha256": cmd["argv_sha256"], "workspace_files": cmd["workspace_files"]},
                      pending_command_json=json.dumps(cmd))


def approve_execution(request: dict, approver_id: int, conn: dict, baseline_sha256: str) -> dict:
    if request["state"] != "EXECUTION_APPROVAL_PENDING":
        raise ChangeError("nothing is awaiting execution approval")
    if approver_id == request["requested_by"] and not self_approval_allowed():
        raise ChangeError("the requester cannot approve execution of their own change")
    if conn.get("tier") not in ("DEV", "TEST"):
        raise ChangeError("writes are refused outside DEV and TEST environments")
    cmd = request.get("pending_command") or {}
    now = time.time()
    aid = store.create_execution_approval({
        "request_id": request["id"], "approver_id": approver_id, "environment_id": request["environment_id"],
        "instance_fingerprint": conn.get("instance_fingerprint") or "", "operation": cmd.get("operation", ""),
        "task_code": request["task_code"], "argv_sha256": cmd.get("argv_sha256", ""),
        "workspace_files_json": json.dumps(cmd.get("workspace_files") or {}, sort_keys=True),
        "fscr_commit": paths.PINNED_COMMIT, "baseline_sha256": baseline_sha256,
        "approved_at": now, "expires_at": now + approval_ttl(),
    })
    return transition(request, "EXECUTION_APPROVED", approver_id, "execution approved",
                      {"approval_id": aid, "expires_at": now + approval_ttl()})


def approval_mismatches(request: dict, approval: dict, conn: dict, baseline_sha256: str,
                        current_files: Dict[str, str]) -> List[str]:
    """Why an execution approval no longer covers what would run. Empty = valid."""
    cmd = request.get("pending_command") or {}
    out = []
    if time.time() > approval["expires_at"]:
        out.append("approval expired")
    if approval["instance_fingerprint"] != (conn.get("instance_fingerprint") or ""):
        out.append("environment fingerprint changed")
    if approval["fscr_commit"] != paths.PINNED_COMMIT:
        out.append("FSCR commit changed")
    if approval["argv_sha256"] != cmd.get("argv_sha256"):
        out.append("command changed")
    if json.loads(approval["workspace_files_json"]) != dict(cmd.get("workspace_files") or {}):
        out.append("approved artifact set changed")
    for rel, sha in (cmd.get("workspace_files") or {}).items():
        if current_files.get(rel) != sha:
            out.append(f"artifact changed: {rel}")
    if approval["baseline_sha256"] != baseline_sha256:
        out.append("Fusion baseline changed since approval")
    if conn.get("tier") not in ("DEV", "TEST"):
        out.append("environment is not DEV/TEST")
    return out
