"""
Configuration execution and recovery (Phase 2.3), deterministic around FSCR
router sessions. No LLM decides whether anything runs.

prepare()   PLAN_APPROVED -> PREPARING. Fresh exact-name baseline read, then a
            write-enabled router session that follows Manage Departments through
            FSCR's validation and immutable preview until it reaches the side
            effect, which the tool boundary records instead of running.
            -> EXECUTION_APPROVAL_PENDING (or back to PLAN_APPROVED with the reason).
execute()   EXECUTION_APPROVED -> EXECUTING. Re-checks every approval binding against
            a fresh baseline and the artifacts on disk, claims the one-time
            idempotency marker, then QAVA (not the LLM) runs the exact approved
            command. Success needs FSCR's own acceptance output; anything else is
            OUTCOME_UNKNOWN. Writes are never retried.
reconcile() OUTCOME_UNKNOWN -> APPLIED_UNVERIFIED | FAILED | RECONCILIATION_REQUIRED,
            from a read-only session (exact-name read plus Data Loader status).
verify()    APPLIED_UNVERIFIED -> VERIFIED | PARTIAL | FAILED from a Fusion readback,
            recorded as config_readback checks. VERIFIED means the setup exists as
            approved; it is not proof that a business process works (Phase 3).
recover_interrupted_executions()  on app start: EXECUTING -> OUTCOME_UNKNOWN.

RUNBOOK_CREATE: FSCR blocks any data load until the project's Run Book is
active. If preparation stops at Run Book creation, that is approved and run
the same way, and the request returns to PLAN_APPROVED to prepare the load.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Optional

from core import config_change as cc
from core import fusion_environment as fe
from core.config_platform import store
from core.configuration_review import compare_target_to_actual
from core.fscr import session as fscr_session, session_tools as st
from core.verification_status import FAIL, NEEDS_MANUAL_VALIDATION, PASS

logger = logging.getLogger(__name__)

ALLOWED_OPERATIONS = {"DATA_LOAD", "RUNBOOK_CREATE"}
_ACCEPTED = re.compile(r"(initiated successfully|Data Load In Progress|RequestId|Content ID)", re.I)
_RUNBOOK_OK = re.compile(r"(run ?book .*(created|active)|runbook_control.*active)", re.I)


def _conn(request: dict) -> dict:
    conn = store.get_connection(request["project_id"], request["environment_id"])
    if not conn:
        raise cc.ChangeError("environment connection not found for this project")
    return conn


def _baseline(request: dict, conn: dict, user_id: int, **kw) -> dict:
    name = request["plan"]["target"].get("Name")
    return fe.snapshot_departments(request["project_id"], conn, user_id, name=name,
                                   change_request_id=request["id"], **kw)


def prepare(request: dict, user_id: int, **session_kw) -> dict:
    conn = _conn(request)
    if conn["tier"] not in fe.WRITE_TIERS:
        raise cc.ChangeError("writes are refused outside DEV and TEST environments")
    request = cc.transition(request, "PREPARING", user_id, "preparing through FSCR")
    try:
        return _prepare_after_transition(request, conn, user_id, **session_kw)
    except Exception as e:
        # PREPARING has no manual way out (it cannot be cancelled or re-prepared), so an
        # unexpected failure must not leave the request there. Preparation never runs a
        # Fusion side effect (the tool boundary only records it), so going back to
        # PLAN_APPROVED is always safe.
        logger.exception("preparation crashed")
        current = store.get_change_request(request["project_id"], request["id"])
        if current and current["state"] == "PREPARING":
            return cc.transition(current, "PLAN_APPROVED", user_id,
                                 f"preparation failed unexpectedly ({type(e).__name__}); nothing was run")
        raise


def _prepare_after_transition(request: dict, conn: dict, user_id: int, **session_kw) -> dict:
    base = _baseline(request, conn, user_id, **session_kw)
    if not base.get("ok"):
        return cc.transition(request, "PLAN_APPROVED", user_id, "baseline read failed: " + str(base.get("reason")))
    if base["rows"]:
        return cc.transition(request, "FAILED", user_id, "a department with this name now exists; nothing was run",
                             {"rows": base["rows"]})
    store._update("config_change_requests", "id=?", (request["id"],), {"baseline_snapshot_id": base["snapshot_id"]})

    pending = []
    plan = request["plan"]
    objective = {
        "purpose": "prepare_change",
        "change_request_id": request["id"],
        "request": ("Create one Department through the Manage Departments workflow (PER_MANAGE_DEPARTMENT), "
                    "using core.data-loader. Complete every validation and build the immutable preview and "
                    "preflight envelope, then submit for upload. QAVA will stop at the approval point and "
                    "record it; do not approve anything yourself. If the project workspace or its Run Book is "
                    "not ready, initialise the workspace and prepare the Run Book as the workflow requires."),
        "target_values": plan["target"],
        "scope": plan.get("scope", ""),
        "constraints": ["create only this one department", "do not change any other record",
                        "use only the values given; ask nothing from defaults the metadata does not confirm"],
    }
    out = fscr_session.run_session(request["project_id"], conn["environment_profile_id"], "prepare_change",
                                   objective, user_id, write_allowed=True, change_request_id=request["id"],
                                   on_side_effect=pending.append, **session_kw)
    request = store.get_change_request(request["project_id"], request["id"])
    if not pending:
        return cc.transition(request, "PLAN_APPROVED", user_id,
                             f"preparation ended without a pending operation ({out['status']}): {out['summary']}"[:500])
    cmd = pending[-1].to_dict()
    if cmd["operation"] not in ALLOWED_OPERATIONS:
        return cc.transition(request, "PLAN_APPROVED", user_id,
                             f"FSCR reached {cmd['operation']}, which this phase does not allow", cmd)
    return cc.record_pending_command(request, cmd, user_id)


def _current_files(ctx: st.SessionContext, cmd: dict) -> dict:
    out = {}
    for rel in (cmd.get("workspace_files") or {}):
        p = ctx.workspace / rel
        if p.is_file():
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _ctx(request: dict, record_session: int, runner=None) -> st.SessionContext:
    return st.SessionContext(project_id=request["project_id"], environment_id=request["environment_id"],
                             write_allowed=True, runner=runner,
                             record=lambda k, p: store.add_session_event(record_session, k, p))


def execute(request: dict, user_id: int, runner=None, **session_kw) -> dict:
    if request["state"] != "EXECUTION_APPROVED":
        raise cc.ChangeError("execution needs an approved request")
    conn = _conn(request)
    approval = store.latest_execution_approval(request["id"])
    if not approval:
        raise cc.ChangeError("no execution approval on record")
    cmd = request.get("pending_command") or {}

    base = _baseline(request, conn, user_id, **session_kw)
    if not base.get("ok"):
        raise cc.ChangeError("could not re-read the baseline: " + str(base.get("reason")))
    session_id = store.create_session(request["project_id"], request["environment_id"], "execute_approved",
                                      {"argv_sha256": cmd.get("argv_sha256")}, user_id, request["id"])
    ctx = _ctx(request, session_id, runner)
    problems = cc.approval_mismatches(request, approval, conn, base["sha256"], _current_files(ctx, cmd))
    if problems:
        store.finish_session(session_id, "BLOCKED", {"problems": problems})
        return cc.transition(request, "APPROVAL_EXPIRED", user_id, "; ".join(problems), {"problems": problems})
    if not store.claim_execution_attempt(request["id"], approval["id"], user_id):
        store.finish_session(session_id, "BLOCKED", {"problems": ["already attempted"]})
        raise cc.ChangeError("this approval has already been used for a write attempt; it is never retried")
    request = cc.transition(request, "EXECUTING", user_id, "running the approved command",
                            {"approval_id": approval["id"]})
    try:
        return _run_and_record(request, cmd, ctx, session_id, user_id)
    except Exception:
        # The write was claimed and may have run. If anything after that fails (database
        # error, lock) the request must not stay EXECUTING: nothing in the UI can move it
        # out of that state until the next restart. OUTCOME_UNKNOWN is the honest state:
        # reconcile from Fusion. (A no-op when the handlers below already moved it on.)
        logger.exception("execution bookkeeping failed after the write was claimed")
        if store.compare_and_set_state(request["id"], "EXECUTING", "OUTCOME_UNKNOWN"):
            store.add_change_event(request["id"], "EXECUTING", "OUTCOME_UNKNOWN", user_id,
                                   "the command may have run but its result could not be recorded; reconcile "
                                   "before anything else")
        raise


def _run_and_record(request: dict, cmd: dict, ctx: st.SessionContext, session_id: int, user_id: int) -> dict:
    try:
        result = st.run_approved_command(ctx, st.PendingCommand(**cmd))
    except st.ToolRefused as e:
        store.finish_session(session_id, "BLOCKED", {"refused": str(e)})
        return cc.transition(request, "OUTCOME_UNKNOWN", user_id, f"refused at run time: {e}")
    except Exception as e:  # the process may or may not have reached Fusion
        logger.exception("approved command crashed")
        store.finish_session(session_id, "FAILED", {"error": type(e).__name__})
        return cc.transition(request, "OUTCOME_UNKNOWN", user_id, f"execution interrupted: {type(e).__name__}")
    return _record_execution_result(request, cmd, result, session_id, user_id)


def _record_execution_result(request: dict, cmd: dict, result: dict, session_id: int, user_id: int) -> dict:
    store.finish_session(session_id, "COMPLETED" if result.get("exit_code") == 0 else "FAILED",
                         {k: result.get(k) for k in ("exit_code", "timed_out", "elapsed_s")})
    output = (result.get("stdout") or "") + "\n" + (result.get("stderr") or "")
    evidence = {"exit_code": result.get("exit_code"), "timed_out": result.get("timed_out"),
                "output_tail": output[-3000:], "session_id": session_id}
    if cmd["operation"] == "RUNBOOK_CREATE":
        if result.get("exit_code") == 0 and _RUNBOOK_OK.search(output):
            return cc.transition(request, "PLAN_APPROVED", user_id,
                                 "Run Book created; prepare again for the data load", evidence)
        return cc.transition(request, "OUTCOME_UNKNOWN", user_id, "Run Book outcome not confirmed", evidence)
    if result.get("exit_code") == 0 and not result.get("timed_out") and _ACCEPTED.search(output):
        return cc.transition(request, "APPLIED_UNVERIFIED", user_id, "Fusion accepted the data load", evidence)
    return cc.transition(request, "OUTCOME_UNKNOWN", user_id,
                         "outcome not confirmed by FSCR output; reconciling before anything else", evidence)


def reconcile(request: dict, user_id: int, **session_kw) -> dict:
    if request["state"] not in ("OUTCOME_UNKNOWN", "RECONCILIATION_REQUIRED"):
        raise cc.ChangeError("nothing to reconcile")
    conn = _conn(request)
    read = _baseline(request, conn, user_id, **session_kw)
    if read.get("ok") and read["rows"]:
        if request["state"] == "RECONCILIATION_REQUIRED":
            return cc.transition(request, "APPLIED_UNVERIFIED", user_id, "record found in Fusion", read)
        return cc.transition(request, "APPLIED_UNVERIFIED", user_id, "reconciled: record found in Fusion",
                             {"snapshot_id": read["snapshot_id"]})
    if request["state"] == "RECONCILIATION_REQUIRED":
        return request  # still unresolved; a human decides via resolve_reconciliation()
    return cc.transition(request, "RECONCILIATION_REQUIRED", user_id,
                         "record not found yet; the load may still be running or may have failed. A human must "
                         "check the Data Loader status before anything else is done.",
                         {"read_ok": read.get("ok"), "reason": read.get("reason")})


def resolve_reconciliation(request: dict, user_id: int, outcome: str, note: str) -> dict:
    if request["state"] != "RECONCILIATION_REQUIRED" or outcome not in ("APPLIED_UNVERIFIED", "FAILED"):
        raise cc.ChangeError("invalid reconciliation decision")
    if len((note or "").strip()) < 10:
        raise cc.ChangeError("record what was checked (at least 10 characters)")
    return cc.transition(request, outcome, user_id, f"human reconciliation: {note.strip()}")


def verify(request: dict, user_id: int, **session_kw) -> dict:
    if request["state"] != "APPLIED_UNVERIFIED":
        raise cc.ChangeError("verification needs an applied request")
    conn = _conn(request)
    read = _baseline(request, conn, user_id, **session_kw)
    if not read.get("ok"):
        store.add_check(request["project_id"], request["id"], "config_readback", "Department readback",
                        NEEDS_MANUAL_VALIDATION, executed=False, note=str(read.get("reason")))
        return request
    target = request["plan"]["target"]
    rows = read["rows"]
    row = rows[0] if len(rows) == 1 else None
    if len(rows) > 1:
        store.add_check(request["project_id"], request["id"], "config_readback", "Department uniqueness", FAIL,
                        executed=True, expected={"rows": 1}, actual={"rows": len(rows)},
                        evidence_ref=f"snapshot:{read['snapshot_id']}", note="more than one record with this name")
        return cc.transition(request, "PARTIAL", user_id, "duplicate records found on readback")
    results = compare_target_to_actual(target, row)
    for r in results:
        store.add_check(request["project_id"], request["id"], "config_readback", f"Department.{r['field']}",
                        r["status"], executed=r["status"] in (PASS, FAIL),
                        expected={"value": r["expected"]}, actual={"value": r["actual"]},
                        evidence_ref=f"snapshot:{read['snapshot_id']}", note=r["note"])
    if row is None:
        return request  # not visible yet; stays APPLIED_UNVERIFIED, verify again later
    from core.config_platform.kg_sync import sync_change
    statuses = {r["status"] for r in results}
    if statuses == {PASS}:
        out = cc.transition(request, "VERIFIED", user_id, "Fusion readback matches the approved target")
    else:
        out = cc.transition(request, "PARTIAL", user_id, "Fusion readback differs from the approved target",
                            {"results": results})
    sync_change(request["project_id"], request["id"])
    return out


def recover_interrupted_executions() -> int:
    """On app start, a request still EXECUTING was interrupted mid-write.
    It is never resumed: it becomes OUTCOME_UNKNOWN for reconciliation.

    A request still PREPARING was interrupted before any approval existed and before
    anything could have run (preparation only records side effects), and PREPARING has
    no manual way out; it goes back to PLAN_APPROVED so it can be prepared again. The
    return value counts only the EXECUTING recoveries."""
    n = 0
    for r in store.requests_in_state("EXECUTING"):
        if store.compare_and_set_state(r["id"], "EXECUTING", "OUTCOME_UNKNOWN"):
            store.add_change_event(r["id"], "EXECUTING", "OUTCOME_UNKNOWN", None,
                                   "application restarted during execution; reconcile before anything else")
            n += 1
    for r in store.requests_in_state("PREPARING"):
        if store.compare_and_set_state(r["id"], "PREPARING", "PLAN_APPROVED"):
            store.add_change_event(r["id"], "PREPARING", "PLAN_APPROVED", None,
                                   "application restarted during preparation; nothing had been run; prepare again")
            logger.warning("change request %s was mid-preparation at shutdown; back to PLAN_APPROVED", r["id"])
    return n
