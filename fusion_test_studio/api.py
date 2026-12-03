"""Standalone FastAPI application. Run: uvicorn fusion_test_studio.api:app."""

import os, sqlite3, tempfile, uuid

from core.env import env_value

os.umask(0o077)  # OPS-032: this process creates its own SQLite DB and evidence files
from concurrent.futures import TimeoutError as FutureTimeoutError
from pathlib import Path
from typing import Dict, List, Optional
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from .manager import TestManager
from .agent_runtime import RecorderWorker, WorkerBusyError
from .auth import Actor, require_role
from .logging_config import log
from .ratelimit import RateLimiter
from .security import normalize_recording_url, SecurityPolicyError
from .contracts import flow_from_dict, ContractError
from .playback import readiness_errors
from .extension_bridge import ExtensionBridge, ExtensionBridgeError
from .healing import HealingProposal
from .contracts import LocatorCandidate as _LocatorCandidate
from .browser_agent import EVIDENCE_ROOT, SUPPORTED_BROWSER_TYPES, prune_evidence


def _resolve_studio_db() -> str:
    """OPS-030: the OS temp dir is wiped on reboot/cleanup, and a cron job that
    sweeps old temp files can delete it mid-run. Defaulting to it is only ever
    acceptable for development/test; a real non-dev deployment must say where
    its DB lives explicitly."""
    env = env_value("development")
    configured = os.environ.get("FUSION_STUDIO_DB", "").strip()
    tmp_default = os.path.join(tempfile.gettempdir(), "fusion-test-studio.db")
    if env in ("development", "dev", "test"):
        return configured or tmp_default
    tmp_dir = os.path.realpath(tempfile.gettempdir())
    resolved = os.path.realpath(configured) if configured else ""
    under_tmp = bool(resolved) and (resolved == tmp_dir or resolved.startswith(tmp_dir + os.sep))
    if not configured or under_tmp:
        raise SystemExit(
            "FUSION_STUDIO_DB is unset or points under the OS temp directory (%s), and ENV=%s is not "
            "development/dev/test. Refusing to start: a temp-directory database can be wiped by a reboot "
            "or a routine temp-file cleanup. Set FUSION_STUDIO_DB to a real, persistent path." % (tmp_dir, env)
        )
    return configured


DB = _resolve_studio_db()
ALLOWED_RECORDING_HOSTS = [
    h.strip().casefold() for h in os.environ.get("FUSION_STUDIO_ALLOWED_HOSTS", "").split(",") if h.strip()
]
ENABLE_LOCATOR_HEALING = os.environ.get("FUSION_STUDIO_ENABLE_LOCATOR_HEALING", "").strip().lower() in (
    "1",
    "true",
    "yes",
)
PRODUCTION_ENVIRONMENT = os.environ.get("FUSION_STUDIO_PRODUCTION_ENV", "").strip().lower() in ("1", "true", "yes")
manager = TestManager(DB)
extension_bridge = ExtensionBridge(DB, manager)
recorder_worker = RecorderWorker()
rate_limiter = RateLimiter()
app = FastAPI(title="Fusion Test Automation & Assurance Studio", version="0.3.0")
_EXT_IDS = [i.strip() for i in os.environ.get("FUSION_STUDIO_EXTENSION_IDS", "").split(",") if i.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=(r"chrome-extension://(" + "|".join(__import__("re").escape(i) for i in _EXT_IDS) + ")")
    if _EXT_IDS
    else r"chrome-extension://[a-p]{32}",
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)

# Recoverable/expected failure modes that must never leak as an unstructured
# 500 -- caught at the specific routes that can raise them (a clearer message
# than the exception-handler backstop below), and by the backstop itself for
# anything else. WorkerBusyError/FutureTimeoutError -> the single RecorderWorker
# is either at capacity or its current generation was just replaced after a
# stuck call; sqlite3.OperationalError -> a concurrent writer briefly held the
# same case's row past the busy_timeout.
_BUSY_EXCEPTIONS = (WorkerBusyError, FutureTimeoutError, sqlite3.OperationalError)


@app.middleware("http")
async def _rate_limit_middleware(request: Request, call_next):
    if not request.url.path.startswith("/api/"):
        return await call_next(request)
    authorization = request.headers.get("authorization", "")
    key = (
        authorization[7:]
        if authorization.startswith("Bearer ")
        else (request.client.host if request.client else "unknown")
    )
    allowed, retry_after = rate_limiter.allow(key)
    if not allowed:
        return JSONResponse(
            status_code=429,
            content={"detail": "rate limit exceeded, retry shortly"},
            headers={"Retry-After": str(retry_after)},
        )
    return await call_next(request)


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception):
    """Systemic backstop, not a substitute for the specific _BUSY_EXCEPTIONS ->
    503 mappings at individual routes below: guarantees every *unanticipated*
    exception still returns a structured, traceback-free body, with an
    error_id a support engineer can correlate against the log line this also
    writes."""
    error_id = uuid.uuid4().hex[:12]
    log.exception("unhandled_exception", error_id=error_id, path=str(request.url.path))
    return JSONResponse(status_code=500, content={"detail": {"message": "internal error", "error_id": error_id}})


class CaseIn(BaseModel):
    project: str
    title: str = Field(min_length=2, max_length=200)
    tags: List[str] = Field(default_factory=list)
    flow: Optional[Dict] = None


class SuiteIn(BaseModel):
    project: str
    name: str
    case_ids: List[str]
    groups: Dict[str, str] = Field(default_factory=dict)


class PlanIn(BaseModel):
    project: str
    name: str
    release: str
    environment: str
    suite_ids: List[str]


class RunIn(BaseModel):
    project: str
    selected: Optional[List[str]] = None
    confirm_sensitive_actions: bool = False
    data_table: Optional[List[Dict[str, str]]] = Field(default=None, max_length=200)
    browser: str = "chromium"


class ReportIn(BaseModel):
    project: str
    run_ids: List[str]
    approved_by: str = ""


class RecordingStartIn(BaseModel):
    project: str
    start_url: str
    headless: bool = False


class RecordingFinishIn(BaseModel):
    name: str
    pillar: str
    module: str
    process: str
    tags: List[str] = Field(default_factory=list)


class CaseUpdateIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    tags: List[str] = Field(default_factory=list)
    flow: Dict
    expected_revision: int = Field(ge=1)


class CaseApproveIn(BaseModel):
    project: str
    expected_revision: int = Field(ge=1)


class CombineStepsIn(BaseModel):
    project: str
    step_ids: List[str] = Field(min_length=2)
    expected_revision: int = Field(ge=1)


class ExtensionPairingIn(BaseModel):
    project: str = Field(min_length=1, max_length=120)


class ExtensionClaimIn(BaseModel):
    code: str = Field(min_length=17, max_length=17)
    extension_id: str = Field(min_length=32, max_length=32)


class ExtensionStartIn(BaseModel):
    name: str
    pillar: str
    module: str
    process: str


class ExtensionEventsIn(BaseModel):
    events: List[Dict]


class HealingReviewIn(BaseModel):
    project: str
    reviewer: str = ""
    decision: str
    expected_revision: Optional[int] = Field(default=None, ge=1)


class EvidencePruneIn(BaseModel):
    retention_days: Optional[int] = Field(default=None, ge=1)


def _extension_token(authorization: str = Header(default="")):
    if not authorization.startswith("Bearer "):
        raise HTTPException(
            401,
            {
                "message": "extension bearer token is required",
                "hint": "Reload the extension and pair it again from Test Studio.",
            },
        )
    return authorization[7:]


def _bridge_detail(e: ExtensionBridgeError):
    """Keeps the wire contract backward compatible: detail stays a plain
    string (str(e)) unless the raise site attached a hint, in which case it
    becomes {message,hint} -- callers that only ever read a string (older
    extension builds, existing tests) still get a usable message either way."""
    return {"message": str(e), "hint": e.hint} if getattr(e, "hint", None) else str(e)


def _persist_healing_events(project: str, case_id: str, run_id: str, healing_events_payload):
    """healing_events_payload is the JSON-serialized list produced by
    ManagedRecorderAgent.playback() (asdict(HealingProposal) per entry). Every
    attempt -- any disposition -- gets a durable, reviewable row; RUNTIME_RECOVERY
    already only affected the one run that already completed."""
    for item in healing_events_payload or []:
        try:
            candidate = _LocatorCandidate(**item["candidate"])
            proposal = HealingProposal(
                step_id=item["step_id"],
                failed_locator=item["failed_locator"],
                candidate=candidate,
                confidence=item["confidence"],
                disposition=item["disposition"],
                may_continue_this_run=item["may_continue_this_run"],
                requires_human_review=item["requires_human_review"],
                reason=item["reason"],
                page_url=item.get("page_url", ""),
                ancestor_context=item.get("ancestor_context") or [],
                side=item.get("side", "source"),
            )
            manager.record_healing_event(
                project,
                case_id,
                proposal.step_id,
                run_id,
                proposal,
                page_url=proposal.page_url,
                ancestor_context=proposal.ancestor_context,
            )
        except (KeyError, TypeError):
            continue  # a malformed entry must never abort an otherwise-successful run


@app.get("/health")
def health():
    db_ok = True
    try:
        with manager.db() as c:
            c.execute("SELECT 1")
    except Exception:
        db_ok = False
    worker = recorder_worker.status_snapshot()
    return {
        "status": "ok" if db_ok else "degraded",
        "service": "fusion-test-studio",
        "portal_connected": False,
        "db": db_ok,
        "worker": worker,
    }


@app.post("/api/extension/pairings", status_code=201)
def create_extension_pairing(body: ExtensionPairingIn, actor: Actor = Depends(require_role("operator"))):
    try:
        pairing = extension_bridge.create_pairing(body.project)
        manager.record_audit_event(
            body.project, actor.name, "EXTENSION_PAIRING_CREATED", "pairing", pairing.get("pairing_id", "")
        )
        return pairing
    except ExtensionBridgeError as e:
        raise HTTPException(422, _bridge_detail(e)) from e


@app.get("/api/extension/pairings/{pairing_id}")
def extension_pairing_status(pairing_id: str, actor: Actor = Depends(require_role("viewer"))):
    try:
        return extension_bridge.pairing_status(pairing_id)
    except ExtensionBridgeError as e:
        raise HTTPException(404, _bridge_detail(e)) from e


@app.post("/api/extension/pairings/claim")
def claim_extension_pairing(body: ExtensionClaimIn):
    # No human API key here by design -- the pairing code itself (single-use,
    # 10-minute expiry, 64 bits of entropy) is the device's credential. This is
    # the extension pairing to a project a human already authorized via the
    # operator-gated create_extension_pairing route above.
    try:
        return extension_bridge.claim(body.code, body.extension_id)
    except ExtensionBridgeError as e:
        raise HTTPException(401, _bridge_detail(e)) from e


@app.post("/api/extension/recordings", status_code=201)
def start_extension_recording(body: ExtensionStartIn, authorization: str = Header(default="")):
    try:
        return extension_bridge.start(_extension_token(authorization), body.dict())
    except ExtensionBridgeError as e:
        raise HTTPException(422, _bridge_detail(e)) from e


@app.post("/api/extension/recordings/{recording_id}/events")
def append_extension_events(recording_id: str, body: ExtensionEventsIn, authorization: str = Header(default="")):
    try:
        return extension_bridge.append_events(_extension_token(authorization), recording_id, body.events)
    except ExtensionBridgeError as e:
        raise HTTPException(422, _bridge_detail(e)) from e


@app.post("/api/extension/recordings/{recording_id}/finish", status_code=201)
def finish_extension_recording(recording_id: str, authorization: str = Header(default="")):
    try:
        return extension_bridge.finish(_extension_token(authorization), recording_id)
    except ExtensionBridgeError as e:
        raise HTTPException(422, _bridge_detail(e)) from e


@app.post("/api/cases", status_code=201)
def create_case(body: CaseIn, actor: Actor = Depends(require_role("operator"))):
    case = manager.create_case(body.project, body.title, body.tags, body.flow)
    manager.record_audit_event(body.project, actor.name, "CASE_CREATED", "case", case["id"])
    return case


@app.get("/api/cases")
def cases(project: str, q: str = "", tag: str = "", actor: Actor = Depends(require_role("viewer"))):
    return manager.search(project, q, [tag] if tag else [])


@app.get("/api/suites")
def suites(project: str, actor: Actor = Depends(require_role("viewer"))):
    return manager.suites(project)


@app.get("/api/plans")
def plans(project: str, actor: Actor = Depends(require_role("viewer"))):
    return manager.plans(project)


@app.get("/api/runs")
def runs(project: str, actor: Actor = Depends(require_role("viewer"))):
    return manager.runs(project)


@app.get("/api/reports")
def reports(project: str, actor: Actor = Depends(require_role("viewer"))):
    return manager.reports(project)


@app.get("/api/audit")
def audit(project: str, limit: int = 200, actor: Actor = Depends(require_role("admin"))):
    return manager.audit_events(project, limit)


@app.get("/api/cases/{case_id}")
def get_case(case_id: str, project: str, actor: Actor = Depends(require_role("viewer"))):
    try:
        return manager.case(project, case_id)
    except KeyError as e:
        raise HTTPException(404, str(e)) from e


@app.put("/api/cases/{case_id}")
def update_case(case_id: str, project: str, body: CaseUpdateIn, actor: Actor = Depends(require_role("operator"))):
    try:
        flow = flow_from_dict(body.flow)
        if flow.project_ref != project:
            raise ValueError("flow belongs to another project")
        result = manager.update_case(project, case_id, body.title, body.tags, flow.to_dict(), body.expected_revision)
        manager.record_audit_event(project, actor.name, "CASE_UPDATED", "case", case_id)
        return result
    except (ValueError, TypeError, KeyError, ContractError) as e:
        raise HTTPException(422, str(e)) from e


@app.get("/api/cases/{case_id}/readiness")
def case_readiness(
    case_id: str, project: str, confirm_sensitive_actions: bool = False, actor: Actor = Depends(require_role("viewer"))
):
    try:
        case = manager.case(project, case_id)
        flow = flow_from_dict(case["flow"])
        errors = readiness_errors(flow, confirm_sensitive_actions)
        has_sensitive = any(
            step.get("action") in ("SUBMIT", "APPROVE", "REJECT", "DELETE", "CANCEL")
            for step in (case["flow"] or {}).get("steps", [])
        )
        return {
            "ready": not errors,
            "errors": errors,
            "revision": case["revision"],
            "has_sensitive_actions": has_sensitive,
        }
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    except (ValueError, TypeError) as e:
        return {"ready": False, "errors": [str(e)]}


@app.post("/api/cases/{case_id}/approve")
def approve_case(case_id: str, body: CaseApproveIn, actor: Actor = Depends(require_role("admin"))):
    try:
        result = manager.approve_case(body.project, case_id, body.expected_revision)
        manager.record_audit_event(body.project, actor.name, "CASE_APPROVED", "case", case_id)
        return result
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@app.post("/api/cases/{case_id}/combine-multi-select")
def combine_multi_select(case_id: str, body: CombineStepsIn, actor: Actor = Depends(require_role("admin"))):
    try:
        result = manager.combine_into_multi_select(body.project, case_id, body.step_ids, body.expected_revision)
        manager.record_audit_event(
            body.project, actor.name, "STEPS_COMBINED", "case", case_id, {"step_ids": body.step_ids}
        )
        return result
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@app.post("/api/cases/{case_id}/execute", status_code=201)
def execute_case(
    case_id: str,
    project: str,
    headless: bool = True,
    confirm_sensitive_actions: bool = False,
    browser: str = "chromium",
    actor: Actor = Depends(require_role("operator")),
):
    if not ALLOWED_RECORDING_HOSTS:
        raise HTTPException(503, "No approved execution environment is configured")
    if browser not in SUPPORTED_BROWSER_TYPES:
        raise HTTPException(422, f"browser must be one of {sorted(SUPPORTED_BROWSER_TYPES)}")
    try:
        case = manager.case(project, case_id)
        flow = flow_from_dict(case["flow"])
        result = manager.run_case(
            project,
            case_id,
            lambda _case: recorder_worker.call(
                "playback",
                flow.to_dict(),
                ALLOWED_RECORDING_HOSTS,
                headless,
                enable_healing=ENABLE_LOCATOR_HEALING,
                production_environment=PRODUCTION_ENVIRONMENT,
                approved_for_sensitive_actions=confirm_sensitive_actions,
                browser_type=browser,
                timeout=300,
            ),
        )
        for entry in result.get("results", []):
            _persist_healing_events(project, case_id, result.get("id", ""), entry.get("healing_events"))
        manager.record_audit_event(
            project,
            actor.name,
            "CASE_EXECUTED",
            "case",
            case_id,
            {"run_id": result.get("id"), "status": result.get("status")},
        )
        return result
    except KeyError as e:
        raise HTTPException(404, str(e)) from e
    except (ValueError, TypeError, RuntimeError) as e:
        raise HTTPException(422, str(e)) from e
    except _BUSY_EXCEPTIONS as e:
        log.error("execute_case_busy", project=project, case_id=case_id, error=type(e).__name__)
        raise HTTPException(503, {"message": "the recorder worker is busy, retry shortly"}) from e


@app.post("/api/suites", status_code=201)
def suite(body: SuiteIn, actor: Actor = Depends(require_role("operator"))):
    try:
        sid = manager.create_suite(body.project, body.name, body.case_ids, body.groups)
        manager.record_audit_event(body.project, actor.name, "SUITE_CREATED", "suite", sid)
        return {"id": sid}
    except (ValueError, KeyError) as e:
        raise HTTPException(422, str(e)) from e


@app.post("/api/plans", status_code=201)
def plan(body: PlanIn, actor: Actor = Depends(require_role("operator"))):
    try:
        pid = manager.create_plan(body.project, body.name, body.release, body.environment, body.suite_ids)
        manager.record_audit_event(body.project, actor.name, "PLAN_CREATED", "plan", pid)
        return {"id": pid}
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@app.post("/api/plans/{plan_id}/runs", status_code=201)
def run(plan_id: str, body: RunIn, actor: Actor = Depends(require_role("operator"))):
    if not ALLOWED_RECORDING_HOSTS:
        raise HTTPException(503, "No approved execution environment is configured")
    if body.browser not in SUPPORTED_BROWSER_TYPES:
        raise HTTPException(422, f"browser must be one of {sorted(SUPPORTED_BROWSER_TYPES)}")

    def execute(case):
        if case["status"] != "READY":
            raise ValueError("test case is not READY")
        flow = flow_from_dict(case["flow"])
        return recorder_worker.call(
            "playback",
            flow.to_dict(),
            ALLOWED_RECORDING_HOSTS,
            True,
            enable_healing=ENABLE_LOCATOR_HEALING,
            production_environment=PRODUCTION_ENVIRONMENT,
            approved_for_sensitive_actions=body.confirm_sensitive_actions,
            data_table=body.data_table,
            browser_type=body.browser,
            timeout=300,
        )

    try:
        result = manager.run(body.project, plan_id, execute, body.selected)
        for entry in result.get("results", []):
            _persist_healing_events(
                body.project, entry.get("case_id", ""), result.get("id", ""), entry.get("healing_events")
            )
        manager.record_audit_event(
            body.project,
            actor.name,
            "PLAN_RUN",
            "plan",
            plan_id,
            {"run_id": result.get("id"), "status": result.get("status")},
        )
        return result
    except (ValueError, TypeError, KeyError) as e:
        raise HTTPException(422, str(e)) from e
    except _BUSY_EXCEPTIONS as e:
        log.error("plan_run_busy", project=body.project, plan_id=plan_id, error=type(e).__name__)
        raise HTTPException(503, {"message": "the recorder worker is busy, retry shortly"}) from e


@app.get("/api/healing-events")
def healing_events(project: str, actor: Actor = Depends(require_role("viewer"))):
    return manager.pending_healing_events(project)


@app.post("/api/healing-events/{event_id}/review")
def review_healing_event(event_id: str, body: HealingReviewIn, actor: Actor = Depends(require_role("admin"))):
    if body.decision not in ("APPROVE", "DISMISS"):
        raise HTTPException(422, "decision must be APPROVE or DISMISS")
    try:
        # The authenticated actor is the reviewer of record -- body.reviewer is
        # accepted for wire compatibility only and never trusted for attribution.
        result = manager.review_healing_event(body.project, event_id, actor.name, body.decision, body.expected_revision)
        manager.record_audit_event(
            body.project, actor.name, "HEALING_REVIEWED", "healing_event", event_id, {"decision": body.decision}
        )
        return result
    except (ValueError, KeyError) as e:
        raise HTTPException(422, str(e)) from e


@app.get("/api/evidence/{relative_path:path}")
def evidence(relative_path: str, actor: Actor = Depends(require_role("viewer"))):
    """Serves a step screenshot captured during playback. relative_path is the
    screenshot_path already returned inline on every StepResult (e.g. via
    /api/cases/{id}/execute, /api/plans/{id}/runs, and /api/runs) -- this route
    exists only because a filesystem path can't be an <img src> directly.
    Path-traversal-safe: the resolved target must stay inside EVIDENCE_ROOT."""
    root = Path(EVIDENCE_ROOT).resolve()
    target = (root / relative_path).resolve()
    if target != root and root not in target.parents:
        raise HTTPException(404, "evidence not found")
    if not target.is_file():
        raise HTTPException(404, "evidence not found")
    return FileResponse(str(target), media_type="image/png")


@app.post("/api/admin/evidence/prune")
def prune_evidence_route(body: EvidencePruneIn = EvidencePruneIn(), actor: Actor = Depends(require_role("admin"))):
    result = prune_evidence(body.retention_days)
    manager.record_audit_event("GLOBAL", actor.name, "EVIDENCE_PRUNED", "evidence", "ALL", result)
    return result


@app.post("/api/plans/{plan_id}/reports", status_code=201)
def report(plan_id: str, body: ReportIn, actor: Actor = Depends(require_role("admin"))):
    try:
        result = manager.publish(body.project, plan_id, body.run_ids, actor.name)
        manager.record_audit_event(
            body.project, actor.name, "REPORT_PUBLISHED", "plan", plan_id, {"run_ids": body.run_ids}
        )
        return result
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@app.post("/api/recordings/{session_id}/start", status_code=201)
def start_recording(session_id: str, body: RecordingStartIn, actor: Actor = Depends(require_role("operator"))):
    if not ALLOWED_RECORDING_HOSTS:
        raise HTTPException(503, "No approved Fusion recording environment is configured")
    try:
        result = recorder_worker.call(
            "start",
            session_id,
            body.project,
            normalize_recording_url(body.start_url),
            ALLOWED_RECORDING_HOSTS,
            body.headless,
        )
        manager.record_audit_event(body.project, actor.name, "RECORDING_STARTED", "recording", session_id)
        return result
    except SecurityPolicyError as e:
        raise HTTPException(422, str(e)) from e
    except _BUSY_EXCEPTIONS as e:
        log.error("start_recording_busy", project=body.project, session_id=session_id, error=type(e).__name__)
        raise HTTPException(503, {"message": "the recorder worker is busy, retry shortly"}) from e
    except Exception as e:
        raise HTTPException(422, str(e)) from e


@app.post("/api/recordings/{session_id}/finish", status_code=201)
def finish_recording(session_id: str, body: RecordingFinishIn, actor: Actor = Depends(require_role("operator"))):
    try:
        flow = recorder_worker.call("finish", session_id, body.name, body.pillar, body.module, body.process, body.tags)
        recording_summary = recorder_worker.call("last_completion")
        case = manager.create_case(flow.project_ref, body.name, body.tags, flow.to_dict())
        manager.record_audit_event(flow.project_ref, actor.name, "RECORDING_FINISHED", "case", case["id"])
        return {
            "status": "DRAFT_CREATED",
            "test_case": case,
            "flow": flow.to_dict(),
            "recording_summary": recording_summary,
            "executable": False,
        }
    except _BUSY_EXCEPTIONS as e:
        log.error("finish_recording_busy", session_id=session_id, error=type(e).__name__)
        raise HTTPException(503, {"message": "the recorder worker is busy, retry shortly"}) from e
    except Exception as e:
        raise HTTPException(422, str(e)) from e


@app.get("/api/recordings/status")
def recording_status(actor: Actor = Depends(require_role("viewer"))):
    return recorder_worker.call("status")


@app.get("/api/recordings/capabilities")
def recording_capabilities(actor: Actor = Depends(require_role("viewer"))):
    return {
        "approved_hosts": ALLOWED_RECORDING_HOSTS,
        "multi_application": True,
        "max_events": 5000,
        "sensitive_values": "REDACTED",
    }


app.mount("/", StaticFiles(directory=str(Path(__file__).parent / "static"), html=True), name="studio")
