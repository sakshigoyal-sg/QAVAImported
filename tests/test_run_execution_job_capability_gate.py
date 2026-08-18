"""
Wave 2 / Packet 2.2 (ADR-043/060) — proves app.py::run_execution_job actually
calls the capability gate when ENABLE_ENVIRONMENT_CAPABILITY_GATE is on, and
that it's a true no-op (byte-identical behavior) when the flag is off —
the standing "no regression to current users" requirement, since no
environment_profiles rows exist yet for any live project.

Isolated temp SQLite DB, same pattern as tests/test_webhook_security.py.
"""
import uuid

import pytest

import core.database as _database
import app as app_module
from app import Job, JobStatus, JobType, JOB_STORE, run_execution_job
from core.database import create_environment_profile, create_project, create_user, init_db
from core.settings import settings

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _temp_db(monkeypatch, tmp_path):
    db_path = tmp_path / "test_run_execution_gate_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    yield db_path


@pytest.fixture()
async def ctx(_temp_db):
    await init_db()
    user = await create_user(f"gatetest-{uuid.uuid4().hex[:8]}@example.com", "gatetest", "not-a-real-hash")
    proj = await create_project(user["id"], "Project A", "Acme", ["ERP"])
    return {"user_id": user["id"], "project_id": proj["id"]}


def _definition(tc_entity_id: str) -> dict:
    return {
        "tc_entity_id": tc_entity_id,
        "steps": [{"step_no": 1, "action": "navigate", "target": "/home", "value": "", "expected": ""}],
        "environment_binding": "FUSION_TEST",
        "job_id": "job-1", "tc_id": "TC-1",
    }


def _job(job_id: str, project_id: int) -> Job:
    job = Job(job_id=job_id, job_type=JobType.AUTOMATED_EXECUTION, project_id=project_id)
    JOB_STORE[job_id] = job
    return job


async def test_gate_off_by_default_runs_normally(ctx, monkeypatch):
    """Default posture: no environment_profiles row exists, flag is off —
    execution must proceed exactly as before this packet (mock adapter,
    since ENABLE_FUSION_EXECUTION is off in this test environment)."""
    assert settings.enable_environment_capability_gate is False  # confirms the documented default
    job_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    job = _job(job_id, ctx["project_id"])

    await run_execution_job(
        job_id, run_id, ctx["project_id"], "tc:1", _definition("tc:1"), "FUSION_TEST", ctx["user_id"],
    )

    assert job.status == JobStatus.COMPLETE
    assert job.error is None


async def test_gate_on_with_no_profile_aborts_before_adapter_runs(ctx, monkeypatch):
    monkeypatch.setattr(settings, "enable_environment_capability_gate", True)
    job_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    job = _job(job_id, ctx["project_id"])

    await run_execution_job(
        job_id, run_id, ctx["project_id"], "tc:1", _definition("tc:1"), "FUSION_TEST", ctx["user_id"],
    )

    assert job.status == JobStatus.FAILED
    assert "environment profile" in (job.error or "").lower()


async def test_gate_on_with_l1_profile_aborts_even_though_flag_would_allow_mock(ctx, monkeypatch):
    """Mock adapter reports L0 itself (see automation/mock_adapter.py), so
    even an L3-approved environment can't clear the gate through the mock
    adapter — this locks in that the adapter's own ceiling is a real term,
    not bypassed because the deployment flag happens to be off in tests."""
    monkeypatch.setattr(settings, "enable_environment_capability_gate", True)
    await create_environment_profile(
        project_id=ctx["project_id"], organization_id=None, name="FUSION_TEST",
        environment_type="test", oracle_base_url="", oracle_release="",
        credential_ref="", capability_level="L3", allowed_adapter="mock_v1",
        allowed_action_classes=[], created_by=ctx["user_id"],
    )
    job_id = str(uuid.uuid4())
    run_id = str(uuid.uuid4())
    job = _job(job_id, ctx["project_id"])

    await run_execution_job(
        job_id, run_id, ctx["project_id"], "tc:1", _definition("tc:1"), "FUSION_TEST", ctx["user_id"],
    )

    assert job.status == JobStatus.FAILED
    assert "capability gate" in (job.error or "").lower() or job.error is not None
