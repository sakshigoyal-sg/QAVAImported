"""HTTP API for QAVA Automation Studio, mounted by app.py.

Access model (G1-1 + decision D6):
- every project route resolves the project with get_project_for_user (owner
  or explicit project member; super_admin sees all). Not visible -> 404.
- per-action permission: AUTHOR_AUTOMATION (analyst+) to create/edit,
  RUN_AUTOMATION (analyst+) to queue runs, APPROVE_AUTOMATION (project_admin+)
  to approve, MANAGE_AUTOMATION_ENVIRONMENTS (project_admin+) for environments,
  credentials, runners and schedules.
- the browser extension authenticates with a one-time pairing code exchanged
  for a recorder-session token; customer agents with a registered agent token.
  Both are revalidated against the owning user's project access per request.

No route returns a password, secret value or token hash. Errors from
unexpected exceptions are never echoed.
"""
from __future__ import annotations

import asyncio
import csv
import html
import io
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

import core.database as _db
from core.audit import AuditEvent, audit_log
from core.auth import get_current_user
from core.automation_studio import adapters, agents, discovery, intelligence, normalizer, service, store
from core.automation_studio.locators import fragility
from core.automation_studio.model import (ACTIONS, LOCATOR_STRATEGIES, SCHEMA, assertion_count, empty_definition,
                                          ensure_ids, iter_nodes, referenced_components, referenced_objects,
                                          referenced_secrets, validate_definition)
from core.automation_studio.redaction import PolicyError, host_allowed, is_sensitive, normalize_base_url
from core.rbac import Permission, has_permission, has_project_permission, require_permission

# VAPT-013: AI-backed Studio routes also need CREATE_JOB, so a viewer cannot start model calls.
_REQUIRE_CREATE_JOB = Depends(require_permission(Permission.CREATE_JOB))

logger = logging.getLogger(__name__)
router = APIRouter()
_P = "/api/studio/projects/{project_id}"
MAX_UPLOAD_MB = 20
_SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]{1,120}$")


def _loopback_ok() -> bool:
    return os.environ.get("STUDIO_ALLOW_LOOPBACK_HTTP", "false").lower() == "true"


def _private_targets_ok() -> bool:
    """VAPT-026 escape hatch, default OFF: a deployment whose Studio
    environments legitimately live on a private network (an on-premises test
    pod reached by this server) can set STUDIO_ALLOW_PRIVATE_TARGETS=true. With
    it off, environment URLs, approved hosts and the server-side connection
    check may only reach globally routable addresses."""
    return os.environ.get("STUDIO_ALLOW_PRIVATE_TARGETS", "false").lower() == "true"


_LOOPBACK = ("127.0.0.1", "localhost", "::1")


def _target_exempt(host: str) -> bool:
    """Loopback stays usable for local fixture apps only when the existing
    STUDIO_ALLOW_LOOPBACK_HTTP development flag is on."""
    return _private_targets_ok() or (_loopback_ok() and (host or "").casefold() in _LOOPBACK)


def _check_studio_target(url: str, label: str = "The application URL") -> None:
    """422 unless *url* is a public target (VAPT-026). A host that does not
    resolve right now is accepted (the connection check reports it as DNS);
    one that resolves to a private, loopback, link-local, CGNAT or metadata
    address is refused."""
    import socket as _socket
    from core.url_safety import UnsafeURLError, validate_outbound_url
    host = urlparse(url).hostname or ""
    if _target_exempt(host):
        return
    try:
        validate_outbound_url(url, resolve=False, label=label)
        try:
            _socket.getaddrinfo(host, None)
        except (_socket.gaierror, UnicodeError, ValueError):
            return
        validate_outbound_url(url, resolve=True, label=label)
    except UnsafeURLError as e:
        raise HTTPException(422, str(e)) from e


async def _project(project_id: int, user: dict, perm: Optional[Permission] = None) -> dict:
    """The project, visible to *user*, carrying ``_effective_role``: the role the
    user acts with INSIDE this project (VAPT-008: the lower of the account role
    and the project-membership role; owner and super_admin keep the account
    role). ``perm`` is judged with that role, never the account role alone."""
    project = await _db.get_project_for_user(project_id, user)
    if not project:
        raise HTTPException(404, "Project not found")
    await _db.attach_effective_role(project, user)
    if perm and not has_project_permission(user, project, perm):
        raise HTTPException(403, f"'{perm.value}' is required for this action")
    return project


async def _acting_user(user_id: int, project_id: int, perm: Permission):
    """(user, project) when the stored user id still exists, still sees the
    project and still holds *perm* with their effective project role; else
    (user_or_None, None). Used wherever a token acts for a person (recorder
    session, runner token, queued run)."""
    user = await _db.get_user_by_id(user_id) if user_id else None
    if not user:
        return None, None
    project = await _db.get_project_for_user(project_id, user)
    if not project:
        return user, None
    await _db.attach_effective_role(project, user)
    if not has_project_permission(user, project, perm):
        return user, None
    return user, project


_PROJECT_PERMS = ("author_automation", "run_automation", "approve_automation", "manage_automation_environments")


def _project_permissions(user: dict, project: dict) -> Dict[str, bool]:
    return {p: has_project_permission(user, project, Permission(p)) for p in _PROJECT_PERMS}


def _self_approval_ok() -> bool:
    """VAPT-023 escape hatch for single-person pilots, default OFF (mirrors
    CONFIG_ALLOW_SELF_APPROVAL): lets the author/submitter approve their own test."""
    return os.environ.get("STUDIO_ALLOW_SELF_APPROVAL", "false").lower() == "true"


def _need_second_person(item: dict, user: dict, what: str) -> None:
    """VAPT-023: a process / requirement is approved by someone other than the
    person who created or last edited it (same escape hatch as test approval).
    Rejecting it or sending it back for review is open to the author."""
    if _self_approval_ok():
        return
    if user["id"] in (item.get("created_by"), item.get("updated_by")):
        raise HTTPException(409, f"You created or last edited this {what}, so someone else has to approve it")


class _FailureLimiter:
    """Small in-process sliding-window counter of FAILED attempts per key
    (VAPT-032: recorder pairing-code guessing). Successful claims are not
    counted, so a team recording behind one address is not throttled."""

    def __init__(self, env: str, default: int, window: float = 60.0):
        self.env, self.default, self.window = env, default, window
        self._hits: Dict[str, List[float]] = {}

    def limit(self) -> int:
        try:
            return max(1, int(os.environ.get(self.env, "") or self.default))
        except ValueError:
            return self.default

    def blocked(self, key: str) -> bool:
        now = time.time()
        hits = [t for t in self._hits.get(key, ()) if t > now - self.window]
        if hits:
            self._hits[key] = hits
        else:
            self._hits.pop(key, None)
        return len(hits) >= self.limit()

    def fail(self, key: str) -> None:
        now = time.time()
        if len(self._hits) > 20000:      # bound memory under a spray of addresses
            for k in [k for k, v in self._hits.items() if not v or v[-1] < now - self.window]:
                self._hits.pop(k, None)
        self._hits.setdefault(key, []).append(now)

    def reset(self) -> None:
        self._hits.clear()


_claim_limiter = _FailureLimiter("STUDIO_RECORDER_CLAIM_MAX_FAILURES_PER_MINUTE", 10)


async def _project_scope(project_id: int, user: dict, perm: Optional[Permission] = None):
    """(ScopeContext, project) for a project the user may see (owner, explicit
    member, or super_admin). The ScopeContext is what core/database.py's
    ``scope=`` arguments require (SEC-040). Used by the membership routes."""
    from core.scope_context import ScopeDeniedError, resolve_scope
    project = await _project(project_id, user, perm)
    try:
        scope = await resolve_scope(user, project_id)
    except ScopeDeniedError as _err:
        raise HTTPException(404, "Project not found") from _err
    return scope, project


def _need(obj, what: str):
    if not obj:
        raise HTTPException(404, f"{what} not found")
    return obj


def _audit(event: AuditEvent, user: dict, pid: int, rid: Any = "", meta: Optional[dict] = None) -> None:
    audit_log(event, user.get("id", 0), project_id=str(pid), resource_id=str(rid), metadata=meta or {})


# ── runner state ─────────────────────────────────────────────────────────────
# A runner's state comes only from what it reported: its heartbeat (alive?), its
# own status (busy?) and its own browser self-test (can it start a browser?).
RUNNER_OFFLINE_AFTER = 30.0
RUNNER_STATES = ("STARTING", "ONLINE", "BUSY", "OFFLINE", "ERROR")


def runner_state(w: dict, now: Optional[float] = None) -> str:
    now = now or time.time()
    seen = w.get("last_seen_at")
    if not seen or now - seen >= RUNNER_OFFLINE_AFTER or w.get("status") in ("NEVER_SEEN", "STOPPED", "STOPPING", "REVOKED"):
        return "OFFLINE"
    health = (w.get("capabilities") or {}).get("health") or {}
    if w.get("status") == "ERROR" or health.get("ok") is False:
        return "ERROR"
    if health.get("ok") is not True:
        return "STARTING"            # alive, but has not yet shown it can start a browser
    return "BUSY" if w.get("status") == "BUSY" else "ONLINE"


def _runners(project_id: int) -> List[dict]:
    now = time.time()
    out = []
    for w in store.list_workers(project_id):
        caps = w.get("capabilities") or {}
        w["state"] = runner_state(w, now)
        w["online"] = w["state"] in ("ONLINE", "BUSY")      # alive and able to start a browser
        w["health"] = caps.get("health")
        w["health_check_pending"] = bool(caps.get("health_requested_at")) and (
            caps.get("health_requested_at") or 0) > ((caps.get("health") or {}).get("checked_at") or 0)
        out.append(w)
    return out


def _clean_health(h: dict) -> dict:
    """An agent's self-reported self-test: keep only known, typed fields."""
    out: Dict[str, Any] = {"ok": bool(h.get("ok"))}
    for k, typ, cap in (("browser", str, 40), ("version", str, 60), ("error", str, 300)):
        if isinstance(h.get(k), typ):
            out[k] = h[k][:cap]
    for k in ("launch_ms", "checked_at"):
        if isinstance(h.get(k), (int, float)):
            out[k] = float(h[k]) if k == "checked_at" else int(h[k])
    out.setdefault("checked_at", time.time())
    if isinstance(h.get("headless"), bool):
        out["headless"] = h["headless"]
    if isinstance(h.get("installed"), dict):
        out["installed"] = {k: bool(v) for k, v in h["installed"].items() if k in ("chromium", "firefox", "webkit")}
    return out


# ── meta ─────────────────────────────────────────────────────────────────────

@router.get("/api/studio/meta")
async def studio_meta(user: dict = Depends(get_current_user)):
    from core.automation_studio import api_step
    from core.automation_studio import model as _m
    from core.automation_studio.model import ACTIONS, CONDITION_KINDS, LOOP_MODES, NODE_TYPES, VALUE_KINDS
    return {"schema": SCHEMA,
            "api": {"methods": _m.API_METHODS, "safe_methods": _m.API_SAFE_METHODS, "body_types": _m.API_BODY_TYPES,
                    "response_sources": _m.RESPONSE_SOURCES, "response_match_modes": _m.RESPONSE_MATCH_MODES,
                    "connection_kinds": api_step.CONNECTION_KINDS, "auth_types": api_step.AUTH_TYPES,
                    "poll_max_seconds": _m.poll_max_seconds()},
            "engine_actions": _m.ENGINE_ACTIONS, "window_actions": _m.WINDOW_ACTIONS,
            "insertable_actions": normalizer.INSERTABLE_ACTIONS,
            "actions": [{"action": k, "needs_target": v[0], "takes_value": v[1], "is_assertion": v[2], "label": v[4]}
                        for k, v in ACTIONS.items()],
            "adapters": [a.public() for a in adapters.ADAPTERS.values()],
            "node_types": NODE_TYPES, "loop_modes": LOOP_MODES, "condition_kinds": CONDITION_KINDS,
            "value_kinds": VALUE_KINDS, "browsers": ["chromium", "firefox", "webkit", "msedge", "chrome"],
            "permissions": {p: has_permission(user, Permission(p)) for p in (
                "author_automation", "run_automation", "approve_automation", "manage_automation_environments")}}


@router.get("/api/studio/capabilities")
async def studio_capabilities(user: dict = Depends(get_current_user)):
    return {"adapters": [{"key": a.key, "name": a.name, "status": a.status, "runtime": a.runtime,
                          "capabilities": a.capabilities, "summary": a.summary} for a in adapters.ADAPTERS.values()]}


# ── overview ─────────────────────────────────────────────────────────────────

@router.get(_P + "/overview")
async def overview(project_id: int, user: dict = Depends(get_current_user)):
    _ov_project = await _project(project_id, user)
    service.ensure_system_components(project_id, user["id"])
    runs = store.list_runs(project_id, limit=400, top_level_only=False)
    test_runs = [r for r in runs if r["kind"] == "test" and r["status"] in store.TERMINAL_RUN_STATES]
    now = time.time()
    days = []
    for d in range(13, -1, -1):
        start = now - (d + 1) * 86400
        end = now - d * 86400
        bucket = [r for r in test_runs if start <= (r["finished_at"] or 0) < end]
        days.append({"day": time.strftime("%Y-%m-%d", time.localtime(end)),
                     **{s: sum(1 for r in bucket if r["status"] == s) for s in store.TERMINAL_RUN_STATES}})
    tests = store.list_tests(project_id, kind="test")
    adv = agents.coverage_advisor(project_id)
    workers = _runners(project_id)
    online = [w for w in workers if w["online"]]
    recent = [service.run_detail(project_id, r["id"]) for r in store.list_runs(project_id, limit=8, top_level_only=True)]
    for r in recent:
        if r:
            r.pop("steps", None); r.pop("logs", None); r.pop("children", None)
    return {
        # VAPT-008: what THIS user may do in THIS project (effective role), for the UI
        "your_role": _ov_project.get("_effective_role") or user.get("role"),
        "permissions": _project_permissions(user, _ov_project),
        "counts": {"tests": len(tests), "approved": sum(1 for t in tests if t["state"] == "APPROVED"),
                   "drafts": sum(1 for t in tests if t["state"] in ("DRAFT", "IN_REVIEW")),
                   "components": store.count("studio_tests", project_id, "kind='component' AND deleted_at IS NULL"),
                   "objects": store.count("studio_objects", project_id),
                   "suites": store.count("studio_suites", project_id),
                   "environments": store.count("studio_environments", project_id, "active=1"),
                   "processes": store.count("studio_processes", project_id),
                   "open_healing": store.count("studio_healing", project_id, "status='PROPOSED'"),
                   "runs_14d": sum(sum(d[s] for s in store.TERMINAL_RUN_STATES) for d in days)},
        "trend": days, "recent_runs": [r for r in recent if r],
        "status_mix": {s: sum(1 for r in test_runs[:200] if r["status"] == s) for s in store.TERMINAL_RUN_STATES},
        "recommendations": adv["recommendations"][:6], "process_coverage": adv["process_coverage"],
        "runners_online": len(online), "runners": [{"name": w["name"], "kind": w["kind"], "status": w["status"], "state": w["state"],
                                                    "last_seen_at": w.get("last_seen_at")} for w in workers],
        "queued": sum(1 for r in runs if r["status"] == "QUEUED" and r["kind"] == "test"),
        "running": sum(1 for r in runs if r["status"] == "RUNNING" and r["kind"] == "test"),
        "attention": _attention(project_id, runs, tests, len(online), [w for w in workers if w["state"] == "ERROR"]),
        "activity": [{"event": e["event"], "test_id": e["test_id"], "test_key": e["test_key"], "test_name": e["test_name"],
                      "kind": e["test_kind"], "detail": {k: v for k, v in (e.get("detail") or {}).items()
                                                         if k in ("version", "note", "action", "format", "state")},
                      "user_id": e["user_id"], "created_at": e["created_at"]}
                     for e in store.recent_test_events(project_id, 12)]}


def _attention(project_id: int, runs: List[dict], tests: List[dict], runners_online: int,
               runners_error: Optional[List[dict]] = None) -> List[dict]:
    """What needs a person, derived only from recorded state (newest first per test)."""
    out: List[dict] = []
    latest: Dict[int, dict] = {}
    for r in runs:                                     # list_runs is newest first
        if r["kind"] == "test" and r["status"] in store.TERMINAL_RUN_STATES and r["test_id"] not in latest:
            latest[r["test_id"]] = r
    names = {t["id"]: t for t in tests}
    for tid, r in latest.items():
        t = names.get(tid)
        if not t or t["state"] == "RETIRED":
            continue
        if r["status"] in ("FAILED", "BLOCKED"):
            out.append({"severity": "high", "kind": "last_run_" + r["status"].lower(),
                        "title": f"{t['test_key']} {t['name']}: last run {r['status'].replace('_', ' ').lower()}",
                        "detail": (r.get("verdict_reason") or "")[:200], "area": "runs", "arg": r["id"]})
        elif r["status"] == "NOT_VERIFIED":
            out.append({"severity": "medium", "kind": "not_verified",
                        "title": f"{t['test_key']} {t['name']}: last run verified nothing",
                        "detail": "Add a verification so a run can pass.", "area": "builder", "arg": tid})
    queued = sum(1 for r in runs if r["status"] == "QUEUED" and r["kind"] == "test")
    if queued and not runners_online:
        out.insert(0, {"severity": "high", "kind": "no_runner", "title": f"{queued} run{'s' if queued != 1 else ''} waiting: no runner is online",
                       "detail": "Start a QAVA runner or connect the customer agent for this environment.", "area": "environments", "arg": None})
    for w in runners_error or []:
        out.insert(0, {"severity": "high", "kind": "runner_error", "title": f"Runner {w['name']} cannot start a browser",
                       "detail": ((w.get("health") or {}).get("error") or "Its last browser self-test failed.")[:200]
                       + " It takes no runs until a self-test passes.", "area": "environments", "arg": None})
    heal = store.count("studio_healing", project_id, "status='PROPOSED'")
    if heal:
        out.append({"severity": "medium", "kind": "healing", "title": f"{heal} locator healing suggestion{'s' if heal != 1 else ''} to review",
                    "detail": "Nothing changes until a person accepts a suggestion.", "area": "objects", "arg": None})
    for e in store.list_environments(project_id):
        chk = e.get("last_check") or {}
        if chk.get("status") == "UNREACHABLE" or e.get("status") == "UNREACHABLE":
            out.append({"severity": "high", "kind": "env_unreachable", "title": f"Environment {e['name']} did not answer its last check",
                        "detail": (chk.get("note") or "")[:160], "area": "environments", "arg": None})
    rank = {"high": 0, "medium": 1, "low": 2}
    return sorted(out, key=lambda x: rank.get(x["severity"], 3))[:20]


@router.get(_P + "/pulse")
async def pulse(project_id: int, user: dict = Depends(get_current_user)):
    """Small, frequent status for the Studio header: runners, active runs, badges."""
    await _project(project_id, user)
    workers = _runners(project_id)
    online = [w for w in workers if w["online"]]
    runs = store.list_runs(project_id, limit=400, top_level_only=False)
    tests = store.list_tests(project_id, kind="test")
    return {"runners_online": len(online), "runner_names": [w["name"] for w in online],
            "runners_error": [{"name": w["name"], "error": (w["health"] or {}).get("error", "")} for w in workers
                              if w["state"] == "ERROR"],
            "active_runs": sum(1 for r in runs if r["status"] == "RUNNING" and r["kind"] == "test"),
            "queued": sum(1 for r in runs if r["status"] == "QUEUED" and r["kind"] == "test"),
            "open_healing": store.count("studio_healing", project_id, "status='PROPOSED'"),
            "attention": len(_attention(project_id, runs, tests, len(online), [w for w in workers if w["state"] == "ERROR"]))}


# ── environments ─────────────────────────────────────────────────────────────

class EnvIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    application_type: str = "generic_web"
    tier: str = "TEST"
    base_url: str
    tenant: str = ""
    allowed_hosts: List[str] = Field(default_factory=list)
    auth_type: str = "form_login"
    login_profile: Dict[str, Any] = Field(default_factory=dict)
    credential_mode: str = "stored"
    credential_username: str = ""
    password: Optional[str] = None
    oidc: Dict[str, Any] = Field(default_factory=dict)
    runner_provider: str = "local"
    is_fixture: bool = False


def _clean_env(body: EnvIn) -> dict:
    if body.application_type not in adapters.ADAPTERS:
        raise HTTPException(422, "Unknown application type")
    if body.tier not in ("DEV", "TEST", "UAT", "SANDBOX", "PROD"):
        raise HTTPException(422, "Tier must be DEV, TEST, UAT, SANDBOX or PROD")
    if body.auth_type not in ("form_login", "none", "sso_oidc", "manual_session"):
        raise HTTPException(422, "Unknown sign-in type")
    if body.credential_mode not in ("stored", "agent_local"):
        raise HTTPException(422, "Unknown credential mode")
    if body.runner_provider not in ("local", "agent"):
        raise HTTPException(422, "Runner must be 'local' or 'agent'")
    try:
        base = normalize_base_url(body.base_url, allow_loopback_http=_loopback_ok())
    except PolicyError as e:
        raise HTTPException(422, str(e)) from e
    _check_studio_target(base)
    hosts = []
    for h in [urlparse(base).hostname] + list(body.allowed_hosts):
        h = (h or "").strip().casefold()
        if h and re.fullmatch(r"(\*\.)?[a-z0-9.-]+|[0-9.:]+", h) and h not in hosts:
            if h != urlparse(base).hostname:
                bare = h[2:] if h.startswith("*.") else h
                _check_studio_target(f"https://{'[' + bare + ']' if ':' in bare else bare}/",
                                     label=f"Approved host {h}")
            hosts.append(h)
    is_fixture = body.is_fixture or (urlparse(base).hostname in ("127.0.0.1", "localhost", "::1"))
    for k, v in (body.login_profile or {}).items():
        if k not in ("username", "password", "submit", "start_path"):
            raise HTTPException(422, f"Unknown sign-in profile field {k}")
    d = body.model_dump(exclude={"password"})
    d.update(base_url=base, allowed_hosts=hosts, is_fixture=is_fixture)
    return d


def _env_out(project_id: int, env: dict) -> dict:
    runs = [r for r in store.list_runs(project_id, limit=50) if r.get("environment_id") == env["id"] and r["kind"] == "test"]
    env["last_run"] = ({"id": runs[0]["id"], "status": runs[0]["status"], "finished_at": runs[0]["finished_at"]}
                       if runs else None)
    env["adapter"] = adapters.get(env["application_type"]).public()
    return env


@router.get(_P + "/environments")
async def list_envs(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return {"environments": [_env_out(project_id, e) for e in store.list_environments(project_id)]}


@router.post(_P + "/environments", status_code=201)
async def create_env(project_id: int, body: EnvIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    env = store.create_environment(project_id, user["id"], _clean_env(body), body.password or None)
    _audit(AuditEvent.STUDIO_ENVIRONMENT_SAVED, user, project_id, env["id"],
           {"name": env["name"], "tier": env["tier"], "application": env["application_type"], "password_set": bool(body.password)})
    return _env_out(project_id, env)


@router.put(_P + "/environments/{env_id}")
async def update_env(project_id: int, env_id: int, body: EnvIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    _need(store.get_environment(project_id, env_id), "Environment")
    env = store.update_environment(project_id, env_id, _clean_env(body), body.password)
    _audit(AuditEvent.STUDIO_ENVIRONMENT_SAVED, user, project_id, env_id,
           {"name": env["name"], "password_changed": body.password is not None})
    return _env_out(project_id, env)


@router.get(_P + "/environments/{env_id}")
async def get_env(project_id: int, env_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return _env_out(project_id, _need(store.get_environment(project_id, env_id), "Environment"))


class EnvStateIn(BaseModel):
    enabled: bool


@router.put(_P + "/environments/{env_id}/state")
async def set_env_state(project_id: int, env_id: int, body: EnvStateIn, user: dict = Depends(get_current_user)):
    """Activate or deactivate. A deactivated environment keeps its configuration,
    password and history, but no new recording or run may use it, and runs still
    queued for it are BLOCKED when a runner picks them up."""
    await _project(project_id, user, Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    _need(store.get_environment(project_id, env_id), "Environment")
    store.set_environment_enabled(project_id, env_id, body.enabled)
    _audit(AuditEvent.STUDIO_ENVIRONMENT_SAVED, user, project_id, env_id,
           {"change": "activated" if body.enabled else "deactivated"})
    return _env_out(project_id, store.get_environment(project_id, env_id))


@router.get(_P + "/environments/{env_id}/dependencies")
async def env_dependencies(project_id: int, env_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    _need(store.get_environment(project_id, env_id), "Environment")
    deps = store.environment_dependencies(project_id, env_id)
    return {"dependencies": deps, "blocking": _dependency_text(deps)}


def _dependency_text(deps: Dict[str, List[dict]]) -> List[str]:
    out = []
    if deps["active_runs"]:
        out.append(f"{len(deps['active_runs'])} run(s) queued or running ("
                   + ", ".join(f"#{r['id']}" for r in deps["active_runs"][:5]) + ")")
    if deps["recordings"]:
        out.append(f"{len(deps['recordings'])} recording(s) in progress")
    if deps["suites"]:
        out.append("suite(s) that run here: " + ", ".join(x["name"] for x in deps["suites"][:5]))
    if deps["schedules"]:
        out.append("enabled schedule(s): " + ", ".join(x["name"] for x in deps["schedules"][:5]))
    if deps["agents"]:
        out.append("customer agent(s) assigned to it: " + ", ".join(x["name"] for x in deps["agents"][:5]))
    return out


@router.delete(_P + "/environments/{env_id}")
async def delete_env(project_id: int, env_id: int, user: dict = Depends(get_current_user)):
    """Remove, only when nothing still uses it. Past runs and their evidence are
    kept; the stored password is erased."""
    await _project(project_id, user, Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    _need(store.get_environment(project_id, env_id), "Environment")
    deps = store.environment_dependencies(project_id, env_id)
    blocking = _dependency_text(deps)
    if blocking:
        return JSONResponse(status_code=409, content={
            "detail": "This environment is still in use: " + "; ".join(blocking)
                      + ". Finish or move these first, or deactivate the environment instead.",
            "dependencies": deps})
    _need(store.deactivate_environment(project_id, env_id), "Environment")
    _audit(AuditEvent.STUDIO_ENVIRONMENT_REMOVED, user, project_id, env_id)
    return {"removed": True}


_CONN_REASONS = {
    "DNS": "The host name could not be resolved (DNS). Check the URL's spelling, or that this server can see the host.",
    "REFUSED": "The host refused the connection: nothing is listening on that address and port.",
    "TIMEOUT": "The host did not answer within 10 seconds (down, or a firewall is dropping the connection).",
    "TLS": "The secure connection failed: the certificate is not trusted or does not match the host.",
    "NETWORK": "The network path to the host failed.",
    "PROTOCOL": "The host answered, but not with a valid HTTP response.",
    "SERVER_ERROR": "The application answered with a server error.",
    "BLOCKED": ("The host resolves to a private or internal address, which this server will not contact. "
                "Ask a platform administrator if this environment really lives on a private network."),
}


def _connection_reason(e: Exception) -> str:
    import socket as _socket
    import ssl as _ssl
    import httpx
    # httpx often says only "All connection attempts failed": the real cause is
    # further down the chain (ConnectionRefusedError, socket.gaierror, SSLError...)
    chain, x = [], e
    while x is not None and len(chain) < 10:
        chain.append(x)
        x = x.__cause__ or x.__context__
    if any(isinstance(x, (httpx.TimeoutException, TimeoutError, _socket.timeout)) for x in chain):
        return "TIMEOUT"
    if any(isinstance(x, _socket.gaierror) for x in chain):
        return "DNS"
    if any(isinstance(x, ConnectionRefusedError) for x in chain):
        return "REFUSED"
    if any(isinstance(x, _ssl.SSLError) for x in chain):
        return "TLS"
    text = " ".join(str(x) for x in chain).casefold()
    if isinstance(e, httpx.TimeoutException):
        return "TIMEOUT"
    if "ssl" in text or "certificate" in text or "tls" in text:
        return "TLS"
    if any(k in text for k in ("getaddrinfo", "name or service", "nodename", "no address associated", "11001",
                               "name resolution", "errno -2", "errno -3", "errno 8")):
        return "DNS"
    if "refused" in text or "10061" in text or "errno 111" in text:
        return "REFUSED"
    if isinstance(e, httpx.ProtocolError):
        return "PROTOCOL"
    return "NETWORK"


def _redirect_ok(url: str, env: dict) -> bool:
    host = urlparse(url).hostname or ""
    secure = url.startswith("https://") or (_loopback_ok() and url.startswith("http://")
                                            and host in ("127.0.0.1", "localhost", "::1"))
    return secure and host_allowed(url, env["allowed_hosts"])


@router.post(_P + "/environments/{env_id}/check")
async def check_env(project_id: int, env_id: int, user: dict = Depends(get_current_user)):
    """Connection check from this server: can the base URL be reached, and does
    the application ask for sign-in? It never signs in, so a connection failure
    (category ``connection``) is kept apart from an authentication problem,
    which only the sign-in check (a real browser run) can show."""
    await _project(project_id, user, Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    env = _need(store.get_environment(project_id, env_id), "Environment")
    import httpx
    result: Dict[str, Any] = {"checked_at": time.time(), "kind": "connection", "from": "QAVA server",
                              "url": env["base_url"]}
    t0 = time.monotonic()
    from core.url_safety import UnsafeURLError, resolve_pinned_target

    async def _pinned_get(c, url: str):
        """VAPT-026: connect only to the exact public IP that was just
        validated (no DNS-rebinding window), unless the target is exempt."""
        if _target_exempt(urlparse(url).hostname or ""):
            return await c.get(url)
        pinned = resolve_pinned_target(url, label="The application URL")
        return await c.get(pinned.request_url, headers=pinned.extra_headers, extensions=pinned.extensions)

    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=False, verify=True) as c:
            cur = env["base_url"]
            r = await _pinned_get(c, cur)
            hops: List[str] = []
            # follow redirects only to HTTPS hosts on the environment's approved list
            while r.is_redirect and len(hops) < 5:
                loc = r.headers.get("location", "")
                nxt = str(httpx.URL(cur).join(loc)) if loc else ""
                if not nxt or not _redirect_ok(nxt, env):
                    result["redirect_host"] = urlparse(nxt).hostname if nxt else None
                    result["note"] = (f"The application redirects to {urlparse(nxt).hostname}, which is not an approved "
                                      "host. Add it (for example your identity provider) or recording and runs will "
                                      "stop there.")
                    break
                hops.append(urlparse(nxt).path or "/")
                cur = nxt
                r = await _pinned_get(c, nxt)
            body = r.text[:200000] if "html" in r.headers.get("content-type", "") else ""
        result.update(http_status=r.status_code, elapsed_ms=int((time.monotonic() - t0) * 1000), redirects=hops)
        if r.status_code >= 500:
            result.update(ok=False, category="connection", reason="SERVER_ERROR",
                          message=f"{_CONN_REASONS['SERVER_ERROR']} (HTTP {r.status_code})")
        else:
            result.update(ok=True, category="ok")
            if r.status_code in (401, 403):
                result.update(sign_in="required",
                              message=f"Reachable. The application requires sign-in (HTTP {r.status_code}); run the "
                                      "sign-in check to verify the test user.")
            elif re.search(r"<input[^>]+type=[\"']?password", body, re.I):
                result.update(sign_in="form", message="Reachable. A sign-in form is shown; run the sign-in check to "
                                                      "verify the test user.")
            elif r.status_code == 404:
                result.update(sign_in="unknown", message="Reachable, but the URL returned HTTP 404: check its path.")
            else:
                result.update(sign_in="not_seen", message=f"Reachable (HTTP {r.status_code}).")
    except UnsafeURLError as e:
        reason = "DNS" if "could not be resolved" in str(e) else "BLOCKED"
        result.update(ok=False, category="connection", reason=reason, message=_CONN_REASONS[reason],
                      error=type(e).__name__, elapsed_ms=int((time.monotonic() - t0) * 1000))
    except Exception as e:
        reason = _connection_reason(e)
        result.update(ok=False, category="connection", reason=reason, message=_CONN_REASONS[reason],
                      error=type(e).__name__, elapsed_ms=int((time.monotonic() - t0) * 1000))
    status = "REACHABLE" if result.get("ok") else "UNREACHABLE"
    if env.get("runner_provider") == "agent":
        result["note"] = (result.get("note", "") + " This environment runs on a customer agent; the agent's own "
                          "network path is what matters, and is checked by the sign-in check.").strip()
    store.set_environment_status(project_id, env_id, status, result)
    return {"status": status, "check": result}


@router.post(_P + "/environments/{env_id}/sign-in-check")
async def sign_in_check(project_id: int, env_id: int, user: dict = Depends(get_current_user)):
    """Queue a real run that signs in with the environment's test user in a fresh browser."""
    await _project(project_id, user, Permission.RUN_AUTOMATION)
    env = _need(store.get_environment(project_id, env_id), "Environment")
    host = urlparse(env["base_url"]).hostname or ""
    name = "Environment sign-in check"
    t = next((x for x in store.list_tests(project_id) if x["is_system"] and x["name"] == name), None)
    defn = {"schema": SCHEMA, "application": env["application_type"], "parameters": [], "nodes": [
        {"id": "c1", "type": "step", "action": "sign_in"},
        {"id": "c2", "type": "step", "action": "assert_url", "value": {"kind": "literal", "value": host},
         "match": "contains", "description": "Still on the environment's own host after sign-in"}]}
    if not t:
        t = store.create_test(project_id, user["id"], name, defn, folder="System", origin="system", is_system=True,
                              description="Signs in with the environment's test user and confirms the session.")
    else:
        store.add_version(project_id, t["id"], user["id"], defn, "Refreshed for " + env["name"])
        t = store.get_test(project_id, t["id"])
    try:
        run = service.enqueue_test_run(project_id, user["id"], t, env, trigger="sign_in_check")
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    _audit(AuditEvent.STUDIO_RUN_REQUESTED, user, project_id, run["id"], {"kind": "sign_in_check", "environment": env_id})
    return {"run": run}


# ── secrets ──────────────────────────────────────────────────────────────────

# ── API connections (where an "api_request" step may call) ───────────────────

class ConnIn(BaseModel):
    name: str = Field(pattern=r"^[A-Za-z0-9_][A-Za-z0-9_ .\-]{0,63}$")
    kind: str = "rest"
    base_url: str
    auth_type: str = "none"
    username: str = Field(default="", max_length=200)
    secret_name: str = Field(default="", max_length=64)
    token_url: str = Field(default="", max_length=500)
    scopes: List[str] = Field(default_factory=list, max_length=20)
    api_key_header: str = Field(default="", max_length=80)
    headers: Dict[str, str] = Field(default_factory=dict)
    description: str = Field(default="", max_length=300)


_CRED_HEADER_RE = re.compile(r"^(authorization|proxy-authorization|cookie)$", re.I)


def _clean_conn(project_id: int, body: ConnIn) -> dict:
    from core.automation_studio import api_step
    if body.kind not in api_step.CONNECTION_KINDS:
        raise HTTPException(422, f"Connection type must be one of {api_step.CONNECTION_KINDS}")
    if body.auth_type not in api_step.AUTH_TYPES:
        raise HTTPException(422, f"Sign-in type must be one of {api_step.AUTH_TYPES}")
    try:
        base = normalize_base_url(body.base_url, allow_loopback_http=_loopback_ok())
    except PolicyError as e:
        raise HTTPException(422, str(e)) from e
    _check_studio_target(base, label="API address")
    path = urlparse(body.base_url.strip()).path.rstrip("/")
    d = body.model_dump()
    d["base_url"] = base.rstrip("/") + path           # keep a base path such as /fscmRestApi/resources/latest
    if body.auth_type != "none":
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]{0,63}", body.secret_name or ""):
            raise HTTPException(422, "Choose the project secret that holds this connection's password, token or key")
        if body.secret_name not in {x["name"] for x in store.list_secrets(project_id)}:
            raise HTTPException(422, f"Secret '{body.secret_name}' is not defined in Test Data › Secrets")
    if body.auth_type in ("basic", "oauth_client_credentials") and not body.username.strip():
        raise HTTPException(422, "Enter the user name (or client id) for this connection")
    if body.auth_type == "oauth_client_credentials":
        try:
            tok = normalize_base_url(body.token_url, allow_loopback_http=_loopback_ok())
        except PolicyError as e:
            raise HTTPException(422, f"Token address: {e}") from e
        _check_studio_target(tok, label="Token address")
        d["token_url"] = tok.rstrip("/") + urlparse(body.token_url.strip()).path
    else:
        d["token_url"] = ""
    if body.api_key_header and not re.fullmatch(r"[A-Za-z0-9\-]{1,80}", body.api_key_header):
        raise HTTPException(422, "The API key header name is not valid")
    if len(body.headers) > 20:
        raise HTTPException(422, "At most 20 default headers")
    for k, v in body.headers.items():
        if not re.fullmatch(r"[A-Za-z0-9\-]{1,80}", k) or len(str(v)) > 500 or "\n" in str(v) or "\r" in str(v):
            raise HTTPException(422, f"Default header '{k}' is not valid")
        if _CRED_HEADER_RE.match(k):
            raise HTTPException(422, "Do not type a credential as a default header; use the sign-in type and a project secret")
    return d


def _conn_env(project_id: int, env_id: int) -> dict:
    return _need(store.get_environment(project_id, env_id), "Environment")


@router.get(_P + "/environments/{env_id}/connections")
async def list_connections(project_id: int, env_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    _conn_env(project_id, env_id)
    return {"connections": store.list_connections(project_id, env_id)}


@router.post(_P + "/environments/{env_id}/connections", status_code=201)
async def create_connection(project_id: int, env_id: int, body: ConnIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    env = _conn_env(project_id, env_id)
    if store.connection_by_name(project_id, env_id, body.name):
        raise HTTPException(409, f"This environment already has a connection named '{body.name}'")
    c = store.save_connection(project_id, env_id, user["id"], _clean_conn(project_id, body))
    _audit(AuditEvent.STUDIO_ENVIRONMENT_SAVED, user, project_id, env["id"],
           {"api_connection": c["name"], "kind": c["kind"], "auth_type": c["auth_type"]})
    return c


@router.put(_P + "/environments/{env_id}/connections/{conn_id}")
async def update_connection(project_id: int, env_id: int, conn_id: int, body: ConnIn,
                            user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    env = _conn_env(project_id, env_id)
    cur = _need(store.get_connection(project_id, conn_id), "Connection")
    if cur["environment_id"] != env_id:
        raise HTTPException(404, "Connection not found")
    other = store.connection_by_name(project_id, env_id, body.name)
    if other and other["id"] != conn_id:
        raise HTTPException(409, f"This environment already has a connection named '{body.name}'")
    c = store.save_connection(project_id, env_id, user["id"], _clean_conn(project_id, body), conn_id)
    _audit(AuditEvent.STUDIO_ENVIRONMENT_SAVED, user, project_id, env["id"],
           {"api_connection": c["name"], "kind": c["kind"], "auth_type": c["auth_type"], "updated": True})
    return c


@router.delete(_P + "/environments/{env_id}/connections/{conn_id}")
async def delete_connection(project_id: int, env_id: int, conn_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    cur = _need(store.get_connection(project_id, conn_id), "Connection")
    _need(store.delete_connection(project_id, env_id, conn_id), "Connection")
    _audit(AuditEvent.STUDIO_ENVIRONMENT_SAVED, user, project_id, env_id, {"api_connection": cur["name"], "deleted": True})
    return {"deleted": True}


# ── integrations a test verifies (feeds the project Integrations tab) ────────

class IntegrationLinksIn(BaseModel):
    subjects: List[str] = Field(default_factory=list, max_length=50)


@router.get(_P + "/integrations")
async def list_integrations(project_id: int, user: dict = Depends(get_current_user)):
    """The integrations documented for this project (from its design documents),
    each with its latest result and the tests linked to it."""
    await _project(project_id, user)
    from core.integration_dashboard import real_rows
    rows = await asyncio.to_thread(real_rows, project_id)
    return {"integrations": rows, "links": store.list_integration_links(project_id)}


@router.put(_P + "/tests/{test_id}/integrations")
async def set_test_integrations(project_id: int, test_id: int, body: IntegrationLinksIn,
                                user: dict = Depends(get_current_user)):
    """Say which documented integrations this test verifies. From then on every
    finished run of the test is recorded as that integration's latest result."""
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    _need(store.get_test(project_id, test_id), "Test")
    from core.integration_dashboard import real_rows
    known = {r["subject"] for r in await asyncio.to_thread(real_rows, project_id)}
    unknown = [s for s in body.subjects if s not in known]
    if unknown:
        raise HTTPException(422, f"Not an integration of this project: {unknown[0][:120]}")
    links = store.set_integration_links(project_id, test_id, user["id"], body.subjects)
    _audit(AuditEvent.STUDIO_TEST_STATE, user, project_id, test_id, {"integrations_linked": len(links)})
    return {"links": links}


@router.get(_P + "/connections")
async def list_project_connections(project_id: int, user: dict = Depends(get_current_user)):
    """Every API connection of the project, with its environment, for the step editor."""
    await _project(project_id, user)
    envs = {e["id"]: e for e in store.list_environments(project_id)}
    out = []
    for c in store.list_connections(project_id):
        e = envs.get(c["environment_id"])
        if e:
            out.append(dict(c, environment_name=e["name"], environment_tier=e["tier"],
                            environment_enabled=e.get("enabled") is not False))
    return {"connections": out}


class TryRequestIn(BaseModel):
    method: str = "GET"
    path: str = Field(default="", max_length=2000)
    query: Dict[str, str] = Field(default_factory=dict)
    headers: Dict[str, str] = Field(default_factory=dict)
    body_type: str = "none"
    body: Any = None
    soap_action: str = Field(default="", max_length=300)
    confirm_data_change: bool = False


@router.post(_P + "/environments/{env_id}/connections/{conn_id}/try")
async def try_connection_request(project_id: int, env_id: int, conn_id: int, body: TryRequestIn,
                                 user: dict = Depends(get_current_user)):
    """Send one request from the editor and show the (redacted) response, so a
    tester can build checks from a real answer. Never PROD; a request that can
    change data needs an explicit confirmation; ``${...}`` is not expanded here
    (no variables exist yet), except ``${secret:NAME}``."""
    from core.automation_studio import api_step
    from core.automation_studio import model as _m
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    env = _conn_env(project_id, env_id)
    conn = _need(store.get_connection(project_id, conn_id), "Connection")
    if conn["environment_id"] != env_id:
        raise HTTPException(404, "Connection not found")
    if env.get("tier") == "PROD" or env.get("enabled") is False:
        raise HTTPException(409, "Requests cannot be sent to a PROD or deactivated environment")
    method = body.method.upper()
    if method not in _m.API_METHODS or body.body_type not in _m.API_BODY_TYPES:
        raise HTTPException(422, "Unknown method or body type")
    if _m.api_mutating(method) and not body.confirm_data_change:
        raise HTTPException(409, f"A {method} request can change data in {env['name']}. Confirm to send it once.")
    if "://" in body.path.split("?", 1)[0]:
        raise HTTPException(422, "Enter a path under the connection's address, not a full URL")
    used: List[str] = []

    def secret(name: str) -> Optional[str]:
        return store.resolve_secret(project_id, name)

    def expand(v: Any) -> Any:
        if isinstance(v, str):
            def one(m):
                val = secret(m.group(1))
                if val is None:
                    raise HTTPException(422, f"Secret '{m.group(1)}' is not defined in Test Data › Secrets")
                used.append(val)
                return val
            return _m.SECRET_REF_RE.sub(one, v)
        if isinstance(v, dict):
            return {k: expand(x) for k, x in v.items()}
        if isinstance(v, list):
            return [expand(x) for x in v]
        return v

    ex = api_step.ApiExecutor(lambda n: conn if n == conn["name"] else None, secret, pin_public=True)
    try:
        request, resp, more = await asyncio.to_thread(
            ex.send, conn["name"], method=method, path=expand(body.path), query=expand(body.query),
            headers=expand(body.headers), body_type=body.body_type, body=expand(body.body),
            soap_action=body.soap_action, timeout=30.0)
    except api_step.ApiBlocked as e:
        raise HTTPException(409, str(e)) from e
    except api_step.ApiError as e:
        raise HTTPException(502, str(e)) from e
    _audit(AuditEvent.STUDIO_ENVIRONMENT_SAVED, user, project_id, env_id,
           {"api_connection": conn["name"], "test_request": method, "status": resp.status})
    detail = api_step.redacted_detail(request, resp, used + more)
    return {"ok": resp.status < 400, "detail": detail}


class SecretIn(BaseModel):
    name: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_.]{0,63}$")
    value: str = Field(min_length=1, max_length=4000)
    description: str = ""


@router.get(_P + "/secrets")
async def list_secrets(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return {"secrets": store.list_secrets(project_id)}


@router.put(_P + "/secrets")
async def put_secret(project_id: int, body: SecretIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    out = store.put_secret(project_id, user["id"], body.name, body.value, body.description)
    _audit(AuditEvent.STUDIO_SECRET_SAVED, user, project_id, body.name)
    return out


@router.delete(_P + "/secrets/{name}")
async def delete_secret(project_id: int, name: str, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    _need(store.delete_secret(project_id, name), "Secret")
    _audit(AuditEvent.STUDIO_SECRET_DELETED, user, project_id, name)
    return {"deleted": True}


# ── tests and components ─────────────────────────────────────────────────────

class TestIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    kind: str = "test"
    application: str = "generic_web"
    description: str = ""
    folder: str = ""
    tags: List[str] = Field(default_factory=list)
    priority: str = "MEDIUM"
    definition: Optional[Dict[str, Any]] = None


class TestMetaIn(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    folder: Optional[str] = None
    priority: Optional[str] = None
    tags: Optional[List[str]] = None


class VersionIn(BaseModel):
    definition: Dict[str, Any]
    change_note: str = ""


_reference_errors = service.reference_problems


def _test_out(project_id: int, t: dict, with_definition: bool = True) -> dict:
    meta = adapters.all_action_meta()
    v = store.get_version(project_id, t["id"])
    d = (v or {}).get("definition") or {}
    t["errors"] = validate_definition(d, meta) + _reference_errors(project_id, d, t["id"])
    t["assertions"] = assertion_count(d, meta)
    t["steps"] = sum(1 for n, _, _ in iter_nodes(d.get("nodes") or []) if n.get("type") == "step")
    if with_definition:
        t["definition"] = d
        t["versions"] = store.list_versions(project_id, t["id"])
        t["events"] = store.list_test_events(project_id, t["id"])[:50]
        t["health"] = service.test_health(project_id, t["id"])
        if t["kind"] == "component":
            t["used_by"] = store.tests_using_component(project_id, t["id"])
        # Repository <-> suites and Execution Centre
        t["suites"] = store.suites_containing(project_id, t["id"])
        envs = {e["id"]: e["name"] for e in store.list_environments(project_id)}
        t["recent_runs"] = [{"id": r["id"], "status": r["status"], "test_version": r["test_version"],
                             "environment_name": envs.get(r.get("environment_id")), "browser": r["browser"],
                             "trigger": r["trigger"], "finished_at": r["finished_at"], "created_at": r["created_at"]}
                            for r in store.list_runs(project_id, limit=10, test_id=t["id"])]
        t["delete_blockers"] = store.test_delete_blockers(project_id, t["id"])
        # VAPT-023: who may not approve the latest version (its last editor and its submitter)
        t["approval"] = dict(store.approval_parties(project_id, t["id"], t["latest_version"]),
                             self_approval_allowed=_self_approval_ok())
    return t


_TEST_SORTS = ("updated", "created", "name", "key", "state", "last_run")


@router.get(_P + "/tests")
async def list_tests(project_id: int, kind: str = "test", q: str = "", state: str = "", folder: str = "",
                     application: str = "", sort: str = "updated", order: str = "", user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    service.ensure_system_components(project_id, user["id"])
    rows = [_test_out(project_id, t, False) for t in store.list_tests(project_id, kind or None, q, state, folder, application)
            if not (t["is_system"] and t["kind"] == "test")]
    last = {}
    for r in store.list_runs(project_id, limit=500):
        if r["kind"] == "test" and r["test_id"] not in last:
            last[r["test_id"]] = {"id": r["id"], "status": r["status"], "finished_at": r["finished_at"]}
    for t in rows:
        t["last_run"] = last.get(t["id"])
        if t["kind"] == "component":
            t["used_by_count"] = len(store.tests_using_component(project_id, t["id"]))
    if sort not in _TEST_SORTS:
        raise HTTPException(422, "sort must be one of " + ", ".join(_TEST_SORTS))
    # names and keys read A→Z by default; dates and last run newest first
    desc = (order or ("asc" if sort in ("name", "key", "state") else "desc")) == "desc"
    keyfn = {"updated": lambda t: t["updated_at"] or 0, "created": lambda t: t["created_at"] or 0,
             "name": lambda t: (t["name"] or "").casefold(), "key": lambda t: (len(t["test_key"]), t["test_key"]),
             "state": lambda t: t["state"],
             "last_run": lambda t: ((t.get("last_run") or {}).get("finished_at") or 0)}[sort]
    rows.sort(key=keyfn, reverse=desc)
    every = store.list_tests(project_id, kind or None)
    folders = sorted({t["folder"] for t in every if t["folder"]})
    counts = {f: sum(1 for t in every if t["folder"] == f and not (t["is_system"] and t["kind"] == "test")) for f in folders}
    return {"tests": rows, "folders": folders, "folder_counts": counts, "total": sum(1 for t in every if not (t["is_system"] and t["kind"] == "test"))}


@router.post(_P + "/tests", status_code=201)
async def create_test(project_id: int, body: TestIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    if body.kind not in ("test", "component"):
        raise HTTPException(422, "kind must be test or component")
    if body.application not in adapters.ADAPTERS:
        raise HTTPException(422, "Unknown application type")
    defn = ensure_ids(body.definition) if body.definition else empty_definition(body.application)
    defn["schema"] = SCHEMA
    defn.setdefault("application", body.application)
    bad = _reference_errors(project_id, defn)
    if bad:
        raise HTTPException(422, bad[0])
    t = store.create_test(project_id, user["id"], body.name, defn, kind=body.kind, description=body.description,
                          folder=body.folder, tags=body.tags, priority=body.priority)
    return _test_out(project_id, t)


@router.get(_P + "/tests/{test_id}")
async def get_test(project_id: int, test_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return _test_out(project_id, _need(store.get_test(project_id, test_id), "Test"))


@router.put(_P + "/tests/{test_id}")
async def update_test(project_id: int, test_id: int, body: TestMetaIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    t = _need(store.get_test(project_id, test_id), "Test")
    if t["is_system"]:
        raise HTTPException(409, "Built-in components cannot be edited")
    return _test_out(project_id, store.update_test_meta(project_id, test_id, body.model_dump(exclude_none=True)))


@router.delete(_P + "/tests/{test_id}")
async def delete_test(project_id: int, test_id: int, user: dict = Depends(get_current_user)):
    """Delete a draft that never ran and that nothing uses. Anything with history,
    an approval or dependants is retired instead (POST /state {"action": "retire"}),
    so evidence and audit stay intact. Versions and events are never removed."""
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    t = _need(store.get_test(project_id, test_id), "Test")
    blockers = store.test_delete_blockers(project_id, test_id)
    if blockers:
        return JSONResponse(status_code=409, content={
            "detail": f"{t['test_key']} cannot be deleted because " + "; ".join(blockers)
                      + ". Retire it instead: it stays in the history but can no longer run.",
            "blockers": blockers})
    store.delete_test(project_id, test_id, user["id"])
    _audit(AuditEvent.STUDIO_TEST_STATE, user, project_id, test_id, {"action": "delete", "test_key": t["test_key"]})
    return {"deleted": True, "test_key": t["test_key"]}


@router.post(_P + "/tests/{test_id}/versions", status_code=201)
async def save_version(project_id: int, test_id: int, body: VersionIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    t = _need(store.get_test(project_id, test_id), "Test")
    if t["is_system"]:
        raise HTTPException(409, "Built-in components cannot be edited")
    if t["state"] == "RETIRED":
        raise HTTPException(409, "A retired test cannot be edited")
    defn = ensure_ids(body.definition)
    defn["schema"] = SCHEMA
    errors = validate_definition(defn, adapters.all_action_meta())
    hard = [e for e in errors if "secret reference" in e]
    if hard:
        raise HTTPException(422, hard[0])
    bad = _reference_errors(project_id, defn, test_id)
    if bad:
        raise HTTPException(422, bad[0])
    v = store.add_version(project_id, test_id, user["id"], defn, body.change_note or "Edited")
    store.log_test_event(project_id, test_id, user["id"], "VERSION_SAVED", {"version": v})
    out = _test_out(project_id, store.get_test(project_id, test_id))
    out["saved_version"] = v
    return out


@router.get(_P + "/tests/{test_id}/versions/{version}")
async def get_version(project_id: int, test_id: int, version: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return _need(store.get_version(project_id, test_id, version), "Version")


@router.get(_P + "/tests/{test_id}/compare")
async def compare_versions(project_id: int, test_id: int, a: int, b: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    va = _need(store.get_version(project_id, test_id, a), "Version")
    vb = _need(store.get_version(project_id, test_id, b), "Version")
    meta = adapters.all_action_meta()
    from core.automation_studio.model import describe_step

    def flat(d):
        return {n["id"]: (p, describe_step(n, meta) if n.get("type") == "step" else n.get("type"), json.dumps(n, sort_keys=True))
                for n, _, p in iter_nodes(d.get("nodes") or []) if n.get("id")}
    fa, fb = flat(va["definition"]), flat(vb["definition"])
    return {"added": [{"id": k, "path": fb[k][0], "label": fb[k][1]} for k in fb if k not in fa],
            "removed": [{"id": k, "path": fa[k][0], "label": fa[k][1]} for k in fa if k not in fb],
            "changed": [{"id": k, "path": fb[k][0], "label": fb[k][1]} for k in fb if k in fa and fa[k][2] != fb[k][2]]}


class StateIn(BaseModel):
    action: str
    note: str = ""


@router.post(_P + "/tests/{test_id}/state")
async def change_state(project_id: int, test_id: int, body: StateIn, user: dict = Depends(get_current_user)):
    project = await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    t = _need(store.get_test(project_id, test_id), "Test")
    if t["is_system"]:
        raise HTTPException(409, "Built-in assets are managed by QAVA")
    meta = adapters.all_action_meta()
    v = store.get_version(project_id, test_id)
    d = (v or {}).get("definition") or {}
    errs = validate_definition(d, meta) + _reference_errors(project_id, d, test_id)
    if body.action == "submit":
        if errs:
            raise HTTPException(422, "Fix these before review: " + "; ".join(errs[:3]))
        store.set_test_state(project_id, test_id, "IN_REVIEW")
    elif body.action == "approve":
        if not has_project_permission(user, project, Permission.APPROVE_AUTOMATION):
            raise HTTPException(403, "'approve_automation' is required to approve")
        if errs:
            raise HTTPException(422, "Cannot approve: " + "; ".join(errs[:3]))
        if t["kind"] == "test" and assertion_count(d, meta) == 0:
            raise HTTPException(422, "Cannot approve a test with no verification step")
        todo = [n for n, _, _ in iter_nodes(d.get("nodes") or []) if n.get("type") == "comment" and n.get("todo")]
        if todo:
            raise HTTPException(422, f"Cannot approve: {len(todo)} placeholder(s) still need recording or a check")
        # VAPT-023: approval is a review step by a second person (checked after the
        # quality gates above, so an author still learns what to fix first).
        if t["state"] != "IN_REVIEW":
            raise HTTPException(409, "Submit this test for review before it can be approved")
        if not _self_approval_ok():
            parties = store.approval_parties(project_id, test_id, t["latest_version"])
            if user["id"] in (parties["last_edited_by"], parties["submitted_by"]):
                raise HTTPException(409, "You last edited or submitted this test, so someone else with "
                                         "'approve_automation' must approve it")
        store.set_test_state(project_id, test_id, "APPROVED", approved_version=t["latest_version"],
                             review_status="APPROVED" if t["review_status"] != "HUMAN_AUTHORED" else None)
    elif body.action == "reject":
        if not has_project_permission(user, project, Permission.APPROVE_AUTOMATION):
            raise HTTPException(403, "'approve_automation' is required")
        store.set_test_state(project_id, test_id, "DRAFT")
    elif body.action == "retire":
        store.set_test_state(project_id, test_id, "RETIRED")
    elif body.action == "restore":
        store.set_test_state(project_id, test_id, "DRAFT")
    else:
        raise HTTPException(422, "Unknown action")
    store.log_test_event(project_id, test_id, user["id"], body.action.upper(), {"note": body.note, "version": t["latest_version"]})
    _audit(AuditEvent.STUDIO_TEST_STATE, user, project_id, test_id, {"action": body.action, "version": t["latest_version"]})
    return _test_out(project_id, store.get_test(project_id, test_id))


@router.post(_P + "/tests/{test_id}/duplicate", status_code=201)
async def duplicate_test(project_id: int, test_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    t = _need(store.get_test(project_id, test_id), "Test")
    v = store.get_version(project_id, test_id)
    n = store.create_test(project_id, user["id"], f"{t['name']} (copy)", v["definition"], kind=t["kind"],
                          description=t["description"], folder=t["folder"], tags=t["tags"], priority=t["priority"],
                          change_note=f"Copied from {t['test_key']} v{t['latest_version']}")
    return _test_out(project_id, n)


class ExtractIn(BaseModel):
    node_ids: List[str]
    name: str = Field(min_length=1, max_length=120)
    parameterise: bool = True


@router.post(_P + "/tests/{test_id}/extract-component", status_code=201)
async def extract_component(project_id: int, test_id: int, body: ExtractIn, user: dict = Depends(get_current_user)):
    """Create a reusable component from selected top-level steps and call it in their place."""
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    t = _need(store.get_test(project_id, test_id), "Test")
    d = store.get_version(project_id, test_id)["definition"]
    picked = [n for n in d["nodes"] if n.get("id") in set(body.node_ids)]
    if not picked:
        raise HTTPException(422, "Select at least one top-level step")
    comp_def = {"schema": SCHEMA, "application": d.get("application", "generic_web"), "parameters": [], "nodes": picked}
    inputs = {}
    if body.parameterise:
        res = agents.parameterise(comp_def)
        comp_def = res["definition"]
        for c in res["columns"]:
            inputs[c] = {"kind": "literal", "value": res["row"][c]}
    comp = store.create_test(project_id, user["id"], body.name, comp_def, kind="component",
                             description=f"Extracted from {t['test_key']}", origin="extracted")
    first = d["nodes"].index(picked[0])
    rest = [n for n in d["nodes"] if n not in picked]
    rest.insert(first, {"id": f"n_c{comp['id']}_{int(time.time())}", "type": "component", "component_id": comp["id"],
                        "component_name": comp["name"], "inputs": inputs})
    d["nodes"] = rest
    store.add_version(project_id, test_id, user["id"], d, f"Steps moved into component {comp['test_key']}")
    return {"component": _test_out(project_id, store.get_test(project_id, comp["id"])),
            "test": _test_out(project_id, store.get_test(project_id, test_id))}


@router.post(_P + "/tests/{test_id}/parameterise", status_code=201)
async def parameterise_test(project_id: int, test_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    t = _need(store.get_test(project_id, test_id), "Test")
    res = agents.parameterise(store.get_version(project_id, test_id)["definition"])
    if not res["columns"]:
        raise HTTPException(422, "There are no typed values to turn into test data")
    name = f"{t['test_key']} data"
    existing = next((x for x in store.list_datasets(project_id) if x["name"] == name), None)
    ds = store.save_dataset(project_id, user["id"], name, res["columns"], [res["row"]],
                            f"Created from {t['test_key']}", existing["id"] if existing else None)
    v = store.add_version(project_id, test_id, user["id"], res["definition"], "Typed values turned into variables")
    return {"dataset": ds, "version": v, "columns": res["columns"]}


@router.post(_P + "/tests/{test_id}/variants", status_code=201)
async def test_variants(project_id: int, test_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    t = _need(store.get_test(project_id, test_id), "Test")
    created = []
    for var in agents.design_variants(store.get_version(project_id, test_id)["definition"])[:10]:
        n = store.create_test(project_id, user["id"], f"{t['name']} — {var['name']}", var["definition"],
                              description=f"{var['kind'].title()} variant of {t['test_key']} drafted by the Test Design "
                                          "agent. Review and add the expected response before approving.",
                              folder=t["folder"], tags=list(t["tags"] or []) + [var["kind"], "ai-drafted"],
                              origin="ai", review_status="NEEDS_REVIEW",
                              change_note=f"Drafted from {t['test_key']} v{t['latest_version']}")
        created.append({"id": n["id"], "test_key": n["test_key"], "name": n["name"], "kind": var["kind"]})
    if not created:
        raise HTTPException(422, "No field entries to vary in this test")
    return {"created": created}


class RunIn(BaseModel):
    environment_id: int
    browser: str = "chromium"
    dataset_id: Optional[int] = None
    version: Optional[int] = None


@router.post(_P + "/tests/{test_id}/run", status_code=201)
async def run_test(project_id: int, test_id: int, body: RunIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.RUN_AUTOMATION)
    t = _need(store.get_test(project_id, test_id), "Test")
    if t["kind"] != "test":
        raise HTTPException(422, "Components run as part of a test")
    env = _need(store.get_environment(project_id, body.environment_id), "Environment")
    if body.dataset_id and not store.get_dataset(project_id, body.dataset_id):
        raise HTTPException(404, "Data set not found")
    try:
        run = service.enqueue_test_run(project_id, user["id"], t, env, version=body.version, browser=body.browser,
                                       dataset_id=body.dataset_id)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    _audit(AuditEvent.STUDIO_RUN_REQUESTED, user, project_id, run["id"], {"test": t["test_key"], "env": env["name"]})
    return {"run": run}


@router.get(_P + "/tests/{test_id}/guide")
async def training_guide(project_id: int, test_id: int, run_id: Optional[int] = None, user: dict = Depends(get_current_user)):
    """Step-by-step guide built from a real run's screenshots (latest passing run by default)."""
    await _project(project_id, user)
    t = _need(store.get_test(project_id, test_id), "Test")
    runs = store.list_runs(project_id, limit=50, test_id=test_id)
    run = next((r for r in runs if (run_id and r["id"] == run_id) or (not run_id and r["status"] in ("PASSED", "NOT_VERIFIED"))), None)
    if not run:
        return {"test": {"id": t["id"], "name": t["name"], "test_key": t["test_key"]}, "run": None, "steps": [],
                "note": "Run this test successfully once to build its guide from real screenshots."}
    steps = [s for s in store.list_run_steps(project_id, run["id"]) if s["status"] in ("PASSED", "DONE")
             and s["action"] not in ("wait_idle", "wait_seconds", "decision", "component")]
    return {"test": {"id": t["id"], "name": t["name"], "test_key": t["test_key"], "description": t["description"]},
            "run": {"id": run["id"], "status": run["status"], "finished_at": run["finished_at"]},
            "steps": [{"n": i + 1, "title": s["description"], "action": s["action"], "screenshot": s["screenshot"],
                       "detail": s["actual"] if s["action"].startswith("assert") else ""} for i, s in enumerate(steps)]}


# ── objects ──────────────────────────────────────────────────────────────────

class ObjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    page: str = ""
    object_type: str = "element"
    application_type: str = "generic_web"
    candidates: List[Dict[str, str]]
    frame_path: str = ""
    sensitive: bool = False


class ObjectVersionIn(BaseModel):
    candidates: List[Dict[str, str]]
    reason: str = Field(min_length=1, max_length=300)


def _obj_out(o: dict, used: Dict[int, list]) -> dict:
    o["fragility"] = fragility(o.get("candidates") or [])
    o["used_by"] = used.get(o["id"], [])
    return o


@router.get(_P + "/objects")
async def list_objects(project_id: int, q: str = "", user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    used = store.objects_used_by(project_id)
    return {"objects": [_obj_out(o, used) for o in store.list_objects(project_id, q)]}


@router.post(_P + "/objects", status_code=201)
async def create_object(project_id: int, body: ObjectIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    errs = validate_definition({"schema": SCHEMA, "nodes": [{"id": "x", "type": "step", "action": "click",
                                                             "target": {"candidates": body.candidates}}]})
    if errs:
        raise HTTPException(422, errs[0])
    # the same element (same application, page and locators) is reused, never duplicated
    existing = store.find_object(project_id, body.application_type, body.page, body.candidates)
    if existing:
        out = _obj_out(existing, store.objects_used_by(project_id))
        out["existing"] = True
        return out
    o = store.create_object(project_id, user["id"], body.name, body.candidates, page=body.page, object_type=body.object_type,
                            application_type=body.application_type, frame_path=body.frame_path, sensitive=body.sensitive)
    return _obj_out(o, {})


@router.get(_P + "/objects/{object_id}")
async def get_object(project_id: int, object_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    o = _obj_out(_need(store.get_object(project_id, object_id), "Object"), store.objects_used_by(project_id))
    o["versions"] = store.list_object_versions(project_id, object_id)
    return o


@router.put(_P + "/objects/{object_id}")
async def update_object(project_id: int, object_id: int, body: Dict[str, Any], user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    _need(store.get_object(project_id, object_id), "Object")
    return store.update_object_meta(project_id, object_id, body)


@router.post(_P + "/objects/{object_id}/versions", status_code=201)
async def new_object_version(project_id: int, object_id: int, body: ObjectVersionIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    errs = validate_definition({"schema": SCHEMA, "nodes": [{"id": "x", "type": "step", "action": "click",
                                                             "target": {"candidates": body.candidates}}]})
    if errs:
        raise HTTPException(422, errs[0])
    return _need(store.new_object_version(project_id, object_id, user["id"], body.candidates, body.reason), "Object")


@router.get(_P + "/locator-report")
async def locator_report(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return {"objects": agents.locator_report(project_id)}


# ── test data ────────────────────────────────────────────────────────────────

class DatasetIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    columns: List[str]
    rows: List[Dict[str, Any]] = Field(default_factory=list)


def _clean_dataset(body: DatasetIn) -> DatasetIn:
    for c in body.columns:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", c):
            raise HTTPException(422, f"Column '{c}' must be a simple name (letters, digits, underscore)")
        if re.search(r"password|secret|token|otp", c, re.I):
            raise HTTPException(422, f"Column '{c}' looks sensitive: store it as a project secret instead")
    if len(body.rows) > 500:
        raise HTTPException(422, "A data set can hold up to 500 rows")
    body.rows = [{c: ("" if r.get(c) is None else str(r.get(c)))[:2000] for c in body.columns} for r in body.rows]
    return body


@router.get(_P + "/datasets")
async def list_datasets(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return {"datasets": store.list_datasets(project_id)}


@router.post(_P + "/datasets", status_code=201)
async def create_dataset(project_id: int, body: DatasetIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    b = _clean_dataset(body)
    try:
        return store.save_dataset(project_id, user["id"], b.name, b.columns, b.rows, b.description)
    except Exception as _err:
        raise HTTPException(409, "A data set with this name already exists") from _err


@router.put(_P + "/datasets/{dataset_id}")
async def update_dataset(project_id: int, dataset_id: int, body: DatasetIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    _need(store.get_dataset(project_id, dataset_id), "Data set")
    b = _clean_dataset(body)
    return store.save_dataset(project_id, user["id"], b.name, b.columns, b.rows, b.description, dataset_id)


@router.delete(_P + "/datasets/{dataset_id}")
async def delete_dataset(project_id: int, dataset_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    _need(store.delete_dataset(project_id, dataset_id), "Data set")
    return {"deleted": True}


@router.post(_P + "/datasets/import", status_code=201)
async def import_dataset(project_id: int, name: str = Form(...), file: UploadFile = File(...),
                         user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    raw = await file.read(MAX_UPLOAD_MB * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise HTTPException(413, "CSV files up to 2 MB")
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig", errors="replace"))))
    cols = [c.strip() for c in (rows[0].keys() if rows else [])]
    b = _clean_dataset(DatasetIn(name=name, columns=cols, rows=[{k.strip(): v for k, v in r.items()} for r in rows]))
    return store.save_dataset(project_id, user["id"], b.name, b.columns, b.rows, f"Imported from {file.filename}")


# ── suites and schedules ─────────────────────────────────────────────────────

class SuiteIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    members: List[Dict[str, Any]] = Field(default_factory=list)
    parallelism: int = 1
    stop_on_failure: bool = False
    browsers: List[str] = Field(default_factory=lambda: ["chromium"])
    environment_id: Optional[int] = None
    tags: List[str] = Field(default_factory=list)


def _check_suite(project_id: int, body: SuiteIn) -> dict:
    ids = []
    for i, m in enumerate(body.members):
        t = store.get_test(project_id, int(m.get("test_id", 0)))
        if not t or t["kind"] != "test":
            raise HTTPException(422, f"Suite member {i + 1} is not a test in this project")
        if m.get("dataset_id") and not store.get_dataset(project_id, int(m["dataset_id"])):
            raise HTTPException(422, f"Suite member {i + 1}: data set not found")
        ids.append(t["id"])
        m["order"] = i + 1
    for m in body.members:
        for d in m.get("depends_on") or []:
            if int(d) not in ids or ids.index(int(d)) >= ids.index(int(m["test_id"])):
                raise HTTPException(422, "A test can only depend on a test that comes before it in the suite")
    bad = [b for b in body.browsers if b not in ("chromium", "firefox", "webkit", "msedge", "chrome")]
    if bad or not body.browsers:
        raise HTTPException(422, "Choose at least one supported browser")
    if body.environment_id and not store.get_environment(project_id, body.environment_id):
        raise HTTPException(422, "Environment not found")
    return body.model_dump()


def _suite_out(project_id: int, s: dict) -> dict:
    names = {t["id"]: t for t in store.list_tests(project_id, "test")}
    for m in s.get("members") or []:
        t = names.get(int(m["test_id"]))
        m["test_key"], m["name"], m["state"] = (t or {}).get("test_key"), (t or {}).get("name"), (t or {}).get("state")
    runs = store.list_runs(project_id, limit=10, suite_id=s["id"])
    s["recent_runs"] = [{"id": r["id"], "status": r["status"], "created_at": r["created_at"]} for r in runs if r["kind"] == "suite"]
    return s


@router.get(_P + "/suites")
async def list_suites(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return {"suites": [_suite_out(project_id, s) for s in store.list_suites(project_id)]}


@router.post(_P + "/suites", status_code=201)
async def create_suite(project_id: int, body: SuiteIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    return _suite_out(project_id, store.save_suite(project_id, user["id"], _check_suite(project_id, body)))


@router.put(_P + "/suites/{suite_id}")
async def update_suite(project_id: int, suite_id: int, body: SuiteIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    _need(store.get_suite(project_id, suite_id), "Suite")
    return _suite_out(project_id, store.save_suite(project_id, user["id"], _check_suite(project_id, body), suite_id))


@router.delete(_P + "/suites/{suite_id}")
async def delete_suite(project_id: int, suite_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    _need(store.delete_suite(project_id, suite_id), "Suite")
    return {"deleted": True}


class SuiteRunIn(BaseModel):
    environment_id: Optional[int] = None
    browsers: Optional[List[str]] = None


@router.post(_P + "/suites/{suite_id}/run", status_code=201)
async def run_suite(project_id: int, suite_id: int, body: SuiteRunIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.RUN_AUTOMATION)
    s = _need(store.get_suite(project_id, suite_id), "Suite")
    env = _need(store.get_environment(project_id, body.environment_id or s.get("environment_id") or 0), "Environment")
    try:
        run = service.enqueue_suite(project_id, user["id"], s, env, browsers=body.browsers)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    _audit(AuditEvent.STUDIO_RUN_REQUESTED, user, project_id, run["id"], {"suite": s["name"], "env": env["name"]})
    return {"run": run}


class ScheduleIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    suite_id: int
    environment_id: int
    interval_minutes: int = 0
    daily_at: str = ""


@router.get(_P + "/schedules")
async def list_schedules(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return {"schedules": store.list_schedules(project_id)}


@router.post(_P + "/schedules", status_code=201)
async def create_schedule(project_id: int, body: ScheduleIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    _need(store.get_suite(project_id, body.suite_id), "Suite")
    _need(store.get_environment(project_id, body.environment_id), "Environment")
    if body.interval_minutes and not 15 <= body.interval_minutes <= 10080:
        raise HTTPException(422, "Interval must be between 15 minutes and 7 days")
    if not body.interval_minutes and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", body.daily_at or ""):
        raise HTTPException(422, "Give an interval or a daily time (HH:MM)")
    data = body.model_dump()
    data["next_run_at"] = service.next_schedule_time(data, time.time())
    return store.save_schedule(project_id, user["id"], data)


@router.patch(_P + "/schedules/{schedule_id}")
async def toggle_schedule(project_id: int, schedule_id: int, body: Dict[str, Any], user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    s = next((x for x in store.list_schedules(project_id) if x["id"] == schedule_id), None)
    _need(s, "Schedule")
    enabled = bool(body.get("enabled"))
    store.update_schedule(project_id, schedule_id, {"enabled": 1 if enabled else 0,
                                                    "next_run_at": service.next_schedule_time(s, time.time()) if enabled else None})
    return {"enabled": enabled}


@router.delete(_P + "/schedules/{schedule_id}")
async def delete_schedule(project_id: int, schedule_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    _need(store.delete_schedule(project_id, schedule_id), "Schedule")
    return {"deleted": True}


# ── runs and evidence ────────────────────────────────────────────────────────

@router.get(_P + "/runs")
async def list_runs(project_id: int, test_id: Optional[int] = None, suite_id: Optional[int] = None, limit: int = 100,
                    user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    runs = store.list_runs(project_id, limit=min(limit, 500), test_id=test_id, suite_id=suite_id,
                           top_level_only=not (test_id or suite_id))
    names = {t["id"]: t for t in store.list_tests(project_id)}
    suites = {s["id"]: s["name"] for s in store.list_suites(project_id)}
    envs = {e["id"]: e["name"] for e in store.list_environments(project_id)}
    for r in runs:
        t = names.get(r.get("test_id"))
        r["test_name"], r["test_key"] = (t or {}).get("name"), (t or {}).get("test_key")
        r["suite_name"] = suites.get(r.get("suite_id"))
        r["environment_name"] = envs.get(r.get("environment_id"))
    return {"runs": runs, "runners_online": sum(1 for w in _runners(project_id) if w["online"])}


@router.get(_P + "/runs/{run_id}")
async def get_run(project_id: int, run_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return _need(service.run_detail(project_id, run_id), "Run")


@router.get(_P + "/runs/{run_id}/analysis")
async def run_analysis(project_id: int, run_id: int, user: dict = Depends(get_current_user)):
    """Failure analysis from this run's recorded evidence (steps, messages,
    locators tried, screenshots, logs, environment, data). A possible cause,
    never a confirmed one."""
    await _project(project_id, user)
    run = _need(store.get_run(project_id, run_id), "Run")
    return await asyncio.to_thread(intelligence.failure_analysis, project_id, run)


@router.post(_P + "/runs/{run_id}/analysis/ai", dependencies=[_REQUIRE_CREATE_JOB])
async def run_analysis_ai(project_id: int, run_id: int, user: dict = Depends(get_current_user)):
    """Optional AI hypotheses over the same evidence. Each must cite evidence
    ids; uncited ones are dropped. 503 when no AI provider is available."""
    await _project(project_id, user, Permission.RUN_AUTOMATION)
    run = _need(store.get_run(project_id, run_id), "Run")
    analysis = await asyncio.to_thread(intelligence.failure_analysis, project_id, run)
    if not analysis.get("applicable"):
        raise HTTPException(409, analysis.get("note") or "This run did not fail")
    try:
        return await asyncio.to_thread(intelligence.failure_analysis_ai, analysis, intelligence.get_llm())
    except intelligence.AIUnavailable as e:
        raise HTTPException(503, f"AI failure analysis is not available: {e}") from e


@router.post(_P + "/runs/{run_id}/cancel")
async def cancel_run(project_id: int, run_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.RUN_AUTOMATION)
    _need(store.get_run(project_id, run_id), "Run")
    r = store.request_cancel(project_id, run_id)
    _audit(AuditEvent.STUDIO_RUN_CANCELLED, user, project_id, run_id)
    return r


@router.post(_P + "/runs/{run_id}/rerun", status_code=201)
async def rerun(project_id: int, run_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.RUN_AUTOMATION)
    r = _need(store.get_run(project_id, run_id), "Run")
    env = _need(store.get_environment(project_id, r["environment_id"] or 0), "Environment")
    try:
        if r["kind"] == "suite":
            new = service.enqueue_suite(project_id, user["id"], _need(store.get_suite(project_id, r["suite_id"]), "Suite"), env)
        else:
            t = _need(store.get_test(project_id, r["test_id"]), "Test")
            new = service.enqueue_test_run(project_id, user["id"], t, env, version=r["test_version"], browser=r["browser"],
                                           dataset_id=r["dataset_id"], trigger=f"rerun:{run_id}")
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    _audit(AuditEvent.STUDIO_RUN_REQUESTED, user, project_id, new["id"], {"rerun_of": run_id})
    return {"run": new}


def _evidence_path(project_id: int, run: dict, name: str) -> Path:
    if not _SAFE_NAME.match(name or ""):
        raise HTTPException(404, "Not found")
    base = service.evidence_dir(project_id, run["id"]).resolve()
    p = (base / name).resolve()
    if base not in p.parents or not p.is_file():
        raise HTTPException(404, "Not found")
    return p


@router.get(_P + "/runs/{run_id}/evidence/{name}")
async def get_evidence(project_id: int, run_id: int, name: str, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    run = _need(store.get_run(project_id, run_id), "Run")
    return FileResponse(_evidence_path(project_id, run, name), media_type="image/jpeg",
                        headers={"Cache-Control": "private, max-age=3600"})


@router.get(_P + "/runs/{run_id}/report.html")
async def run_report(project_id: int, run_id: int, user: dict = Depends(get_current_user)):
    """Self-contained evidence pack (screenshots inlined) for download and sign-off."""
    project = await _project(project_id, user)
    run = _need(service.run_detail(project_id, run_id), "Run")
    import base64
    e = html.escape
    rows = []
    for s in run["steps"][:400]:
        img = ""
        if s.get("screenshot"):
            try:
                data = _evidence_path(project_id, run, s["screenshot"]).read_bytes()
                img = f'<img src="data:image/jpeg;base64,{base64.b64encode(data).decode()}" alt="step {e(s["path"])}">'
            except HTTPException:
                pass
        rows.append(f"<tr class='{e(s['status'])}'><td>{e(s['path'])}</td><td>{e(s['iteration'] or '')}</td>"
                    f"<td>{e(s['description'])}</td><td><b>{e(s['status'])}</b></td><td>{e(s['message'])}"
                    f"{'<br>Expected: ' + e(s['expected']) if s['expected'] else ''}"
                    f"{'<br>Actual: ' + e(s['actual']) if s['actual'] else ''}</td><td>{img}</td></tr>")
    rca = run.get("rca") or {}
    fixture = "<p class='warn'>Executed against a FIXTURE environment (local test application), not a customer system.</p>" \
        if run.get("is_fixture_environment") else ""
    body = f"""<!doctype html><html><head><meta charset="utf-8"><title>QAVA run #{run_id}</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;margin:24px;color:#2f2f39}}table{{border-collapse:collapse;width:100%}}
td,th{{border:1px solid #ddd;padding:6px;vertical-align:top;font-size:13px}}img{{max-width:420px}}
.FAILED td{{background:#fee2e2}}.BLOCKED td{{background:#fef3c7}}.NOT_RUN td,.SKIPPED td{{color:#888}}
.warn{{background:#fef3c7;padding:8px}}h1{{font-size:20px}}</style></head><body>
<h1>QAVA Automation Studio — run #{run_id}: {e(run['status'])}</h1>{fixture}
<p>Project: {e(project['name'])} · {'Suite: ' + e(run.get('suite_name') or '') if run['kind'] == 'suite' else 'Test: ' + e((run.get('test_key') or '') + ' ' + (run.get('test_name') or '')) + ' v' + str(run.get('test_version'))}
· Environment: {e(run.get('environment_name') or '')} · Browser: {e(run['browser'])}<br>
Started: {e(time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(run['started_at'])) if run.get('started_at') else '-')}
· Finished: {e(time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(run['finished_at'])) if run.get('finished_at') else '-')}</p>
<p><b>Verdict:</b> {e(run['verdict_reason'])}</p>
{('<p><b>Why it failed:</b> ' + e(rca.get('title', '')) + ' — ' + e(rca.get('explanation', '')) + '<br><b>What to do:</b> ' + e(rca.get('recommendation', '')) + '</p>') if rca.get('title') else ''}
<table><tr><th>Step</th><th>Data</th><th>Description</th><th>Status</th><th>Detail</th><th>Evidence</th></tr>{''.join(rows)}</table>
<p style="color:#888;font-size:12px">Generated {e(time.strftime('%Y-%m-%d %H:%M:%S'))} by QAVA. Secrets are masked in values and screenshots.</p>
</body></html>"""
    return HTMLResponse(body, headers={"Content-Disposition": f'attachment; filename="qava-run-{run_id}.html"'})


@router.get(_P + "/reports")
async def reports(project_id: int, days: int = 30, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    since = time.time() - max(1, min(days, 365)) * 86400
    runs = [r for r in store.list_runs(project_id, limit=5000) if r["kind"] == "test" and (r["finished_at"] or 0) >= since
            and r["status"] in store.TERMINAL_RUN_STATES]
    tests = {t["id"]: t for t in store.list_tests(project_id)}
    by_test: Dict[int, List[str]] = {}
    for r in sorted(runs, key=lambda x: x["finished_at"]):
        by_test.setdefault(r["test_id"], []).append(r["status"])
    per_test = []
    for tid, seq in by_test.items():
        t = tests.get(tid) or {}
        flips = sum(1 for a, b in zip(seq, seq[1:]) if (a == "PASSED") != (b == "PASSED"))
        per_test.append({"test_id": tid, "test_key": t.get("test_key"), "name": t.get("name"), "runs": len(seq),
                         "passed": seq.count("PASSED"), "failed": seq.count("FAILED"),
                         "not_verified": seq.count("NOT_VERIFIED"), "blocked": seq.count("BLOCKED"),
                         "pass_rate": round(seq.count("PASSED") / len(seq), 3), "flip_rate": round(flips / max(1, len(seq) - 1), 3),
                         "last": seq[-1]})
    per_test.sort(key=lambda x: (x["pass_rate"], -x["runs"]))
    by_app: Dict[str, Dict[str, int]] = {}
    for r in runs:
        app = (tests.get(r["test_id"]) or {}).get("application_type", "?")
        by_app.setdefault(app, {}).setdefault(r["status"], 0)
        by_app[app][r["status"]] += 1
    causes: Dict[str, int] = {}
    for r in runs:
        c = (r.get("rca") or {}).get("title")
        if c:
            causes[c] = causes.get(c, 0) + 1
    durations = [(r["finished_at"] - r["started_at"]) for r in runs if r.get("started_at") and r.get("finished_at")]
    # trend: daily buckets up to 31 days, weekly beyond (so the chart stays readable)
    span = max(1, min(days, 365))
    bucket = 86400 if span <= 31 else 7 * 86400
    n = int((span * 86400) // bucket)
    now = time.time()
    trend = []
    for i in range(n - 1, -1, -1):
        lo, hi = now - (i + 1) * bucket, now - i * bucket
        b = [r for r in runs if lo <= (r["finished_at"] or 0) < hi]
        trend.append({"start": lo, "label": time.strftime("%m-%d", time.localtime(hi if bucket == 86400 else lo)),
                      "runs": len(b), **{s: sum(1 for r in b if r["status"] == s) for s in store.TERMINAL_RUN_STATES}})
    by_browser: Dict[str, Dict[str, int]] = {}
    for r in runs:
        by_browser.setdefault(r.get("browser") or "chromium", {}).setdefault(r["status"], 0)
        by_browser[r.get("browser") or "chromium"][r["status"]] += 1
    return {"days": days, "total_runs": len(runs), "trend": trend, "bucket": "day" if bucket == 86400 else "week",
            "by_browser": by_browser,
            "status_counts": {s: sum(1 for r in runs if r["status"] == s) for s in store.TERMINAL_RUN_STATES},
            "fixture_runs": sum(1 for r in runs if r.get("is_fixture_environment")),
            "per_test": per_test, "by_application": by_app, "failure_causes": causes,
            "avg_duration_s": round(sum(durations) / len(durations), 1) if durations else None}


# ── recorder (portal side) ───────────────────────────────────────────────────

class RecSessionIn(BaseModel):
    environment_id: int
    name: str = Field(default="", max_length=160)
    test_id: Optional[int] = None


@router.post(_P + "/recorder/sessions", status_code=201)
async def start_recording(project_id: int, body: RecSessionIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    env = _need(store.get_environment(project_id, body.environment_id), "Environment")
    if env["tier"] == "PROD":
        raise HTTPException(422, "Recording against PROD is not allowed")
    if env.get("enabled") is False:
        raise HTTPException(422, "This environment is deactivated; activate it in Environments to record here")
    if body.test_id:
        _need(store.get_test(project_id, body.test_id), "Test")
    s = store.create_recorder_session(project_id, env["id"], user["id"], body.name or "New recording",
                                      env["allowed_hosts"], env["application_type"], body.test_id)
    s["base_url"] = env["base_url"]
    return s


@router.get(_P + "/recorder/sessions")
async def recording_sessions(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return {"sessions": store.list_recorder_sessions(project_id)}


def _recording(project_id: int, s: dict):
    """Normalise a session's events and apply its side-panel edits.

    Returns (definition, elements, warnings, event_count). One code path for the
    Studio preview, the extension's step list and the saved test."""
    events = store.list_recorder_events(project_id, s["id"])
    env = store.get_environment(project_id, s["environment_id"]) or {}
    defn, elements, warnings = normalizer.normalize(events, s["application_type"], env.get("base_url", ""))
    defn, elements, notes = normalizer.apply_edits(defn, elements, s.get("edits") or {})
    # an element QAVA could not identify reliably is flagged, never guessed at run time
    for i, n in enumerate(defn["nodes"], 1):
        el = elements[n["_el"]] if "_el" in n else None
        if el is not None:
            f = fragility(el.get("candidates") or [])
            el["fragility"] = f
            if f["level"] == "BROKEN":
                notes.append(f"Step {i}: '{el.get('name') or 'an element'}' could not be identified (no usable locator). "
                             "Remove the step or give it a locator in the Flow Builder before running.")
            elif f["level"] == "FRAGILE":
                notes.append(f"Step {i}: '{el.get('name') or 'an element'}' has only weak locators "
                             f"({'; '.join(f['reasons'][:2]) or 'position or generated ids'}); review it before running.")
    return defn, elements, warnings + notes, len(events)


@router.get(_P + "/recorder/sessions/{session_id}")
async def recording_status(project_id: int, session_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    s = _need(store.get_recorder_session(project_id, session_id), "Recording")
    defn, elements, warnings, n_events = _recording(project_id, s)
    if s["pairing_code"].startswith("USED-"):
        s["pairing_code"] = None
    edits = s.pop("edits", None) or {}
    steps = normalizer.preview(defn, elements)
    for st_, n in zip(steps, defn["nodes"]):
        if "_el" in n and st_.get("element") is not None:
            st_["element"]["fragility"] = elements[n["_el"]].get("fragility")
    return {"session": s, "events": n_events, "steps": steps, "warnings": warnings, "edits": edits,
            "connections": [c["name"] for c in store.list_connections(project_id, s["environment_id"])]}


class RecFinishIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    folder: str = Field(default="", max_length=120)


class RecEditsIn(BaseModel):
    edits: Dict[str, Any]


@router.put(_P + "/recorder/sessions/{session_id}/edits")
async def recording_edits(project_id: int, session_id: int, body: RecEditsIn, user: dict = Depends(get_current_user)):
    """Edit, remove and reorder recorded steps from the Studio before saving. The
    same edit document and safety rules as the extension's side panel
    (normalizer.validate_edits / apply_edits); the raw events are never changed."""
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    s = _need(store.get_recorder_session(project_id, session_id), "Recording")
    if s["status"] in ("FINISHED", "DISCARDED", "REVOKED"):
        raise HTTPException(409, "This recording was already closed")
    clean, problems = normalizer.validate_edits(body.edits)
    if problems:
        raise HTTPException(422, "; ".join(problems[:6]))
    store.set_recorder_edits(project_id, session_id, clean)
    return await recording_status(project_id, session_id, user)


@router.post(_P + "/recorder/sessions/{session_id}/finish")
async def finish_recording(project_id: int, session_id: int, body: RecFinishIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    s = _need(store.get_recorder_session(project_id, session_id), "Recording")
    return _save_recording(project_id, s, user, body)


def _save_recording(project_id: int, s: dict, user: dict, body: "RecFinishIn") -> dict:
    session_id = s["id"]
    if s["status"] in ("FINISHED", "DISCARDED", "REVOKED"):
        raise HTTPException(409, "This recording was already closed")
    defn, elements, warnings, n_events = _recording(project_id, s)
    if not n_events:
        raise HTTPException(422, "Nothing was recorded yet")
    if not defn["nodes"]:
        raise HTTPException(422, "Every recorded step was removed; there is nothing to save")
    defn = normalizer.finalize_ids(defn)
    defn, created = normalizer.materialise(project_id, user["id"], defn, elements)
    if s.get("test_id"):
        t = _need(store.get_test(project_id, s["test_id"]), "Test")
        old = store.get_version(project_id, t["id"])["definition"]
        old["nodes"] = (old.get("nodes") or []) + defn["nodes"]
        store.add_version(project_id, t["id"], user["id"], old, f"Recorded {len(defn['nodes'])} more steps")
        tid = t["id"]
    else:
        t = store.create_test(project_id, user["id"], body.name, defn, folder=body.folder, origin="recorded",
                              change_note=f"Recorded {len(defn['nodes'])} steps", tags=["recorded"])
        tid = t["id"]
    store.finish_recorder_session(project_id, session_id, "FINISHED", tid)
    _audit(AuditEvent.STUDIO_RECORDING_SAVED, user, project_id, tid, {"session": session_id, "steps": len(defn["nodes"]),
                                                                      "objects_created": len(created)})
    return {"test": _test_out(project_id, store.get_test(project_id, tid)), "objects_created": len(created),
            "warnings": warnings}


@router.post(_P + "/recorder/sessions/{session_id}/discard")
async def discard_recording(project_id: int, session_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    _need(store.get_recorder_session(project_id, session_id), "Recording")
    store.finish_recorder_session(project_id, session_id, "DISCARDED")
    return {"discarded": True}


# ── recorder (extension side, session-token auth) ────────────────────────────

def _bearer(authorization: Optional[str]) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Missing token")
    return authorization.split(" ", 1)[1].strip()


async def _rec_session(authorization: Optional[str]) -> dict:
    s = store.recorder_session_by_token(_bearer(authorization))
    if not s:
        raise HTTPException(401, "This recording session has ended or the token is not valid")
    user = await _db.get_user_by_id(s["user_id"])
    project = await _db.get_project_for_user(s["project_id"], user) if user else None
    if not project:
        store.finish_recorder_session(s["project_id"], s["id"], "REVOKED")
        raise HTTPException(403, "Project access was revoked; recording stopped")
    await _db.attach_effective_role(project, user)
    if not has_project_permission(user, project, Permission.AUTHOR_AUTOMATION):
        store.finish_recorder_session(s["project_id"], s["id"], "REVOKED")
        raise HTTPException(403, "'author_automation' is no longer granted; recording stopped")
    s["_user"] = user
    return s


class ClaimIn(BaseModel):
    pairing_code: str = Field(min_length=4, max_length=40)


@router.post("/api/studio/recorder/claim")
async def recorder_claim(body: ClaimIn, request: Request):
    # VAPT-032: anonymous endpoint; failed guesses are limited per client address.
    from core.security_events import log_security_event, request_ip
    ip = request_ip(request) or "unknown"
    if _claim_limiter.blocked(ip):
        log_security_event("STUDIO_RECORDER_CLAIM_THROTTLED", request, detail="pairing-code attempts limited")
        raise HTTPException(429, "Too many pairing attempts. Wait a minute and try again.",
                            headers={"Retry-After": "60"})
    got = store.claim_recorder_session(body.pairing_code)
    if not got:
        _claim_limiter.fail(ip)
        raise HTTPException(404, "Pairing code not recognised, already used or expired")
    s, token = got
    env = store.get_environment(s["project_id"], s["environment_id"]) or {}
    project = await _db.get_project_for_user(s["project_id"], await _db.get_user_by_id(s["user_id"]) or {"id": 0})
    ad = adapters.get(s["application_type"])
    return {"token": token, "session_id": s["id"], "expires_at": s["expires_at"],
            "context": {"project": (project or {}).get("name"), "environment": env.get("name"), "tier": env.get("tier"),
                        "base_url": env.get("base_url"), "allowed_hosts": s["allowed_hosts"],
                        "application_type": s["application_type"], "application_name": ad.name,
                        "preferred_attributes": ad.preferred_attributes, "excluded_attributes": ad.excluded_attributes,
                        "recording_name": s["name"]}}


class EventsIn(BaseModel):
    events: List[Dict[str, Any]] = Field(max_length=500)


@router.post("/api/studio/recorder/events")
async def recorder_events(body: EventsIn, authorization: Optional[str] = Header(None)):
    s = await _rec_session(authorization)
    clean, rejected = [], 0
    for e in body.events:
        try:
            seq = int(e.get("seq"))
        except (TypeError, ValueError):
            rejected += 1
            continue
        if not host_allowed(str(e.get("url") or ""), s["allowed_hosts"]):
            rejected += 1
            continue
        el = e.get("element") or {}
        attrs = el.get("attributes") or {}
        # Defence in depth: the extension redacts at capture; the server refuses to store a value anyway.
        name = str(el.get("label") or el.get("name") or attrs.get("name") or attrs.get("id") or "")
        if el.get("sensitive") or str(el.get("type", "")).lower() == "password" or \
                str(attrs.get("type", "")).lower() == "password" or \
                (e.get("type") in ("input", "change") and is_sensitive(name, e.get("value"), str(el.get("type", "")))):
            e["value"], e["value_redacted"] = None, True
            el["sensitive"] = True
        attrs.pop("value", None)
        e["seq"] = seq
        clean.append(e)
    res = store.add_recorder_events(s, clean)
    res["rejected"] = rejected
    return res


@router.get("/api/studio/recorder/session")
async def recorder_session_state(authorization: Optional[str] = Header(None)):
    s = await _rec_session(authorization)
    return {"session_id": s["id"], "status": s["status"], "last_seq": s["last_seq"], "expires_at": s["expires_at"],
            "paused": s["paused"]}


def _ext_steps(s: dict) -> dict:
    defn, elements, warnings, n_events = _recording(s["project_id"], s)
    return {"steps": normalizer.preview(defn, elements), "warnings": warnings, "events": n_events,
            "last_seq": s["last_seq"], "edits": s.get("edits") or {}, "paused": s["paused"],
            "connections": [c["name"] for c in store.list_connections(s["project_id"], s["environment_id"])],
            "actions": [{"action": k, "label": v[4], "needs_target": v[0], "takes_value": v[1], "is_assertion": v[2]}
                        for k, v in ACTIONS.items() if k != "sign_in"],
            "strategies": list(LOCATOR_STRATEGIES)}


@router.get("/api/studio/recorder/steps")
async def recorder_steps(authorization: Optional[str] = Header(None)):
    """The canonical steps of the open recording, with the panel's edits applied."""
    return _ext_steps(await _rec_session(authorization))


class EditsIn(BaseModel):
    edits: Dict[str, Any]


@router.put("/api/studio/recorder/edits")
async def recorder_edits(body: EditsIn, authorization: Optional[str] = Header(None)):
    s = await _rec_session(authorization)
    clean, problems = normalizer.validate_edits(body.edits)
    if problems:
        raise HTTPException(422, "; ".join(problems[:6]))
    store.set_recorder_edits(s["project_id"], s["id"], clean)
    s["edits"] = clean
    return _ext_steps(s)


class PauseIn(BaseModel):
    paused: bool


@router.post("/api/studio/recorder/pause")
async def recorder_pause(body: PauseIn, authorization: Optional[str] = Header(None)):
    s = await _rec_session(authorization)
    store.set_recorder_paused(s["project_id"], s["id"], body.paused)
    return {"paused": body.paused}


@router.post("/api/studio/recorder/finish")
async def recorder_finish(body: RecFinishIn, authorization: Optional[str] = Header(None)):
    """Stop & save from the extension: the same save path as the Studio's button."""
    s = await _rec_session(authorization)
    out = _save_recording(s["project_id"], s, s.pop("_user"), body)
    out["studio_path"] = f"/app/automation-studio"
    return out


# ── discovery ────────────────────────────────────────────────────────────────

@router.get(_P + "/sources")
async def list_sources(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return {"sources": store.list_sources(project_id), "kinds": discovery.SOURCE_KINDS}


@router.post(_P + "/sources", status_code=201)
async def add_source(project_id: int, title: str = Form(...), kind: str = Form("OTHER"), text: str = Form(""),
                     file: Optional[UploadFile] = File(None), user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    if kind not in discovery.SOURCE_KINDS:
        raise HTTPException(422, "Unknown document type")
    filename = ""
    if file is not None and file.filename:
        raw = await file.read(MAX_UPLOAD_MB * 1024 * 1024 + 1)
        if len(raw) > MAX_UPLOAD_MB * 1024 * 1024:
            raise HTTPException(413, f"Files up to {MAX_UPLOAD_MB} MB")
        try:
            text = await asyncio.to_thread(discovery.extract_text, file.filename, raw)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        filename = file.filename
    if not text.strip():
        raise HTTPException(422, "The document has no readable text")
    return store.add_source(project_id, user["id"], title, kind, text[:2_000_000], filename)


@router.get(_P + "/sources/{source_id}")
async def get_source(project_id: int, source_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return _need(store.get_source(project_id, source_id), "Document")


class DiscoverIn(BaseModel):
    source_ids: List[int]
    mode: str = "rules"


def _env_int(name: str, default: int) -> int:
    try:
        v = int(os.environ.get(name, "") or default)
    except ValueError:
        return default
    return v if v > 0 else default


def _ai_reason(e: Exception) -> str:
    if isinstance(e, intelligence.AIUnavailable):
        return str(e)
    return intelligence.ai_status()["reason"] or f"The AI provider did not answer ({type(e).__name__})."


def _process_fp(p: dict) -> str:
    return intelligence._sha("process", intelligence._norm(p.get("name", "")),
                             [intelligence._norm(s.get("name", "")) for s in p.get("steps") or []])


@router.post(_P + "/discovery/run", dependencies=[_REQUIRE_CREATE_JOB])
async def run_discovery(project_id: int, body: DiscoverIn, user: dict = Depends(get_current_user)):
    """Processes (existing rules/AI paths) plus the Phase 3 analysis: modules,
    requirements and business rules, roles, integrations, reports, extensions,
    dependencies and unclear information, all citing source lines. Nothing is
    approved here; everything starts as NEEDS_REVIEW."""
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    if body.mode not in ("rules", "ai"):
        raise HTTPException(422, "mode must be rules or ai")
    # VAPT-020: bound what one request can send to the model.
    max_sources = _env_int("STUDIO_DISCOVERY_MAX_SOURCES", 10)
    if len(body.source_ids) > max_sources:
        raise HTTPException(422, f"Too many documents selected for one discovery run (the limit is {max_sources})")
    body.source_ids = list(dict.fromkeys(body.source_ids))
    sources = [store.get_source(project_id, i) for i in body.source_ids]
    if not sources or not all(sources):
        raise HTTPException(404, "Document not found")
    if body.mode == "ai":
        max_chars = _env_int("STUDIO_DISCOVERY_MAX_CHARS", 120000)
        # each source contributes at most its first 60,000 characters to the prompt
        if sum(min(len(s.get("text") or ""), 60000) for s in sources) > max_chars:
            raise HTTPException(422, "The selected documents are too large for one AI discovery run. "
                                     "Select fewer or shorter documents, or use rule-based discovery.")
    stats: Dict[str, Any] = {"mode": body.mode}
    ai_reqs: List[dict] = []
    ai_unclear: List[dict] = []
    if body.mode == "ai":
        try:
            procs, st = await asyncio.to_thread(discovery.extract_processes_ai, sources, intelligence.get_llm())
            stats.update(st)
            stats["ai_status"] = "used"
        except Exception as e:
            logger.warning("AI discovery unavailable: %s", type(e).__name__)
            procs = discovery.extract_processes_rules(sources)
            stats.update(mode="rules", ai_status="unavailable", ai_reason=_ai_reason(e),
                         note="AI discovery was not available, so rule-based extraction was used instead.")
        if stats.get("ai_status") == "used":
            try:
                ai_reqs, ai_unclear, st2 = await asyncio.to_thread(intelligence.extract_requirements_ai, sources,
                                                                   intelligence.get_llm())
                stats["requirements_ai"] = st2
            except Exception as e:
                stats["requirements_ai"] = {"status": "unavailable", "reason": _ai_reason(e)}
    else:
        procs = discovery.extract_processes_rules(sources)
    intelligence.enrich_processes(procs)
    analysis = intelligence.analyse_documents(sources, procs)
    if ai_reqs or ai_unclear:
        stats["ai_added_requirements"] = intelligence.merge_ai_requirements(analysis, ai_reqs, ai_unclear, procs)
    disc = store.add_discovery(project_id, user["id"], body.source_ids, stats["mode"], analysis["summary"], stats)
    existing = {_process_fp(p): p for p in store.list_processes(project_id)}
    saved, reused = [], 0
    for p in procs:
        hit = existing.get(_process_fp(p))
        if hit:          # same process found again: keep the reviewed record
            saved.append(hit)
            reused += 1
            continue
        p["discovery_id"] = disc["id"]
        saved.append(store.save_process(project_id, user["id"], p))
    new_reqs = old_reqs = 0
    for r in analysis["requirements"]:
        idx = r.pop("process_index", None)
        r["process_id"] = saved[idx]["id"] if idx is not None else None
        r["discovery_id"] = disc["id"]
        row = store.upsert_requirement(project_id, user["id"], r)
        old_reqs += 1 if row.get("existing") else 0
        new_reqs += 0 if row.get("existing") else 1
    stats.update(processes_reused=reused, requirements_new=new_reqs, requirements_existing=old_reqs)
    _audit(AuditEvent.STUDIO_DISCOVERY_RUN, user, project_id, disc["id"],
           {"mode": stats["mode"], "sources": body.source_ids, "processes": len(saved), "requirements": new_reqs})
    return {"processes": saved, "stats": stats, "discovery": disc}


@router.get(_P + "/discoveries")
async def list_discoveries(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return {"discoveries": store.list_discoveries(project_id)}


@router.get(_P + "/discoveries/{discovery_id}")
async def get_discovery(project_id: int, discovery_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return _need(store.get_discovery(project_id, discovery_id), "Discovery")


@router.get(_P + "/ai/status")
async def ai_status(project_id: int, user: dict = Depends(get_current_user)):
    """Whether an AI provider is configured (names only, never keys)."""
    await _project(project_id, user)
    return intelligence.ai_status()


# ── requirements and traceability ────────────────────────────────────────────

def _req_out(project_id: int, r: dict, links: Optional[List[dict]] = None) -> dict:
    links = links if links is not None else store.list_links(project_id, requirement_id=r["id"])
    tests = []
    for l in links:
        t = store.get_test(project_id, l["test_id"])
        if t:
            tests.append({"test_id": t["id"], "test_key": t["test_key"], "name": t["name"], "state": t["state"],
                          "approved": bool(t.get("approved_version")), "origin": l["origin"],
                          "linked_at_version": l.get("test_version"), "current_version": t.get("latest_version")})
    r["tests"] = tests
    return r


@router.get(_P + "/requirements")
async def list_requirements(project_id: int, kind: str = "", process_id: Optional[int] = None, status: str = "",
                            user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    links: Dict[int, List[dict]] = {}
    for l in store.list_links(project_id):
        links.setdefault(l["requirement_id"], []).append(l)
    reqs = [_req_out(project_id, r, links.get(r["id"], []))
            for r in store.list_requirements(project_id, kind, process_id, status)]
    return {"requirements": reqs, "kinds": list(intelligence.REQ_KINDS)}


@router.get(_P + "/requirements/{requirement_id}")
async def get_requirement(project_id: int, requirement_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    r = _req_out(project_id, _need(store.get_requirement(project_id, requirement_id), "Requirement"))
    r["test_cases"] = [{"id": d["id"], "design_key": d["design_key"], "name": d["name"], "status": d["status"],
                        "test_type": d["test_type"]} for d in store.list_designs(project_id)
                       if requirement_id in (d.get("requirement_ids") or [])]
    r["removed_links"] = [l for l in store.list_links(project_id, requirement_id=requirement_id, include_removed=True)
                          if l.get("removed_at")]
    return r


class RequirementIn(BaseModel):
    text: Optional[str] = Field(None, min_length=3, max_length=2000)
    kind: Optional[str] = None
    module: Optional[str] = Field(None, max_length=80)
    process_id: Optional[int] = None


@router.put(_P + "/requirements/{requirement_id}")
async def update_requirement(project_id: int, requirement_id: int, body: RequirementIn,
                             user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    _need(store.get_requirement(project_id, requirement_id), "Requirement")
    if body.kind is not None and body.kind not in intelligence.REQ_KINDS:
        raise HTTPException(422, "Unknown requirement type")
    vals = body.model_dump(exclude_unset=True)
    if vals.get("process_id"):
        _need(store.get_process(project_id, vals["process_id"]), "Process")
    return _req_out(project_id, store.update_requirement(project_id, requirement_id, vals, user["id"]))


class ReviewIn(BaseModel):
    status: str


@router.post(_P + "/requirements/{requirement_id}/review")
async def review_requirement(project_id: int, requirement_id: int, body: ReviewIn,
                             user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    r = _need(store.get_requirement(project_id, requirement_id), "Requirement")
    if body.status not in ("APPROVED", "REJECTED", "NEEDS_REVIEW"):
        raise HTTPException(422, "status must be APPROVED, REJECTED or NEEDS_REVIEW")
    if body.status == "APPROVED":
        _need_second_person(r, user, "requirement")
    store.set_requirement_review(project_id, requirement_id, body.status, user["id"])
    _audit(AuditEvent.STUDIO_REQUIREMENT_REVIEWED, user, project_id, requirement_id, {"status": body.status})
    return _req_out(project_id, store.get_requirement(project_id, requirement_id))


class LinkIn(BaseModel):
    test_id: int


@router.post(_P + "/requirements/{requirement_id}/links", status_code=201)
async def link_requirement(project_id: int, requirement_id: int, body: LinkIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    _need(store.get_requirement(project_id, requirement_id), "Requirement")
    t = _need(store.get_test(project_id, body.test_id), "Test")
    if t["kind"] != "test":
        raise HTTPException(422, "Only tests can be linked to a requirement")
    link = store.link_requirement(project_id, requirement_id, t["id"], user["id"], "manual", t.get("latest_version"))
    if not link.get("existing"):
        _audit(AuditEvent.STUDIO_TRACE_LINKED, user, project_id, requirement_id, {"test_id": t["id"]})
    return _req_out(project_id, store.get_requirement(project_id, requirement_id))


@router.delete(_P + "/requirements/{requirement_id}/links/{test_id}")
async def unlink_requirement(project_id: int, requirement_id: int, test_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    _need(store.get_requirement(project_id, requirement_id), "Requirement")
    _need(store.unlink_requirement(project_id, requirement_id, test_id, user["id"]), "Link")
    _audit(AuditEvent.STUDIO_TRACE_UNLINKED, user, project_id, requirement_id, {"test_id": test_id})
    return _req_out(project_id, store.get_requirement(project_id, requirement_id))


@router.get(_P + "/coverage")
async def coverage(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return intelligence.coverage(project_id)


# ── business process flows ───────────────────────────────────────────────────

_FLOW_NODE_KEYS = {"id", "type", "label", "actor", "inputs", "outputs", "validations", "conditions", "requirements",
                   "source_ref", "step_id", "kind", "path", "depends_on", "exception_note", "added_by_user"}


def _clean_flow(flow: dict, old: dict, user_id: int) -> dict:
    nodes = []
    for n in flow.get("nodes") or []:
        c = {k: v for k, v in n.items() if k in _FLOW_NODE_KEYS}
        c["label"] = str(c.get("label") or "")[:300]
        c["validations"] = [{"text": str((v or {}).get("text") if isinstance(v, dict) else v)[:300],
                             "source_ref": (v or {}).get("source_ref") if isinstance(v, dict) else None,
                             "requirements": (v or {}).get("requirements") or [] if isinstance(v, dict) else []}
                            for v in (c.get("validations") or [])][:20]
        if not c.get("source_ref") and c.get("type") not in ("start", "end"):
            c["added_by_user"] = True
        nodes.append(c)
    edges = [{"id": str(e.get("id") or f"e{i + 1}")[:40], "from": e["from"], "to": e["to"],
              "label": str(e.get("label") or "")[:120], "path": e.get("path") or "main"}
             for i, e in enumerate(flow.get("edges") or [])]
    return {"version": int((old or {}).get("version") or 1) + 1, "process_id": (old or {}).get("process_id"),
            "nodes": nodes, "edges": edges, "edited": True, "edited_by": user_id, "edited_at": time.time(),
            "generated_at": (old or {}).get("generated_at"), "generated_by": (old or {}).get("generated_by", "rules"),
            "note": (old or {}).get("note", "")}


@router.get(_P + "/processes/{process_id}/process-flow")
async def get_process_flow(project_id: int, process_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    p = _need(store.get_process(project_id, process_id), "Process")
    return {"process": {"id": p["id"], "name": p["name"], "review_status": p["review_status"],
                        "module": p.get("module"), "functional_area": p.get("functional_area")},
            "flow": p.get("flow") or {}, "exists": bool((p.get("flow") or {}).get("nodes"))}


class FlowGenIn(BaseModel):
    force: bool = False


@router.post(_P + "/processes/{process_id}/process-flow", status_code=201)
async def generate_process_flow(project_id: int, process_id: int, body: FlowGenIn,
                                user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    p = _need(store.get_process(project_id, process_id), "Process")
    if (p.get("flow") or {}).get("edited") and not body.force:
        raise HTTPException(409, "This process flow has been edited. Regenerating replaces your edits; confirm to continue.")
    flow = intelligence.build_process_flow(p, store.list_requirements(project_id, process_id=process_id))
    p = store.set_process_flow(project_id, process_id, flow)
    _audit(AuditEvent.STUDIO_PROCESS_FLOW_SAVED, user, project_id, process_id, {"action": "generate"})
    return {"flow": p["flow"], "exists": True}


class FlowIn(BaseModel):
    flow: Dict[str, Any]


@router.put(_P + "/processes/{process_id}/process-flow")
async def save_process_flow(project_id: int, process_id: int, body: FlowIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    p = _need(store.get_process(project_id, process_id), "Process")
    problems = intelligence.validate_process_flow(body.flow)
    if problems:
        raise HTTPException(422, "; ".join(problems[:6]))
    flow = _clean_flow(body.flow, p.get("flow") or {"process_id": process_id}, user["id"])
    p = store.set_process_flow(project_id, process_id, flow)
    _audit(AuditEvent.STUDIO_PROCESS_FLOW_SAVED, user, project_id, process_id, {"action": "edit", "version": flow["version"]})
    return {"flow": p["flow"], "exists": True}


# ── generated test cases ─────────────────────────────────────────────────────

class GenCasesIn(BaseModel):
    process_id: Optional[int] = None
    mode: str = "rules"


@router.post(_P + "/test-cases/generate", status_code=201, dependencies=[_REQUIRE_CREATE_JOB])
async def generate_test_cases(project_id: int, body: GenCasesIn, user: dict = Depends(get_current_user)):
    """Generated test cases are PROPOSED: a person reviews, edits and approves
    them before they can be saved to the repository (as drafts)."""
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    if body.mode not in ("rules", "ai"):
        raise HTTPException(422, "mode must be rules or ai")
    if body.process_id:
        p = _need(store.get_process(project_id, body.process_id), "Process")
        if p["review_status"] != "APPROVED":
            raise HTTPException(409, "Approve the discovered process before generating test cases from it")
        reqs = store.list_requirements(project_id, process_id=p["id"])
    else:
        reqs = [r for r in store.list_requirements(project_id, status="APPROVED") if not r.get("process_id")]
        if not reqs:
            raise HTTPException(422, "Choose a process, or approve requirements that are not part of a process")
        p = {"id": None, "name": "Requirements without a process", "steps": [], "module": ""}
    stats: Dict[str, Any] = {"mode": body.mode}
    if body.mode == "ai":
        if not p.get("id"):
            raise HTTPException(422, "AI generation works on one process at a time")
        srcs = [s for s in (store.get_source(project_id, i) for i in p.get("source_ids") or []) if s]
        try:
            designs, st = await asyncio.to_thread(intelligence.generate_test_designs_ai, p, reqs, srcs,
                                                  intelligence.get_llm())
        except intelligence.AIUnavailable as e:
            raise HTTPException(503, f"AI test case generation is not available: {e} Use rule-based generation instead.") from e
        stats.update(st)
    else:
        designs = intelligence.generate_test_designs(p, reqs)
    existing = store.list_designs(project_id)
    tests, ttext = await asyncio.to_thread(intelligence.test_text_index, project_id)
    intelligence.annotate_overlaps(designs, existing, tests, ttext)
    saved = [store.add_design(project_id, user["id"], d) for d in designs]
    stats.update(generated=len(saved), new=sum(1 for d in saved if not d.get("existing")),
                 already_generated=sum(1 for d in saved if d.get("existing")),
                 duplicates=sum(1 for d in saved if d.get("duplicate_of")))
    _audit(AuditEvent.STUDIO_TEST_CASES_GENERATED, user, project_id, p.get("id") or "",
           {"mode": body.mode, "new": stats["new"]})
    return {"test_cases": saved, "stats": stats}


@router.get(_P + "/test-cases")
async def list_test_cases(project_id: int, process_id: Optional[int] = None, status: str = "",
                          user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    reqs = {r["id"]: r["req_key"] for r in store.list_requirements(project_id)}
    out = store.list_designs(project_id, process_id, status)
    keys = {d["id"]: d["design_key"] for d in store.list_designs(project_id)}
    for d in out:
        d["requirement_keys"] = [reqs[i] for i in d.get("requirement_ids") or [] if i in reqs]
        d["duplicate_of_key"] = keys.get(d.get("duplicate_of"))
        if d.get("test_id"):
            t = store.get_test(project_id, d["test_id"])
            d["test"] = {"id": t["id"], "test_key": t["test_key"], "state": t["state"]} if t else None
    return {"test_cases": out, "types": list(intelligence.TEST_TYPES), "priorities": list(intelligence.PRIORITIES)}


@router.get(_P + "/test-cases/{design_id}")
async def get_test_case(project_id: int, design_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return _need(store.get_design(project_id, design_id), "Test case")


class CaseStepIn(BaseModel):
    action: str = Field(min_length=1, max_length=500)
    expected: str = Field("", max_length=600)
    source_ref: Optional[Dict[str, Any]] = None
    expected_refs: List[Dict[str, Any]] = Field(default_factory=list, max_length=10)
    actor: str = Field("", max_length=80)


class CaseIn(BaseModel):
    name: Optional[str] = Field(None, min_length=3, max_length=200)
    test_type: Optional[str] = None
    priority: Optional[str] = None
    module: Optional[str] = Field(None, max_length=80)
    preconditions: Optional[List[str]] = Field(None, max_length=20)
    test_data: Optional[List[Dict[str, Any]]] = Field(None, max_length=40)
    steps: Optional[List[CaseStepIn]] = Field(None, min_length=1, max_length=60)
    requirement_ids: Optional[List[int]] = Field(None, max_length=60)
    assumptions: Optional[List[str]] = Field(None, max_length=20)
    missing_info: Optional[List[str]] = Field(None, max_length=20)


@router.put(_P + "/test-cases/{design_id}")
async def update_test_case(project_id: int, design_id: int, body: CaseIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    d = _need(store.get_design(project_id, design_id), "Test case")
    if d["status"] == "SAVED":
        raise HTTPException(409, "This test case is already in the Test Repository; edit the test there")
    if body.test_type is not None and body.test_type not in intelligence.TEST_TYPES:
        raise HTTPException(422, "Unknown test type")
    if body.priority is not None and body.priority not in intelligence.PRIORITIES:
        raise HTTPException(422, "Priority must be HIGH, MEDIUM or LOW")
    vals = body.model_dump(exclude_unset=True)
    for rid in vals.get("requirement_ids") or []:
        _need(store.get_requirement(project_id, rid), "Requirement")
    if "steps" in vals:
        vals["steps"] = [dict(s, n=i + 1, step_ids=[]) for i, s in enumerate(vals["steps"])]
    if "preconditions" in vals:
        vals["preconditions"] = [str(x)[:300] for x in vals["preconditions"]]
    return store.update_design(project_id, design_id, vals)


@router.post(_P + "/test-cases/{design_id}/review")
async def review_test_case(project_id: int, design_id: int, body: ReviewIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    d = _need(store.get_design(project_id, design_id), "Test case")
    if d["status"] == "SAVED":
        raise HTTPException(409, "This test case is already in the Test Repository")
    if body.status not in ("APPROVED", "REJECTED", "PROPOSED"):
        raise HTTPException(422, "status must be APPROVED, REJECTED or PROPOSED")
    store.set_design_status(project_id, design_id, body.status, user["id"])
    _audit(AuditEvent.STUDIO_TEST_CASE_REVIEWED, user, project_id, design_id, {"status": body.status})
    return store.get_design(project_id, design_id)


class SaveCasesIn(BaseModel):
    ids: List[int] = Field(min_length=1, max_length=100)
    application: str = "oracle_fusion"


@router.post(_P + "/test-cases/save", status_code=201)
async def save_test_cases(project_id: int, body: SaveCasesIn, user: dict = Depends(get_current_user)):
    """Approved test cases become DRAFT tests (review status NEEDS_REVIEW) with a
    placeholder per step. They cannot be approved or pass until each step is
    recorded and each expected result is a real check."""
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    if body.application not in adapters.ADAPTERS:
        raise HTTPException(422, "Unknown application type")
    designs = [_need(store.get_design(project_id, i), "Test case") for i in body.ids]
    not_ready = [d["design_key"] for d in designs if d["status"] != "APPROVED"]
    if not_ready:
        raise HTTPException(409, f"Only approved test cases can be saved: {', '.join(not_ready[:10])} "
                                 "are not approved (or already saved)")
    out = []
    for d in designs:
        defn = intelligence.design_to_definition(d, body.application)
        desc = f"Generated test case {d['design_key']} ({d['test_type'].replace('_', ' ')})."
        if d.get("missing_info"):
            desc += " Missing information: " + " ".join(d["missing_info"][:3])
        t = store.create_test(project_id, user["id"], d["name"], defn, description=desc[:1900],
                              folder=d.get("module") or "Generated",
                              tags=["generated", d.get("generated_by", "rules"), "type:" + d["test_type"]]
                              + [x for x in d.get("tags") or [] if x != "generated"],
                              priority=d.get("priority") or "MEDIUM", origin="generated", review_status="NEEDS_REVIEW",
                              source_refs=d.get("source_refs") or [], process_id=d.get("process_id"),
                              change_note=f"Created from generated test case {d['design_key']}")
        for rid in d.get("requirement_ids") or []:
            if store.get_requirement(project_id, rid):
                store.link_requirement(project_id, rid, t["id"], user["id"], "generated", t.get("latest_version"))
        store.set_design_status(project_id, d["id"], "SAVED", user["id"], test_id=t["id"])
        out.append({"design_id": d["id"], "design_key": d["design_key"], "test_id": t["id"], "test_key": t["test_key"],
                    "state": t["state"], "review_status": t["review_status"]})
    _audit(AuditEvent.STUDIO_TEST_CASES_SAVED, user, project_id, "", {"tests": [o["test_id"] for o in out]})
    return {"saved": out}


@router.get(_P + "/processes")
async def list_processes(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    tests = store.list_tests(project_id, "test")
    out = []
    for p in store.list_processes(project_id):
        p["coverage"] = discovery.coverage_for_process(p, tests)
        out.append(p)
    return {"processes": out}


@router.put(_P + "/processes/{process_id}")
async def update_process(project_id: int, process_id: int, body: Dict[str, Any], user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    p = _need(store.get_process(project_id, process_id), "Process")
    p.update({k: v for k, v in body.items() if k in ("name", "domain", "description", "steps", "scenarios")})
    p["review_status"] = "NEEDS_REVIEW"
    return store.save_process(project_id, user["id"], p, process_id)


@router.post(_P + "/processes/{process_id}/review")
async def review_process(project_id: int, process_id: int, body: Dict[str, Any], user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    p = _need(store.get_process(project_id, process_id), "Process")
    status = body.get("status")
    if status not in ("APPROVED", "REJECTED", "NEEDS_REVIEW"):
        raise HTTPException(422, "status must be APPROVED, REJECTED or NEEDS_REVIEW")
    if status == "APPROVED":
        _need_second_person(p, user, "process")
    store.set_process_review(project_id, process_id, status, user["id"])
    _audit(AuditEvent.STUDIO_PROCESS_REVIEWED, user, project_id, process_id, {"status": status})
    return store.get_process(project_id, process_id)


@router.delete(_P + "/processes/{process_id}")
async def delete_process(project_id: int, process_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    _need(store.delete_process(project_id, process_id), "Process")
    return {"deleted": True}


class GenFlowIn(BaseModel):
    application: str = "generic_web"
    include_sign_in: bool = True
    name: str = ""


@router.post(_P + "/processes/{process_id}/generate-flow", status_code=201)
async def generate_flow(project_id: int, process_id: int, body: GenFlowIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    p = _need(store.get_process(project_id, process_id), "Process")
    if p["review_status"] != "APPROVED":
        raise HTTPException(409, "Approve the discovered process before generating a flow from it")
    if body.application not in adapters.ADAPTERS:
        raise HTTPException(422, "Unknown application type")
    sign_in = service.ensure_system_components(project_id, user["id"]) if body.include_sign_in else None
    comps = store.list_tests(project_id, kind="component")
    flow = p.get("flow") or {}
    if flow.get("nodes"):
        # the reviewed (possibly edited) business process flow drives the stages
        defn = intelligence.flow_to_definition(flow, p, comps, body.application, sign_in["id"] if sign_in else None)
    else:
        defn = discovery.process_to_flow(p, comps, body.application, sign_in["id"] if sign_in else None)
    refs = [s.get("source_ref") for s in p["steps"] if s.get("source_ref")]
    t = store.create_test(project_id, user["id"], body.name or f"{p['name']} (end to end)", defn,
                          description=p.get("description", ""), folder=p.get("domain") or "Discovered",
                          tags=["discovered", p.get("generated_by", "rules"), "type:end_to_end"], origin="discovery",
                          review_status="NEEDS_REVIEW", source_refs=refs, process_id=process_id,
                          change_note=f"Generated from discovered process '{p['name']}'"
                                      + (" (business flow v%s)" % flow.get("version", 1) if flow.get("nodes") else ""))
    step_lines = {(r.get("source_id"), r.get("line")) for r in refs}
    for r in store.list_requirements(project_id, process_id=process_id):
        ref = r.get("source_ref") or {}
        if r["review_status"] != "REJECTED" and (ref.get("source_id"), ref.get("line")) in step_lines:
            store.link_requirement(project_id, r["id"], t["id"], user["id"], "process_flow", t.get("latest_version"))
    return _test_out(project_id, t)


# ── AI agents ────────────────────────────────────────────────────────────────

@router.get(_P + "/advisor")
async def advisor(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return agents.coverage_advisor(project_id)


class ImpactIn(BaseModel):
    object_ids: List[int] = Field(default_factory=list)
    component_ids: List[int] = Field(default_factory=list)
    pages: List[str] = Field(default_factory=list)
    change_text: str = Field("", max_length=200_000)
    source_id: Optional[int] = None          # a release / change document already added in Test Discovery
    create_suite: bool = False
    suite_name: str = ""
    test_ids: List[int] = Field(default_factory=list, max_length=500)   # the reviewer's selection


@router.post(_P + "/impact")
async def impact(project_id: int, body: ImpactIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    for oid in body.object_ids:
        _need(store.get_object(project_id, oid), "Object")
    return agents.impact_analysis(project_id, body.object_ids, body.component_ids, body.pages)


@router.post(_P + "/regression-selection")
async def regression(project_id: int, body: ImpactIn, user: dict = Depends(get_current_user)):
    """Recommends tests for a change; never runs them and never edits a test.
    With create_suite, the reviewer's selection (test_ids, or every recommended
    test) becomes a suite they can run when they choose."""
    project = await _project(project_id, user)
    # object/component ids are only ever resolved inside this project (another
    # project's ids simply match nothing), as before Phase 3
    source = _need(store.get_source(project_id, body.source_id), "Document") if body.source_id else None
    res = await asyncio.to_thread(intelligence.regression_from_change, project_id, body.change_text, source,
                                  body.object_ids, body.component_ids)
    if body.create_suite:
        if not has_project_permission(user, project, Permission.AUTHOR_AUTOMATION):
            raise HTTPException(403, "'author_automation' is required to create a suite")
        if body.test_ids:
            chosen = []
            for tid in dict.fromkeys(body.test_ids):
                t = _need(store.get_test(project_id, tid), "Test")
                if t["kind"] != "test":
                    raise HTTPException(422, f"{t['test_key']} is not a test")
                chosen.append(tid)
        else:
            chosen = [r["test_id"] for r in res["recommended"]]
        if not chosen:
            raise HTTPException(422, "No tests were recommended for this change")
        what = body.change_text[:160] or (source or {}).get("title") or "changed objects"
        s = store.save_suite(project_id, user["id"], {
            "name": body.suite_name or f"Regression {time.strftime('%Y-%m-%d %H:%M')}",
            "description": "Reviewed regression selection for: " + what,
            "members": [{"test_id": tid, "order": i + 1} for i, tid in enumerate(chosen)],
            "tags": ["regression", "ai-selected"]})
        res["suite"] = s
    return res


@router.get(_P + "/healing")
async def list_healing(project_id: int, status: str = "", user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    out = store.list_healing(project_id, status)
    objs = {o["id"]: o["name"] for o in store.list_objects(project_id)}
    tests = {t["id"]: t["test_key"] for t in store.list_tests(project_id)}
    for h in out[:100]:
        h["object_name"] = objs.get(h.get("object_id"))
        h["test_key"] = tests.get(h.get("test_id"))
        h["review"] = intelligence.explain_healing(project_id, h)
    return {"proposals": out}


class HealDecisionIn(BaseModel):
    confirm_approved_tests: bool = False
    confirm_data_changing: bool = False
    option: Optional[int] = None     # pick_element: index of the offered element the person chose


@router.post(_P + "/healing/{healing_id}/{decision}")
async def decide_healing(project_id: int, healing_id: int, decision: str, body: Optional[HealDecisionIn] = None,
                         user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    h = _need(store.get_healing(project_id, healing_id), "Suggestion")
    if decision == "accept":
        if not h.get("proposed"):
            raise HTTPException(409, "This suggestion has no alternative locator to accept")
        rev = intelligence.explain_healing(project_id, h)
        if h.get("object_id") and rev["approved_tests_affected"] and not (body and body.confirm_approved_tests):
            # an object version reaches approved tests directly: never without an explicit yes
            raise HTTPException(409, f"This object is used by {rev['approved_tests_affected']} approved test(s) "
                                     f"({', '.join(a['test_key'] for a in rev['affected_tests'] if a['approved'])}). "
                                     "Confirm to create the new object version.")
        if rev.get("data_changing") and not (body and body.confirm_data_changing):
            # a locator that points a submit / approve / delete at the wrong element is the costly kind of repair
            raise HTTPException(409, "This repair changes a step that changes business data (a submit, approval or "
                                     "delete). Check the element carefully, then confirm to create the new version.")
        try:
            res = agents.apply_healing(project_id, healing_id, user["id"], option=body.option if body else None)
        except ValueError as e:
            raise HTTPException(409, str(e)) from e
        res["verification"] = {"status": "NOT_YET_VERIFIED",
                               "note": "Accepted, not yet verified. Run a test that uses this element to confirm the repair."}
    elif decision == "reject":
        store.decide_healing(project_id, healing_id, "REJECTED", user["id"])
        res = {"healing_id": healing_id}
    else:
        raise HTTPException(404, "Not found")
    _audit(AuditEvent.STUDIO_HEALING_DECIDED, user, project_id, healing_id, {"decision": decision})
    return res


# ── live pick: point at the right element on the page a failed run left open ──────────────

class LivePickIn(BaseModel):
    kind: str                       # snapshot | click | close
    x: Optional[float] = None       # click: viewport coordinates of the snapshot, in CSS pixels
    y: Optional[float] = None


@router.get(_P + "/runs/{run_id}/live")
async def live_pick_state(project_id: int, run_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    _need(store.get_run(project_id, run_id), "Run")
    s = store.live_session(run_id)
    return {"open": bool(s), "expires_at": s["expires_at"] if s else None}


@router.post(_P + "/runs/{run_id}/live-picks")
async def live_pick_request(project_id: int, run_id: int, body: LivePickIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    _need(store.get_run(project_id, run_id), "Run")
    if body.kind not in ("snapshot", "click", "close"):
        raise HTTPException(422, "kind must be snapshot, click or close")
    if not store.live_session(run_id):
        if body.kind == "close":
            return {"id": None}
        raise HTTPException(409, "The live page is no longer open. Run the test again to pick on the live page.")
    if body.kind == "click" and not (body.x is not None and body.y is not None and 0 <= body.x <= 10000
                                     and 0 <= body.y <= 10000):
        raise HTTPException(422, "A click needs x and y inside the page")
    if store.pending_live_requests(run_id):
        raise HTTPException(409, "The previous request is still being answered. Try again in a moment.")
    rid = store.add_live_request(run_id, project_id, body.kind, user["id"], body.x, body.y)
    _audit(AuditEvent.STUDIO_LIVE_PICK, user, project_id, run_id, {"kind": body.kind})
    return {"id": rid}


@router.get(_P + "/runs/{run_id}/live-picks/{pick_id}")
async def live_pick_result(project_id: int, run_id: int, pick_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    r = _need(store.get_live_request(project_id, run_id, pick_id), "Request")
    return {"id": r["id"], "status": r["status"], "result": r.get("result") or {}}


# ── runners / agents ─────────────────────────────────────────────────────────

class WorkerIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: str = "agent"
    # environments this agent may run; empty = every environment of the project
    # that uses the customer-agent runner
    environment_ids: List[int] = Field(default_factory=list, max_length=100)


class WorkerEnvIn(BaseModel):
    environment_ids: List[int] = Field(default_factory=list, max_length=100)


def _check_env_ids(project_id: int, ids: List[int]) -> List[int]:
    for eid in ids:
        if not store.get_environment(project_id, eid):
            raise HTTPException(422, f"Environment {eid} is not in this project")
    return list(dict.fromkeys(int(x) for x in ids))


@router.get(_P + "/workers")
async def list_workers(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    return {"workers": _runners(project_id)}


@router.post(_P + "/workers/{worker_id}/health-check")
async def runner_health_check(project_id: int, worker_id: int, user: dict = Depends(get_current_user)):
    """Ask the runner to launch and close a real browser now. The runner does it
    on its next poll (a few seconds) and reports the result itself."""
    await _project(project_id, user, Permission.RUN_AUTOMATION)
    w = next((x for x in _runners(project_id) if x["id"] == worker_id), None)
    _need(w, "Runner")
    if w["state"] == "OFFLINE":
        raise HTTPException(409, f"{w['name']} is offline: it cannot check a browser until it reconnects")
    _need(store.request_worker_health_check(project_id, worker_id), "Runner")
    return {"requested": True, "worker_id": worker_id,
            "note": "The runner launches a browser on its next poll and reports the result here."}


@router.post(_P + "/workers", status_code=201)
async def register_worker(project_id: int, body: WorkerIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    if body.kind not in ("agent", "cloud"):
        raise HTTPException(422, "kind must be agent or cloud")
    caps = {"environment_ids": _check_env_ids(project_id, body.environment_ids)} if body.environment_ids else {}
    w, token = store.register_worker(body.name, body.kind, project_id, user["id"], caps)
    _audit(AuditEvent.STUDIO_WORKER_REGISTERED, user, project_id, w["id"], {"name": body.name, "kind": body.kind,
                                                                            "environment_ids": body.environment_ids})
    return {"worker": w, "token": token, "token_expires_at": w.get("token_expires_at"),
            "note": "Copy this token now; QAVA stores only its hash. Start the agent with QAVA_AGENT_TOKEN set to it. "
                    "The token expires; rotate it from Runners before then."}


@router.post(_P + "/workers/{worker_id}/rotate-token")
async def rotate_worker_token(project_id: int, worker_id: int, user: dict = Depends(get_current_user)):
    """VAPT-032: issue a new token for a runner. The old token stops working
    immediately and the new one gets a full lifetime (STUDIO_RUNNER_TOKEN_TTL_DAYS).
    The person rotating becomes the runner's accountable registrant."""
    await _project(project_id, user, Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    got = _need(store.rotate_worker_token(project_id, worker_id, user["id"]), "Runner")
    w, token = got
    _audit(AuditEvent.STUDIO_WORKER_REGISTERED, user, project_id, worker_id, {"change": "token_rotated"})
    return {"worker": w, "token": token, "token_expires_at": w.get("token_expires_at"),
            "note": "Copy this token now; QAVA stores only its hash. Restart the agent with QAVA_AGENT_TOKEN set to it."}


@router.put(_P + "/workers/{worker_id}/environments")
async def worker_environments(project_id: int, worker_id: int, body: WorkerEnvIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    ids = _check_env_ids(project_id, body.environment_ids)
    _need(store.set_worker_environments(project_id, worker_id, ids), "Runner")
    _audit(AuditEvent.STUDIO_WORKER_REGISTERED, user, project_id, worker_id, {"environment_ids": ids, "change": "environments"})
    return {"environment_ids": ids}


@router.delete(_P + "/workers/{worker_id}")
async def revoke_worker(project_id: int, worker_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    _need(store.revoke_worker(project_id, worker_id), "Runner")
    _audit(AuditEvent.STUDIO_WORKER_REVOKED, user, project_id, worker_id)
    return {"revoked": True}


# ── customer-hosted agent API (agent token auth) ─────────────────────────────

AGENT_LEASE_SECONDS = 90


async def _agent(authorization: Optional[str]) -> dict:
    """The runner a token belongs to. VAPT-032: the token must not be expired,
    and the person who registered (or last rotated) it must still see the
    project and still hold 'manage_automation_environments' with their effective
    project role; otherwise the token is refused until someone who does rotates it."""
    w, status = store.worker_token_lookup(_bearer(authorization))
    if status == "expired":
        raise HTTPException(401, "This runner token has expired. Rotate the runner's token in QAVA (Runners) "
                                 "or register the runner again, then restart the agent with the new token.")
    if not w or not w.get("project_id") or w.get("kind") not in ("agent", "cloud"):
        raise HTTPException(401, "Unknown or revoked runner token")
    _, project = await _acting_user(w.get("created_by") or 0, w["project_id"], Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    if not project:
        raise HTTPException(401, "The person who registered this runner can no longer manage runners for the "
                                 "project. Ask a project admin to rotate the runner's token in QAVA (Runners).")
    return w


async def _agent_run(w: dict, run_id: int, check_scope: bool = True) -> dict:
    """The run must be this agent's and still RUNNING; with ``check_scope`` its
    requester must still have project access (G1-1 revalidation). The agent
    calls /check before every step, exactly where QAVA's own runner revalidates;
    the result of a step that began while access was valid is still recorded."""
    run = store.get_run(w["project_id"], run_id)
    if not run or run["worker_id"] != f"agent:{w['id']}":
        raise HTTPException(404, "Run not found")
    if not check_scope:
        if run["status"] != "RUNNING":
            raise HTTPException(409, "cancelled" if run["status"] == "CANCELLED" else "finished")
        return run
    _, _proj = await _acting_user(run["requested_by"], run["project_id"], Permission.RUN_AUTOMATION)
    if not _proj:
        store.finish_run(run_id, "BLOCKED", "Stopped: the user who started this run no longer has access to the project", {})
        _audit(AuditEvent.STUDIO_RUN_BLOCKED, {"id": run["requested_by"]}, run["project_id"], run_id,
               {"reason": "scope revoked during agent run"})
        raise HTTPException(409, "revoked")
    if run["status"] != "RUNNING":
        raise HTTPException(409, "cancelled" if run["status"] == "CANCELLED" else "finished")
    return run


class AgentHeartbeatIn(BaseModel):
    status: str = Field(default="IDLE", pattern="^(IDLE|BUSY|STOPPING|ERROR)$")
    current_run_id: Optional[int] = None
    capabilities: Dict[str, Any] = Field(default_factory=dict)


@router.post("/api/studio/agent/heartbeat")
async def agent_heartbeat(body: AgentHeartbeatIn, authorization: Optional[str] = Header(None)):
    """Health and status report. Tells the agent which project and environments
    it serves; the assignment itself is set by an admin, never by the agent."""
    w = await _agent(authorization)
    store.touch_worker(w["id"], body.status, body.current_run_id, reported=body.capabilities)
    h = body.capabilities.get("health")
    if isinstance(h, dict) and isinstance(h.get("ok"), bool):
        store.set_worker_health(w["id"], _clean_health(h))
    envs = store.list_environments(w["project_id"])
    allowed = (w.get("capabilities") or {}).get("environment_ids")
    envs = [e for e in envs if e.get("runner_provider") == "agent" and (allowed is None or e["id"] in allowed)]
    return {"ok": True, "worker": {"id": w["id"], "name": w["name"], "project_id": w["project_id"],
                                   "token_expires_at": w.get("token_expires_at")},
            "health_check_requested": store.worker_health_requested(w["id"]),
            "environments": [{"id": e["id"], "name": e["name"], "tier": e["tier"], "base_url": e["base_url"],
                              "credential_mode": e["credential_mode"]} for e in envs if e.get("enabled") is not False]}


@router.post("/api/studio/agent/runs/{run_id}/check")
async def agent_check(run_id: int, authorization: Optional[str] = Header(None)):
    """Called by the agent before every step: renews the lease and re-checks
    project access. 409 'revoked' means stop now; the run is already BLOCKED."""
    w = await _agent(authorization)
    run = await _agent_run(w, run_id)
    alive = store.heartbeat(run_id, f"agent:{w['id']}", AGENT_LEASE_SECONDS)
    return {"ok": True, "cancel": (not alive) or bool(store.get_run(run["project_id"], run_id)["cancel_requested"])}


@router.post("/api/studio/agent/claim")
async def agent_claim(authorization: Optional[str] = Header(None)):
    w = await _agent(authorization)
    if ((w.get("capabilities") or {}).get("health") or {}).get("ok") is False:
        # the agent's own last browser self-test failed: it gets no work until one passes
        store.touch_worker(w["id"], "ERROR")
        return {"run": None, "health_check_failed": True}
    store.touch_worker(w["id"], "IDLE")
    store.expire_stale_leases()
    run = store.claim_next_run(f"agent:{w['id']}", ("agent",), AGENT_LEASE_SECONDS, project_id=w["project_id"],
                               environment_ids=(w.get("capabilities") or {}).get("environment_ids"))
    if not run:
        return {"run": None}
    pid = run["project_id"]
    _, _proj = await _acting_user(run["requested_by"], pid, Permission.RUN_AUTOMATION)
    if not _proj:
        store.finish_run(run["id"], "BLOCKED", "The user who started this run no longer has access to the project", {})
        return {"run": None}
    ver = store.get_version(pid, run["test_id"], run["test_version"])
    env = store.get_environment(pid, run["environment_id"])
    if not ver or not env or env.get("enabled") is False:
        store.finish_run(run["id"], "BLOCKED", "The environment was deactivated or removed after this run was queued"
                         if ver else "The test version no longer exists", {})
        return {"run": None}
    defn = ver["definition"]
    from core.automation_studio.model import required_capability
    need = required_capability(defn)
    have = int((w.get("capabilities") or {}).get("engine") or 1)
    if need > have:
        store.finish_run(run["id"], "BLOCKED", "This runner needs an update before it can run API, multi-window or "
                         "'wait until' steps. Update the QAVA agent, or run on a QAVA-hosted runner.", {})
        return {"run": None}
    store.touch_worker(w["id"], "BUSY", run["id"])
    comps, objs = {}, {}
    todo = list(referenced_components(defn))
    while todo:
        cid = todo.pop()
        if cid in comps:
            continue
        t = store.get_test(pid, cid)
        # VAPT-023: a suite or scheduled run only ever receives approved components
        cv = service.component_version(t, None, service.unattended(run)) if t else None
        if cv:
            v = store.get_version(pid, cid, cv)
            comps[cid] = {"name": t["name"], "version": v["version"], "definition": v["definition"]}
            todo += referenced_components(v["definition"])
    for d in [defn] + [c["definition"] for c in comps.values()]:
        for oid in referenced_objects(d):
            o = store.get_object(pid, oid)
            if o:
                objs[oid] = {"candidates": o["candidates"], "frame_path": o["frame_path"]}
    ad = adapters.get(env["application_type"])
    login = dict(ad.login_profile)
    login.update(env.get("login_profile") or {})
    from core.automation_studio.model import referenced_connections
    all_defs = [defn] + [c["definition"] for c in comps.values()]
    conns = {}
    for d in all_defs:
        for cname in referenced_connections(d):
            c = store.connection_by_name(pid, env["id"], cname)
            if c:
                conns[cname] = {k: c.get(k) for k in ("name", "kind", "base_url", "auth_type", "username", "secret_name",
                                                       "token_url", "scopes", "api_key_header", "headers")}
    # every secret the run can need: the test's, its components', and its connections' credentials
    secrets_needed = sorted({n for d in all_defs for n in referenced_secrets(d)}
                            | {c["secret_name"] for c in conns.values() if c.get("secret_name")})
    test = store.get_test(pid, run["test_id"]) or {}
    payload = {"id": run["id"], "browser": run["browser"], "definition": defn, "components": comps, "objects": objs,
               "test": {"id": run["test_id"], "test_key": test.get("test_key"), "name": test.get("name"),
                        "version": run["test_version"]},
               "lease_seconds": AGENT_LEASE_SECONDS, "is_fixture": bool(env.get("is_fixture")),
               "dataset": store.get_dataset(pid, run["dataset_id"]) if run.get("dataset_id") else None,
               "environment": {"id": env["id"], "name": env["name"], "tier": env["tier"],
                               "base_url": env["base_url"], "allowed_hosts": env["allowed_hosts"],
                               "application_type": env["application_type"], "idle_script": ad.idle_script,
                               "login_profile": login, "username": env.get("credential_username", ""),
                               "credential_mode": env["credential_mode"]},
               "connections": conns, "secrets_needed": secrets_needed}
    if env["credential_mode"] == "stored":
        # Only when the environment owner chose to store the credential in QAVA.
        payload["environment"]["password"] = store.environment_password(pid, env["id"])
        payload["secrets"] = {n: store.resolve_secret(pid, n) for n in secrets_needed}
    return {"run": payload}


_CLOSING_STATUSES = {"NOT_RUN", "BLOCKED", "SKIPPED", "CANCELLED"}


@router.post("/api/studio/agent/runs/{run_id}/steps")
async def agent_steps(run_id: int, body: Dict[str, Any], authorization: Optional[str] = Header(None)):
    w = await _agent(authorization)
    steps = body.get("steps") or []
    if not isinstance(steps, list):
        raise HTTPException(422, "steps must be a list")
    own = store.get_run(w["project_id"], run_id)
    if own and own["worker_id"] == f"agent:{w['id']}" and own["status"] in ("BLOCKED", "CANCELLED") and steps and \
            all(isinstance(s, dict) and s.get("status") in _CLOSING_STATUSES for s in steps[:200]):
        # The run was stopped (access revoked, cancelled): the agent may still list
        # the steps that did not run, so the result shows them as Not run / Blocked.
        for rec in steps[:200]:
            store.add_run_step(run_id, w["project_id"], {k: rec.get(k) for k in (
                "seq", "node_id", "path", "iteration", "action", "description", "status", "message", "is_assertion", "mutating")})
        return {"ok": True, "cancel": True}
    run = await _agent_run(w, run_id, check_scope=False)
    alive = store.heartbeat(run_id, f"agent:{w['id']}", AGENT_LEASE_SECONDS)
    from core.automation_studio.worker import on_step_recorded
    for rec in steps[:200]:
        if not isinstance(rec, dict) or rec.get("status") not in ("PASSED", "FAILED", "NOT_RUN", "SKIPPED", "BLOCKED",
                                                                   "CANCELLED", "DONE"):
            raise HTTPException(422, "Each step needs a valid status")
        store.add_run_step(run_id, run["project_id"], rec)
        on_step_recorded(run["project_id"], run["test_id"], run_id, rec)
    for m in (body.get("logs") or [])[:200]:
        store.add_run_log(run_id, run["project_id"], str(m))
    return {"ok": True, "cancel": (not alive) or bool(store.get_run(run["project_id"], run_id)["cancel_requested"])}


@router.post("/api/studio/agent/runs/{run_id}/evidence")
async def agent_evidence(run_id: int, file: UploadFile = File(...), authorization: Optional[str] = Header(None)):
    w = await _agent(authorization)
    run = await _agent_run(w, run_id)
    name = Path(file.filename or "").name
    if not _SAFE_NAME.match(name) or not name.lower().endswith((".jpg", ".jpeg", ".png")):
        raise HTTPException(422, "Evidence must be a .jpg or .png screenshot")
    data = await file.read(5 * 1024 * 1024 + 1)
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(413, "Screenshot too large")
    d = service.evidence_dir(run["project_id"], run_id)
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(data)
    return {"stored": name}


@router.post("/api/studio/agent/runs/{run_id}/finish")
async def agent_finish(run_id: int, body: Dict[str, Any], authorization: Optional[str] = Header(None)):
    w = await _agent(authorization)
    run = await _agent_run(w, run_id)
    status = body.get("status")
    if status not in store.TERMINAL_RUN_STATES:
        raise HTTPException(422, "Invalid status")
    # The server re-derives the verdict from the recorded steps: an agent cannot report PASSED without passed checks.
    steps = store.list_run_steps(run["project_id"], run_id)
    passed_checks = sum(1 for s in steps if s["is_assertion"] and s["status"] == "PASSED")
    if any(s["status"] == "FAILED" for s in steps):
        status = "FAILED"
    elif status == "PASSED" and any(s["status"] in ("BLOCKED", "NOT_RUN") for s in steps):
        status = "BLOCKED"          # a step that did not run cannot be part of a pass
    elif status == "PASSED" and passed_checks == 0:
        status = "NOT_VERIFIED"
    store.finish_run(run_id, status, str(body.get("reason") or "")[:500], body.get("summary") or {},
                     str(service.evidence_dir(run["project_id"], run_id)))
    store.set_run_rca(run["project_id"], run_id, agents.failure_rca(store.get_run(run["project_id"], run_id), steps))
    from core.automation_studio.worker import record_integration_result
    _t = store.get_test(run["project_id"], run["test_id"]) if run.get("test_id") else None
    if _t:
        record_integration_result(run["project_id"], _t, run_id,
                                  store.get_environment(run["project_id"], run["environment_id"])
                                  if run.get("environment_id") else None)
    store.touch_worker(w["id"], "IDLE")
    return {"status": status}


# ── legacy migration (read-only copy of older formats) ───────────────────────

class MigrationIn(BaseModel):
    format: str = Field(pattern="^(flow_version|executable_test)$")
    id: int
    folder: str = Field(default="Migrated", max_length=120)


@router.get(_P + "/migration/sources")
async def migration_sources(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    from core.automation_studio import migration
    return await migration.list_sources(project_id)


@router.post(_P + "/migration/preview")
async def migration_preview(project_id: int, body: MigrationIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user)
    from core.automation_studio import migration
    try:
        return await migration.preview(project_id, body.format, body.id)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@router.post(_P + "/migration/import", status_code=201)
async def migration_import(project_id: int, body: MigrationIn, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.AUTHOR_AUTOMATION)
    from core.automation_studio import migration
    try:
        out = await migration.import_one(project_id, user["id"], body.format, body.id, body.folder or "Migrated")
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except migration.MigrationRejected as e:
        raise HTTPException(422, f"Not imported: {e}") from e
    if out.get("result") != "ALREADY_IMPORTED":
        _audit(AuditEvent.STUDIO_TEST_MIGRATED, user, project_id, out["test"]["id"],
               {"format": body.format, "legacy_id": body.id, "result": out["result"]})
    return out


# ── governance ───────────────────────────────────────────────────────────────

ROLE_MATRIX = ["viewer", "analyst", "project_admin", "org_admin", "super_admin"]


@router.get(_P + "/governance")
async def governance(project_id: int, user: dict = Depends(get_current_user)):
    scope, project = await _project_scope(project_id, user)
    perms = ["author_automation", "run_automation", "approve_automation", "manage_automation_environments"]
    matrix = {r: {p: has_permission({"role": r}, Permission(p)) for p in perms} for r in ROLE_MATRIX}
    members = await _db.list_project_members(project_id, scope=scope)
    users = {}
    for m in members:
        u = await _db.get_user_by_id(m["user_id"])
        # VAPT-014: a member's account role is not this project's business; only
        # the role they hold in the project (m["role"]) is shown.
        users[m["user_id"]] = {"email": (u or {}).get("email")}
    owner = await _db.get_user_by_id(project["user_id"])
    from core.audit import get_audit_log
    log = await get_audit_log(project_id=str(project_id), limit=300)
    studio_log = [e for e in (log or []) if str(e.get("event", "")).startswith("studio_") or
                  str(e.get("event", "")).startswith("project_member")][:100]
    return {"owner": {"id": project["user_id"], "email": (owner or {}).get("email")},
            "members": [dict(m, **users.get(m["user_id"], {})) for m in members],
            "permission_matrix": matrix, "your_role": project.get("_effective_role") or user.get("role"),
            "your_permissions": _project_permissions(user, project),
            "self_approval_allowed": _self_approval_ok(),
            "runner_token_ttl_days": round(store.runner_token_ttl_seconds() / 86400, 2),
            "can_manage_members": project["user_id"] == user["id"] or user.get("role") == "super_admin",
            "retention_days": int(os.environ.get("STUDIO_EVIDENCE_RETENTION_DAYS", "90")),
            "audit": studio_log,
            "policies": ["Runs against PROD environments are refused.",
                         "A test is approved from In review, by someone other than the person who last edited "
                         "or submitted it.",
                         "Suites and schedules run approved versions only.",
                         "A member acts with the lower of their account role and their role in this project.",
                         "A test cannot be approved without at least one verification step.",
                         "Runs with no passed verification are reported Not verified, never Passed.",
                         "Data-changing steps are never retried automatically.",
                         "Locator changes from self-healing need a person to accept them.",
                         "Credentials live in environments or project secrets, encrypted; never in tests or recordings.",
                         "Every step re-checks that the person who started the run still has project access."]}


class MemberIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    # SEC-042: the stored membership role was free text (e.g. "super_admin" was accepted).
    role: str = Field(default="analyst", pattern="^(viewer|analyst|project_admin)$")


MEMBER_ADD_MESSAGE = "If that account exists in your organisation, it has been added to this project."


@router.post(_P + "/members", status_code=202)
async def add_member(project_id: int, body: MemberIn, user: dict = Depends(get_current_user)):
    """VAPT-014: only an account in the project owner's organisation can be
    added, and the answer is the same whether or not the email exists, belongs
    to another organisation or was already a member, so this route cannot be
    used to discover accounts or to enrol strangers. Both outcomes are audited."""
    scope, project = await _project_scope(project_id, user)
    if project["user_id"] != user["id"] and user.get("role") != "super_admin":
        raise HTTPException(403, "Only the project owner can add members")
    owner = await _db.get_user_by_id(project["user_id"])
    org_id = (owner or {}).get("org_id")
    u = await _db.get_user_by_email(body.email.strip().lower())
    eligible = bool(u) and org_id is not None and u.get("org_id") == org_id and u["id"] != project["user_id"]
    if eligible:
        # add_project_member writes the PROJECT_MEMBER_ADDED audit row itself
        await _db.add_project_member(project_id, u["id"], body.role, user["id"], scope=scope)
    else:
        # the audit row deliberately carries no email and no reason a reader could use as an oracle
        audit_log("studio_member_add_not_applied", user.get("id", 0), project_id=str(project_id),
                  metadata={"role": body.role})
        logger.info("studio add-member not applied: project=%s by user=%s", project_id, user.get("id"))
    return {"status": "accepted", "message": MEMBER_ADD_MESSAGE}


@router.delete(_P + "/members/{member_user_id}")
async def remove_member(project_id: int, member_user_id: int, user: dict = Depends(get_current_user)):
    scope, project = await _project_scope(project_id, user)
    if project["user_id"] != user["id"] and user.get("role") != "super_admin":
        raise HTTPException(403, "Only the project owner can remove members")
    return {"removed": await _db.remove_project_member(project_id, member_user_id, user["id"], scope=scope)}


@router.post(_P + "/retention/purge")
async def purge_evidence(project_id: int, user: dict = Depends(get_current_user)):
    await _project(project_id, user, Permission.MANAGE_AUTOMATION_ENVIRONMENTS)
    days = int(os.environ.get("STUDIO_EVIDENCE_RETENTION_DAYS", "90"))
    cutoff = time.time() - days * 86400
    removed = 0
    for r in store.list_runs(project_id, limit=100000):
        if r["status"] in store.TERMINAL_RUN_STATES and (r["finished_at"] or 0) < cutoff:
            d = service.evidence_dir(project_id, r["id"])
            if d.is_dir():
                for f in d.iterdir():
                    f.unlink(missing_ok=True)
                    removed += 1
                d.rmdir()
    _audit(AuditEvent.STUDIO_EVIDENCE_PURGED, user, project_id, "", {"files": removed, "older_than_days": days})
    return {"files_removed": removed, "older_than_days": days}
