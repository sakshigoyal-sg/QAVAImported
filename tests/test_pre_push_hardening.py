"""
Pre-push hardening packet (2026-08-22) — regression tests for the 3 fixes
from the pre-push security review of the 24 outgoing commits:

  1. execution_runs.observed_message is sanitized before every write, in
     both run_execution_job and run_flow_execution_job (app.py), same as
     job.error/job.message already were.
  2. GET /health no longer exposes KB-eligibility governance internals to
     an unauthenticated caller; that detail moved to the authenticated
     GET /api/admin/kb/eligibility-health (RBAC: MANAGE_INGESTION).
  3. core/repository_scope.py::require_scope() distinguishes None from a
     genuine falsy-but-valid identifier (0, "") instead of using truthiness.

Isolated temp SQLite DB, same pattern as tests/test_run_execution_job_capability_gate.py.
"""
import uuid

import httpx
import pytest

import automation.runner as _runner
import core.database as _database
from app import Job, JobStatus, JobType, JOB_STORE, run_execution_job, _sanitize_error
from core.database import create_project, create_user, init_db

pytestmark = pytest.mark.anyio

REALISTIC_API_KEY_ERROR = (
    "anthropic.APIStatusError: Error code: 401 - "
    "{'error': {'message': 'invalid x-api-key sk-ant-api03-ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'}}"
)
REALISTIC_AUTH_HEADER_ERROR = (
    "requests.exceptions.HTTPError: 401 Client Error: Unauthorized for url: "
    "https://api.example-oracle-proxy.com/v1/execute "
    "(Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dGVzdHNpZ25hdHVyZQ)"
)


# ── Unit: _sanitize_error itself ─────────────────────────────────────────

def test_sanitize_error_redacts_known_provider_api_key():
    out = _sanitize_error(REALISTIC_API_KEY_ERROR)
    assert "sk-ant-api03" not in out
    assert "[REDACTED]" in out


def test_sanitize_error_redacts_generic_authorization_header():
    out = _sanitize_error(REALISTIC_AUTH_HEADER_ERROR)
    assert "eyJhbGciOiJIUzI1NiJ9" not in out
    assert "[REDACTED]" in out
    assert "Bearer [REDACTED]" in out or "bearer [REDACTED]" in out.lower()


def test_sanitize_error_is_noop_on_clean_text():
    clean = "Element #submit-btn not found after 30s timeout"
    assert _sanitize_error(clean) == clean


def test_sanitize_error_handles_empty_and_none():
    assert _sanitize_error("") == ""
    assert _sanitize_error(None) is None


# ── End-to-end: execution_runs.observed_message sanitization ────────────

@pytest.fixture(autouse=True)
def _temp_db(monkeypatch, tmp_path):
    db_path = tmp_path / "test_pre_push_hardening_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    yield db_path


@pytest.fixture()
async def ctx(_temp_db):
    await init_db()
    user = await create_user(f"hardening-{uuid.uuid4().hex[:8]}@example.com", "hardeningtest", "not-a-real-hash")
    proj = await create_project(user["id"], "Project H", "Acme", ["ERP"])
    return {"user_id": user["id"], "project_id": proj["id"]}


def _definition(tc_entity_id: str) -> dict:
    return {
        "tc_entity_id": tc_entity_id,
        "steps": [{"step_no": 1, "action": "navigate", "target": "/home", "value": "", "expected": ""}],
        "environment_binding": "FUSION_TEST",
        "job_id": "job-1", "tc_id": "TC-1",
    }


def _job(job_id: str, project_id: int, user_id: int = None) -> Job:
    job = Job(job_id=job_id, job_type=JobType.AUTOMATED_EXECUTION, project_id=project_id)
    if user_id is not None:
        job.params["user_id"] = user_id  # matches what the real route sets before dispatch — needed for _assert_job_owner
    JOB_STORE[job_id] = job
    return job


async def _seed_execution_run(run_id: str, project_id: int, user_id: int) -> None:
    """run_execution_job's complete_execution_run() is a plain UPDATE — the
    real /execute route creates the execution_runs row synchronously before
    dispatching the background job. Match that here so the UPDATE (and this
    test's readback) actually hits a real row."""
    await _database.create_execution_run(
        run_id=run_id, project_id=project_id, tc_entity_id="tc:1", job_id="job-1",
        tc_id="TC-1", environment="FUSION_TEST", oracle_release="26C", adapter="mock_v1",
        triggered_by=user_id,
    )


async def test_observed_message_sanitized_on_exception_path(ctx, monkeypatch):
    """The literal regression this packet fixes: run_execution raising an
    exception whose message embeds an API key must not leak that key into
    execution_runs.observed_message, even though the prior code already
    redacted the parallel job.error field on the same exception."""
    def _boom(*a, **kw):
        raise RuntimeError(REALISTIC_API_KEY_ERROR)
    monkeypatch.setattr(_runner, "run_execution", _boom)

    job_id, run_id = str(uuid.uuid4()), str(uuid.uuid4())
    job = _job(job_id, ctx["project_id"])
    await _seed_execution_run(run_id, ctx["project_id"], ctx["user_id"])

    await run_execution_job(
        job_id, run_id, ctx["project_id"], "tc:1", _definition("tc:1"), "FUSION_TEST", ctx["user_id"],
    )

    assert job.status == JobStatus.FAILED
    assert "sk-ant-api03" not in (job.error or "")
    assert "sk-ant-api03" not in (job.message or "")

    persisted = await _database.get_execution_run(run_id)
    assert persisted is not None
    assert "sk-ant-api03" not in (persisted.get("observed_message") or "")


async def test_observed_message_sanitized_on_success_path_with_embedded_secret(ctx, monkeypatch, _temp_db):
    """A non-exception path: run_execution returns normally but its own
    observed_message field (sourced from a step's error_message or an
    internally-caught exception inside the adapter) happens to carry a
    credential — this must be redacted too, not just the except-block
    path. Proves the fix isn't narrowly scoped to str(e) in app.py's own
    try/except."""
    def _fake_run(run_id, executable_test, adapter, artifact_dir, *a, **kw):
        return {
            "overall_status": "FAILED",
            "page_url": "",
            "observed_message": REALISTIC_AUTH_HEADER_ERROR,
            "failure_classification": "SYSTEM",
            "failure_classification_source": "SYSTEM",
            "trace_path": "", "log_path": "",
            "step_results": [],
        }
    monkeypatch.setattr(_runner, "run_execution", _fake_run)

    job_id, run_id = str(uuid.uuid4()), str(uuid.uuid4())
    job = _job(job_id, ctx["project_id"])
    await _seed_execution_run(run_id, ctx["project_id"], ctx["user_id"])

    await run_execution_job(
        job_id, run_id, ctx["project_id"], "tc:1", _definition("tc:1"), "FUSION_TEST", ctx["user_id"],
    )

    assert job.status == JobStatus.COMPLETE  # the job itself didn't raise — result carried the failure info
    persisted = await _database.get_execution_run(run_id)
    assert persisted is not None
    assert "eyJhbGciOiJIUzI1NiJ9" not in (persisted.get("observed_message") or "")
    assert "[REDACTED]" in (persisted.get("observed_message") or "")

    import sqlite3
    conn = sqlite3.connect(str(_temp_db))
    try:
        rows = conn.execute(
            "SELECT notes FROM test_execution_records WHERE project_id=?", (ctx["project_id"],)
        ).fetchall()
    finally:
        conn.close()
    assert rows  # the create_execution_record write happened
    for (notes,) in rows:
        assert "eyJhbGciOiJIUzI1NiJ9" not in (notes or "")


async def test_status_api_response_does_not_leak_secret(ctx, monkeypatch):
    """Confirms the API surface, not just the DB row: GET /status/{job_id}
    must not echo the secret back to the client either."""
    def _boom(*a, **kw):
        raise RuntimeError(REALISTIC_API_KEY_ERROR)
    monkeypatch.setattr(_runner, "run_execution", _boom)

    job_id, run_id = str(uuid.uuid4()), str(uuid.uuid4())
    _job(job_id, ctx["project_id"], user_id=ctx["user_id"])
    await _seed_execution_run(run_id, ctx["project_id"], ctx["user_id"])

    await run_execution_job(
        job_id, run_id, ctx["project_id"], "tc:1", _definition("tc:1"), "FUSION_TEST", ctx["user_id"],
    )

    from app import app
    from core.auth import get_current_user

    async def _fake_user():
        return {"id": ctx["user_id"], "email": "hardening@example.com", "role": "analyst"}
    app.dependency_overrides[get_current_user] = _fake_user
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            resp = await c.get(f"/status/{job_id}", headers={"Authorization": "Bearer x"})
        assert resp.status_code == 200
        body = resp.text
        assert "sk-ant-api03" not in body
    finally:
        app.dependency_overrides.pop(get_current_user, None)


# ── /health no longer leaks KB-eligibility internals; moved to admin route ─

async def test_health_route_returns_only_basic_status():
    from app import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        resp = await c.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert "kb_eligibility" not in body
    # VAPT-017: liveness only — no version / provider / format fingerprinting.
    assert body == {"status": "ok"}


async def test_eligibility_health_route_forbidden_without_permission(ctx):
    from app import app
    from core.auth import get_current_user

    async def _fake_user():
        return {"id": ctx["user_id"], "email": "hardening@example.com", "role": "analyst"}
    app.dependency_overrides[get_current_user] = _fake_user
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            resp = await c.get("/api/admin/kb/eligibility-health", headers={"Authorization": "Bearer x"})
        assert resp.status_code == 403
    finally:
        app.dependency_overrides.pop(get_current_user, None)


async def test_eligibility_health_route_allowed_for_org_admin(ctx):
    from app import app
    from core.auth import get_current_user

    async def _fake_user():
        return {"id": ctx["user_id"], "email": "hardening@example.com", "role": "org_admin"}
    app.dependency_overrides[get_current_user] = _fake_user
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            resp = await c.get("/api/admin/kb/eligibility-health", headers={"Authorization": "Bearer x"})
        assert resp.status_code == 200
        body = resp.json()
        assert "globally_requested" in body
        assert "enforced_modules" in body
    finally:
        app.dependency_overrides.pop(get_current_user, None)
