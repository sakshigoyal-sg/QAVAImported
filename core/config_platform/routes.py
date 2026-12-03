"""
HTTP routes for the configuration execution platform, mounted by app.py with
app.include_router(router). Thin layer over core/config_platform/store.py,
core/design_extraction.py, core/fusion_environment.py, core/config_change.py,
core/config_execution.py, agent/config_assistant.py, core/config_testing.py,
core/integration_readiness.py and core/implementation_readiness.py.

Access:
- Setup (Fusion connections): platform administrators only (require_privileged).
- Project routes: the project must be visible to the caller
  (get_project_for_user), plus a permission per action:
  PLAN_CONFIG_CHANGE (analyst+) to upload documents, chat and draft plans;
  APPROVE_CONFIG_CHANGE (org_admin+) for plan approval and design decisions;
  APPLY_CONFIG_CHANGE (org_admin+) for execution approval and anything that
  starts a write-enabled FSCR session. Visibility rather than ownership is
  used so a second person can approve (segregation of duties is enforced in
  core/config_change.py).
- Every Fusion-touching action also passes core/capability_gate.authorize_config_action.

Long FSCR sessions run as background tasks; the UI follows them through the
change request's events and the session event log, never a simulated bar.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse, Response
from pydantic import BaseModel, Field

import core.database as _db
from core import config_change as cc
from core import config_execution as cx
from core import config_testing, design_extraction as dx, fusion_environment as fe
from core import implementation_readiness as ir, integration_readiness as irr
from core.audit import AuditEvent, audit_log
from core.auth import get_current_user
from core.capability_gate import authorize_config_action
from core.config_platform import store
from core.fscr import paths, registry
from core.rbac import Permission, has_project_permission, is_privileged_user, require_privileged

logger = logging.getLogger(__name__)
router = APIRouter()
_P = "/api/config-platform/projects/{project_id}"
MAX_DOC_MB = 25
MAX_WRITE_APPROVAL_DAYS = 365


def _int_field(body: Optional[dict], name: str, default: int) -> int:
    """An integer from a loose JSON body, or 422. (int(x) on user JSON raised
    ValueError/TypeError, which surfaced as a 500.)"""
    value = (body or {}).get(name, default)
    if isinstance(value, bool):
        raise HTTPException(422, f"{name} must be a whole number")
    try:
        return int(value)
    except (TypeError, ValueError) as _err:
        raise HTTPException(422, f"{name} must be a whole number") from _err


def _exec_enabled() -> bool:
    return os.environ.get("ENABLE_CONFIG_EXECUTION", "false").lower() == "true"


async def _project(project_id: int, user: dict, perm: Optional[Permission] = None) -> dict:
    project = await _db.get_project_for_user(project_id, user)
    if not project:
        raise HTTPException(404, "Project not found")
    # VAPT-008: an explicit member acts with the lower of the account role and
    # the membership role, never with the bare account role.
    await _db.attach_effective_role(project, user)
    if perm and not has_project_permission(user, project, perm):
        raise HTTPException(403, f"'{perm.value}' is required for this action")
    return project


async def write_approval_problem(profile: dict) -> Optional[str]:
    """Extra conditions on the environment approval behind a Fusion WRITE, beyond
    capability_gate.authorize_config_action. Returns why not, or None.

    The documented model is that a platform administrator approves an environment
    for writes, for a bounded period (approve_connection, 1-365 days). But
    POST /api/copilot/projects/{id}/environments/{profile_id}/approve also accepts
    any project owner with APPROVE_AUTOMATION and an arbitrary - or missing - expiry,
    and the capability gate alone treats "no expiry" as "never lapses". Checked here,
    at the one place every write passes, rather than trusting whichever route
    recorded the approval."""
    exp = profile.get("approval_expires_at")
    if isinstance(exp, bool) or not isinstance(exp, (int, float)) or exp <= 0:
        return ("the environment approval has no valid expiry; a platform administrator must approve it "
                "again on the Setup page")
    if exp > time.time() + (MAX_WRITE_APPROVAL_DAYS + 1) * 86400:
        return (f"the environment approval runs longer than the {MAX_WRITE_APPROVAL_DAYS}-day maximum; "
                "a platform administrator must approve it again on the Setup page")
    approver = await _db.get_user_by_id(profile.get("approval_owner_id") or 0)
    if not approver or not is_privileged_user(approver):
        return ("the environment was not approved by a platform administrator; approve it on the "
                "Setup page")
    return None


async def _gate(project_id: int, environment_id: int, action: str, user: dict) -> dict:
    profile = await _db.get_environment_profile(project_id, environment_id)
    conn = store.get_connection(project_id, environment_id)
    if not profile:
        raise HTTPException(404, "Environment not found for this project")
    perm = Permission.APPLY_CONFIG_CHANGE if action == "config_write" else Permission.PLAN_CONFIG_CHANGE
    project = await _db.get_project_for_user(project_id, user)
    if not project:
        raise HTTPException(404, "Project not found")
    await _db.attach_effective_role(project, user)
    r = authorize_config_action(profile, conn, action, has_project_permission(user, project, perm),
                                _exec_enabled())
    if not r.ok:
        raise HTTPException(403, r.reason)
    # VAPT-011: reads of a live Fusion pod need the same platform-administrator,
    # bounded approval as writes. Checked for every action class, at the one
    # place every Fusion action passes.
    problem = await write_approval_problem(profile)
    if problem:
        raise HTTPException(403, problem)
    return conn


def _request(project_id: int, request_id: int) -> dict:
    r = store.get_change_request(project_id, request_id)
    if not r:
        raise HTTPException(404, "Change request not found")
    return r


async def _bg(fn, *args, **kw):
    try:
        await asyncio.to_thread(fn, *args, **kw)
    except cc.ChangeError as e:
        logger.warning("config platform background step refused: %s", e)
    except Exception:
        logger.exception("config platform background step failed")


# ── Setup: Fusion connections (platform administrators) ────────────────────────

class ConnectionCreate(BaseModel):
    project_id: int
    environment_name: str
    tier: str
    pod_url: str
    oauth_client_id: str
    iam_domain_url: str = ""
    scopes: Dict[str, str] = Field(default_factory=dict)


@router.get("/api/config-platform/fscr")
async def fscr_status(user: dict = Depends(get_current_user)):
    return {"ready": fe.fscr_ready() is None, "problem": fe.fscr_ready(), "pinned_commit": paths.PINNED_COMMIT,
            "skills": len(registry.get_registry()), "executable_operations":
                [{"task_code": t, "operation": o} for t, o in sorted(registry.EXECUTABLE_OPERATIONS)],
            "config_execution_enabled": _exec_enabled()}


@router.get("/api/config-platform/connections")
async def list_all_connections(user: dict = Depends(require_privileged())):
    out = []
    # SEC-041: a privileged account that is not super_admin (the demo accounts)
    # sees only connections of projects it can see, like every other route.
    visible = None if user.get("role") == "super_admin" else \
        {int(p["id"]) for p in await _db.get_visible_projects(user)}
    for c in store.list_connections():
        if visible is not None and int(c["project_id"]) not in visible:
            continue
        c.pop("last_preflight_json", None)
        c["login_state"] = fe.login_status(c)
        out.append(c)
    return {"connections": out}


@router.post("/api/config-platform/connections", status_code=201)
async def create_connection(body: ConnectionCreate, user: dict = Depends(require_privileged())):
    project = await _db.get_project_for_user(body.project_id, user)
    if not project:
        raise HTTPException(404, "Project not found")
    try:
        clean = fe.validate_registration(body.tier, body.environment_name, body.pod_url, body.oauth_client_id,
                                         body.scopes)
        iam = fe.validate_https_url(body.iam_domain_url, "Identity domain URL") if body.iam_domain_url else ""
    except fe.ConnectionError_ as e:
        raise HTTPException(422, str(e)) from e
    level = "L4" if body.tier in fe.WRITE_TIERS else "L2"
    classes = ["config_read", "config_write"] if level == "L4" else ["config_read"]
    profile = await _db.create_environment_profile(
        project_id=body.project_id, organization_id=project.get("org_id"), name=body.environment_name,
        environment_type=body.tier.lower(), oracle_base_url=clean["pod_url"], oracle_release="",
        credential_ref=f"fscr-pkce:{body.environment_name}", capability_level=level, allowed_adapter="fscr",
        allowed_action_classes=classes, created_by=user["id"])
    conn = store.create_connection(profile["id"], body.project_id, body.tier, body.environment_name,
                                   clean["pod_url"], iam, body.oauth_client_id.strip(), "", clean["scopes"],
                                   user["id"])
    audit_log(AuditEvent.FUSION_CONNECTION_REGISTER, user_id=user["id"], project_id=str(body.project_id),
              resource_id=str(profile["id"]), metadata={"tier": body.tier, "pod_url": clean["pod_url"]})
    return {"environment_profile": profile, "connection": conn}


def _conn_or_404(project_id: int, env_id: int) -> dict:
    c = store.get_connection(project_id, env_id)
    if not c:
        raise HTTPException(404, "Connection not found")
    return c


@router.post(_P + "/connections/{env_id}/approve")
async def approve_connection(project_id: int, env_id: int, body: dict, user: dict = Depends(require_privileged())):
    days = _int_field(body, "days", 90)
    if not 1 <= days <= MAX_WRITE_APPROVAL_DAYS:
        raise HTTPException(422, f"approval must be 1 to {MAX_WRITE_APPROVAL_DAYS} days")
    await _project(project_id, user)  # SEC-041: a platform admin still needs to see the project
    _conn_or_404(project_id, env_id)
    profile = await _db.approve_environment_profile(project_id=project_id, profile_id=env_id,
                                                    approval_owner_id=user["id"],
                                                    approval_expires_at=time.time() + days * 86400)
    audit_log(AuditEvent.ENVIRONMENT_PROFILE_APPROVE, user_id=user["id"], project_id=str(project_id),
              resource_id=str(env_id), metadata={"days": days})
    return profile


@router.post(_P + "/connections/{env_id}/connect")
async def connect(project_id: int, env_id: int, user: dict = Depends(require_privileged())):
    await _project(project_id, user)  # SEC-041
    c = _conn_or_404(project_id, env_id)
    enrolled = await asyncio.to_thread(fe.enroll_trust, c)
    if not enrolled.get("ok") and "already" not in (enrolled.get("output") or "").lower():
        return {"ok": False, "step": "enroll", **enrolled}
    started = fe.start_login(c)
    store.update_connection(project_id, env_id, connection_state="LOGIN_IN_PROGRESS", connected_by=user["id"])
    audit_log(AuditEvent.FUSION_CONNECTION_CONNECT, user_id=user["id"], project_id=str(project_id),
              resource_id=str(env_id))
    return {"step": "login", **started}


@router.get(_P + "/connections/{env_id}/status")
async def connection_status(project_id: int, env_id: int, user: dict = Depends(require_privileged())):
    await _project(project_id, user)  # SEC-041
    c = _conn_or_404(project_id, env_id)
    state = fe.login_status(c)
    if state != c["connection_state"]:
        values = {"connection_state": state}
        if state == "CONNECTED" and not c.get("connected_at"):
            values["connected_at"] = time.time()
        store.update_connection(project_id, env_id, **values)
    c = store.get_connection(project_id, env_id)
    return {"connection": c, "login_state": state}


@router.post(_P + "/connections/{env_id}/preflight")
async def preflight(project_id: int, env_id: int, bg: BackgroundTasks, user: dict = Depends(require_privileged())):
    await _project(project_id, user)  # SEC-041
    c = await _gate(project_id, env_id, "config_read", user)
    bg.add_task(_bg, fe.run_preflight, project_id, c, user["id"])
    audit_log(AuditEvent.FUSION_PREFLIGHT, user_id=user["id"], project_id=str(project_id), resource_id=str(env_id))
    return {"started": True}


@router.post(_P + "/connections/{env_id}/disconnect")
async def disconnect(project_id: int, env_id: int, user: dict = Depends(require_privileged())):
    await _project(project_id, user)  # SEC-041
    c = _conn_or_404(project_id, env_id)
    fe.disconnect(c)
    store.update_connection(project_id, env_id, connection_state="NOT_CONNECTED", disconnected_by=user["id"],
                            disconnected_at=time.time(), instance_fingerprint="")
    audit_log(AuditEvent.FUSION_CONNECTION_DISCONNECT, user_id=user["id"], project_id=str(project_id),
              resource_id=str(env_id))
    return {"ok": True}


# ── Project: environments, snapshots ───────────────────────────────────────────

@router.get(_P + "/environments")
async def project_environments(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    out = []
    for c in store.list_connections(project_id):
        out.append({k: c[k] for k in ("environment_profile_id", "environment_name", "tier", "pod_url",
                                      "fusion_release", "maintenance_pack", "connection_state")}
                   | {"preflight_passed": bool(c["instance_fingerprint"])})
    return {"environments": out}


@router.post(_P + "/snapshots")
async def take_snapshot(project_id: int, body: dict, bg: BackgroundTasks, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.PLAN_CONFIG_CHANGE)
    env_id = _int_field(body, "environment_id", 0)
    c = await _gate(project_id, env_id, "config_read", user)
    bg.add_task(_bg, fe.snapshot_departments, project_id, c, user["id"])
    audit_log(AuditEvent.CONFIG_SNAPSHOT, user_id=user["id"], project_id=str(project_id), resource_id=str(env_id))
    return {"started": True}


@router.get(_P + "/snapshots/latest")
async def latest_snapshot(project_id: int, environment_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    s = store.latest_snapshot(project_id, environment_id, fe.DEPARTMENT_TASK)
    return {"snapshot": s and {k: s[k] for k in ("id", "task_code", "rows", "sha256", "captured_at", "session_id")}}


@router.get(_P + "/sessions")
async def sessions(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return {"sessions": [{k: s[k] for k in ("id", "purpose", "status", "change_request_id", "started_at",
                                            "ended_at")} | {"summary": (s.get("result") or {}).get("summary", "")}
                         for s in store.list_sessions(project_id)]}


@router.get(_P + "/sessions/{session_id}/events")
async def session_events(project_id: int, session_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    if not store.get_session(project_id, session_id):
        raise HTTPException(404, "Session not found")
    return {"events": [{"kind": e["kind"], "payload": e["payload"], "at": e["at"]}
                       for e in store.list_session_events(project_id, session_id)]}


# ── Project: design documents, requirements, decisions, integrations ───────────

@router.post(_P + "/design-documents", status_code=202)
async def upload_design_document(project_id: int, bg: BackgroundTasks, file: UploadFile = File(...),
                                 doc_type: str = Form(...), title: str = Form(...), version: str = Form("1"),
                                 user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.PLAN_CONFIG_CHANGE)
    if doc_type not in dx.DOC_TYPES:
        raise HTTPException(422, f"doc_type must be one of {dx.DOC_TYPES}")
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in (".pdf", ".docx", ".md", ".txt"):
        raise HTTPException(422, "upload a PDF, DOCX, MD or TXT design document")
    data = await file.read(MAX_DOC_MB * 1024 * 1024 + 1)
    if len(data) > MAX_DOC_MB * 1024 * 1024:
        raise HTTPException(413, f"document is larger than {MAX_DOC_MB} MB")
    from core.security_utils import UnsafeUploadError, check_zip_bomb
    try:  # a .docx is a ZIP: refuse decompression bombs before python-docx opens it
        check_zip_bomb(data)
    except UnsafeUploadError as e:
        raise HTTPException(422, str(e)) from e
    from core.document_parser import parse_document_units
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(data)
        tmp_path = tmp.name
    try:
        units = await asyncio.to_thread(parse_document_units, tmp_path)
    except Exception as _err:
        raise HTTPException(422, "the document could not be read") from _err
    finally:
        os.unlink(tmp_path)
    doc = store.create_document(project_id, doc_type, title.strip()[:200], version.strip()[:20],
                                (file.filename or "")[:200], hashlib.sha256(data).hexdigest(), units, user["id"])
    bg.add_task(_bg, dx.extract_document, project_id, doc["id"], units, doc_type)
    audit_log(AuditEvent.DESIGN_DOCUMENT_UPLOAD, user_id=user["id"], project_id=str(project_id),
              resource_id=str(doc["id"]), metadata={"doc_type": doc_type, "title": title, "version": version})
    return {"document": {k: doc[k] for k in ("id", "doc_type", "title", "version", "page_count", "sha256")},
            "extraction": "started"}


@router.get(_P + "/design-documents")
async def list_design_documents(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return {"documents": store.list_documents(project_id)}


@router.get(_P + "/design-requirements")
async def list_design_requirements(project_id: int, status: Optional[str] = None, kind: Optional[str] = None,
                                   user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return {"requirements": store.list_requirements(project_id, status, kind)}


class DecisionIn(BaseModel):
    requirement_id: int
    chosen_value: str
    reason: str


@router.post(_P + "/design-decisions", status_code=201)
async def record_design_decision(project_id: int, body: DecisionIn, user: dict = Depends(get_current_user)):
    """Decide a conflict, assumption or open question. The decision key is
    derived on the server from the requirement (same key plan validation
    uses), never taken from the browser."""
    await _project(project_id, user, Permission.APPROVE_CONFIG_CHANGE)
    if len(body.reason.strip()) < 10:
        raise HTTPException(422, "give the reason for this decision (at least 10 characters)")
    req = next((r for r in store.list_requirements(project_id) if r["id"] == body.requirement_id), None)
    if not req:
        raise HTTPException(404, "Requirement not found")
    subject = dx.conflict_key(req) or f"req:{req['id']}"
    did = store.record_decision(project_id, subject, body.chosen_value.strip()[:500], body.reason.strip()[:2000],
                                user["id"], req["id"])
    audit_log(AuditEvent.DESIGN_DECISION_RECORDED, user_id=user["id"], project_id=str(project_id),
              resource_id=str(did), metadata={"subject_key": subject, "requirement_id": req["id"]})
    return {"decision_id": did, "subject_key": subject}


@router.get(_P + "/integrations")
async def integrations(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return {"integrations": irr.assess(project_id)}


@router.post(_P + "/integrations/check-connectivity")
async def integrations_connectivity(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.APPROVE_CONFIG_CHANGE)
    return {"integrations": await asyncio.to_thread(irr.assess, project_id, True)}


class TransactionResult(BaseModel):
    subject: str
    status: str
    evidence: str


@router.post(_P + "/integrations/transaction-result", status_code=201)
async def integrations_transaction(project_id: int, body: TransactionResult, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.APPROVE_CONFIG_CHANGE)
    try:
        cid = irr.record_transaction_result(project_id, body.subject, body.status, body.evidence, user["id"])
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return {"check_id": cid}


# ── Project: Configuration Assistant ───────────────────────────────────────────

class ChatIn(BaseModel):
    history: List[Dict[str, str]]


@router.post(_P + "/assistant/chat")
async def assistant_chat(project_id: int, body: ChatIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.PLAN_CONFIG_CHANGE)
    from agent import config_assistant
    env_ids = [c["environment_profile_id"] for c in store.list_connections(project_id)]
    try:
        return await asyncio.to_thread(config_assistant.chat, project_id, user["id"], body.history, env_ids)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


# ── Project: change requests ───────────────────────────────────────────────────

@router.get(_P + "/change-requests")
async def list_changes(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return {"change_requests": [{k: r[k] for k in ("id", "title", "state", "task_code", "operation",
                                                     "environment_id", "requested_by", "created_at", "updated_at")}
                                for r in store.list_change_requests(project_id)]}


@router.get(_P + "/change-requests/{request_id}")
async def get_change(project_id: int, request_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    r = _request(project_id, request_id)
    approval = store.latest_execution_approval(request_id)
    return {
        "change_request": {k: v for k, v in r.items() if not k.endswith("_json")},
        "events": store.list_change_events(project_id, request_id),
        "sessions": [{k: s[k] for k in ("id", "purpose", "status", "started_at", "ended_at")}
                     for s in store.list_sessions(project_id, request_id)],
        "execution_approval": approval and {k: approval[k] for k in (
            "id", "approver_id", "operation", "argv_sha256", "fscr_commit", "baseline_sha256",
            "instance_fingerprint", "approved_at", "expires_at")} | {"workspace_files": approval["workspace_files"]},
        "attempts": store.list_execution_attempts(request_id),
        "checks": store.list_checks(project_id, request_id),
        "baseline": r.get("baseline_snapshot_id") and store.get_snapshot(project_id, r["baseline_snapshot_id"]),
        "validation": cc.validate_plan(project_id, r["plan"],
                                       store.latest_snapshot(project_id, r["environment_id"], r["task_code"]))
        if r["state"] in ("DRAFT", "PLAN_PROPOSED") else None,
    }


def _act(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except cc.ChangeError as e:
        raise HTTPException(409, str(e)) from e


def _audit_transition(user, project_id, r, event=AuditEvent.CONFIG_CHANGE_TRANSITION):
    audit_log(event, user_id=user["id"], project_id=str(project_id), resource_id=str(r["id"]),
              metadata={"state": r["state"]})


@router.post(_P + "/change-requests/{request_id}/propose")
async def propose(project_id: int, request_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.PLAN_CONFIG_CHANGE)
    r = _request(project_id, request_id)
    snap = store.latest_snapshot(project_id, r["environment_id"], r["task_code"])
    r, result = _act(cc.propose, r, user["id"], snap)
    _audit_transition(user, project_id, r)
    return {"change_request": {"id": r["id"], "state": r["state"]}, **result}


@router.post(_P + "/change-requests/{request_id}/approve-plan")
async def approve_plan(project_id: int, request_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.APPROVE_CONFIG_CHANGE)
    r = _act(cc.approve_plan, _request(project_id, request_id), user["id"])
    _audit_transition(user, project_id, r, AuditEvent.CONFIG_PLAN_APPROVED)
    return {"state": r["state"]}


@router.post(_P + "/change-requests/{request_id}/close/{action}")
async def simple_transition(project_id: int, request_id: int, action: str, body: Optional[dict] = None,
                            user: dict = Depends(get_current_user)):
    if action not in ("reject", "cancel"):
        raise HTTPException(404, "unknown action")
    await _project(project_id, user, Permission.APPROVE_CONFIG_CHANGE if action == "reject"
                   else Permission.PLAN_CONFIG_CHANGE)
    r = _act(cc.transition, _request(project_id, request_id), "REJECTED" if action == "reject" else "CANCELLED",
             user["id"], ((body or {}).get("note") or action)[:500])
    _audit_transition(user, project_id, r)
    return {"state": r["state"]}


@router.post(_P + "/change-requests/{request_id}/prepare")
async def prepare(project_id: int, request_id: int, bg: BackgroundTasks, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.APPLY_CONFIG_CHANGE)
    r = _request(project_id, request_id)
    if r["state"] not in ("PLAN_APPROVED", "APPROVAL_EXPIRED"):
        raise HTTPException(409, "preparation needs an approved plan")
    await _gate(project_id, r["environment_id"], "config_write", user)
    bg.add_task(_bg, _prepare_from_state, project_id, request_id, user["id"])
    return {"started": True}


def _prepare_from_state(project_id: int, request_id: int, user_id: int):
    """An expired execution approval goes back through PLAN_APPROVED, so the
    new preparation takes a fresh baseline and records a fresh command."""
    r = store.get_change_request(project_id, request_id)
    if r["state"] == "APPROVAL_EXPIRED":
        r = cc.transition(r, "PREPARING", user_id, "re-preparing after the execution approval expired")
        r = cc.transition(r, "PLAN_APPROVED", user_id, "ready to prepare again")
    return cx.prepare(r, user_id)


@router.post(_P + "/change-requests/{request_id}/approve-execution")
async def approve_execution(project_id: int, request_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.APPLY_CONFIG_CHANGE)
    r = _request(project_id, request_id)
    conn = await _gate(project_id, r["environment_id"], "config_write", user)
    base = r.get("baseline_snapshot_id") and store.get_snapshot(project_id, r["baseline_snapshot_id"])
    if not base:
        raise HTTPException(409, "no baseline snapshot on this request")
    r = _act(cc.approve_execution, r, user["id"], conn, base["sha256"])
    _audit_transition(user, project_id, r, AuditEvent.CONFIG_EXECUTION_APPROVED)
    return {"state": r["state"]}


@router.post(_P + "/change-requests/{request_id}/execute")
async def execute(project_id: int, request_id: int, bg: BackgroundTasks, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.APPLY_CONFIG_CHANGE)
    r = _request(project_id, request_id)
    if r["state"] != "EXECUTION_APPROVED":
        raise HTTPException(409, "execution needs an approved request")
    await _gate(project_id, r["environment_id"], "config_write", user)
    bg.add_task(_bg, cx.execute, r, user["id"])
    audit_log(AuditEvent.CONFIG_EXECUTION_STARTED, user_id=user["id"], project_id=str(project_id),
              resource_id=str(request_id))
    return {"started": True}


@router.post(_P + "/change-requests/{request_id}/reconcile")
async def reconcile(project_id: int, request_id: int, bg: BackgroundTasks, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.APPLY_CONFIG_CHANGE)
    r = _request(project_id, request_id)
    await _gate(project_id, r["environment_id"], "config_read", user)
    bg.add_task(_bg, cx.reconcile, r, user["id"])
    return {"started": True}


class ReconcileDecision(BaseModel):
    outcome: str
    note: str


@router.post(_P + "/change-requests/{request_id}/resolve-reconciliation")
async def resolve(project_id: int, request_id: int, body: ReconcileDecision, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.APPLY_CONFIG_CHANGE)
    r = _act(cx.resolve_reconciliation, _request(project_id, request_id), user["id"], body.outcome, body.note)
    _audit_transition(user, project_id, r)
    return {"state": r["state"]}


@router.post(_P + "/change-requests/{request_id}/verify")
async def verify(project_id: int, request_id: int, bg: BackgroundTasks, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.APPLY_CONFIG_CHANGE)
    r = _request(project_id, request_id)
    await _gate(project_id, r["environment_id"], "config_read", user)
    bg.add_task(_bg, cx.verify, r, user["id"])
    return {"started": True}


@router.post(_P + "/change-requests/{request_id}/tests/select")
async def select_tests(project_id: int, request_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.PLAN_CONFIG_CHANGE)
    try:
        return await asyncio.to_thread(config_testing.select_tests, _request(project_id, request_id))
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@router.post(_P + "/change-requests/{request_id}/tests/collect")
async def collect_tests(project_id: int, request_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.PLAN_CONFIG_CHANGE)
    return await asyncio.to_thread(config_testing.collect_results, _request(project_id, request_id))


# ── Project: readiness ─────────────────────────────────────────────────────────

@router.get(_P + "/readiness")
async def readiness(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return await asyncio.to_thread(ir.build_report, project_id)


@router.get(_P + "/readiness.md", response_class=PlainTextResponse)
async def readiness_md(project_id: int, user: dict = Depends(get_current_user)):
    project = await _project(project_id, user)
    rep = await asyncio.to_thread(ir.build_report, project_id)
    return PlainTextResponse(ir.to_markdown(rep, project.get("name", "")), media_type="text/markdown",
                             headers={"Content-Disposition": f'attachment; filename="readiness_{project_id}.md"'})


@router.get(_P + "/readiness.xlsx")
async def readiness_xlsx(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    rep = await asyncio.to_thread(ir.build_report, project_id)
    return Response(ir.to_xlsx(rep), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="readiness_{project_id}.xlsx"'})
