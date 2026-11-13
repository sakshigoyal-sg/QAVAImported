"""G3 (Automation Studio Phase 0 defect): project access revoked during a run on
the OLDER execution paths, app.py::run_execution_job and run_flow_execution_job.

These paths revalidate (G1-1 resolve_scope) right before and right after the
execution phase. They are not per-step like the Studio engine, so the
guarantee tested here is that a run whose requester lost access mid-run
writes no step results, no execution record and nothing to the knowledge
graph, and the job fails with a scope error instead of reporting a result.
Isolated temp DB; mock adapter (ENABLE_FUSION_EXECUTION off).
"""
import asyncio
import threading
import uuid

import pytest

import core.database as _database
import core.settings as _settings
from app import JOB_STORE, Job, JobStatus, JobType, run_execution_job, run_flow_execution_job
from core.auth import hash_password
from core.database import (add_project_member, create_execution_run, create_project, create_user_with_role,
                           get_execution_records, get_execution_run, get_execution_steps, init_db, remove_project_member)

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "legacy_scope.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await init_db()
    yield


async def _owner_member_project():
    s = uuid.uuid4().hex[:8]
    owner = await create_user_with_role(f"o-{s}@test.local", f"o-{s}", hash_password("x-not-real-1"), "project_admin")
    member = await create_user_with_role(f"m-{s}@test.local", f"m-{s}", hash_password("x-not-real-1"), "analyst")
    p = await create_project(owner["id"], f"Legacy {s}", "Client", ["AP"])
    await add_project_member(p["id"], member["id"], "analyst", owner["id"])
    return owner, member, p


def _definition():
    return {"tc_entity_id": "tc:1", "job_id": "job-1", "tc_id": "TC-1", "tc_name": "Legacy",
            "steps": [{"step_no": 1, "action": "navigate", "target": "/home", "value": "", "expected": ""},
                      {"step_no": 2, "action": "assert_text", "target": "status", "value": "", "expected": "Done"}]}


def _job(project_id):
    jid = str(uuid.uuid4())
    JOB_STORE[jid] = Job(job_id=jid, job_type=JobType.AUTOMATED_EXECUTION, project_id=project_id)
    return jid


def _revoke_from_worker_thread(project_id, member_id, owner_id):
    th = threading.Thread(target=lambda: asyncio.run(remove_project_member(project_id, member_id, owner_id)))
    th.start()
    th.join()


async def test_revoked_before_start_never_runs_the_adapter(monkeypatch):
    owner, member, p = await _owner_member_project()
    called = []
    import automation.runner as runner
    monkeypatch.setattr(runner, "run_execution", lambda *a, **k: called.append(1) or {})
    run_id = str(uuid.uuid4())
    await create_execution_run(run_id, p["id"], "tc:1", "job-1", "TC-1", "FUSION_TEST", "", "mock_v1", member["id"])
    await remove_project_member(p["id"], member["id"], owner["id"])
    jid = _job(p["id"])
    await run_execution_job(jid, run_id, p["id"], "tc:1", _definition(), "FUSION_TEST", member["id"])
    assert called == []
    assert JOB_STORE[jid].status == JobStatus.FAILED
    assert (await get_execution_run(run_id))["overall_status"] == "ERROR"
    assert await get_execution_steps(run_id) == []


async def test_revoked_during_the_run_records_no_result(monkeypatch):
    owner, member, p = await _owner_member_project()
    import automation.runner as runner
    real = runner.run_execution

    def revoke_then_run(*a, **k):
        _revoke_from_worker_thread(p["id"], member["id"], owner["id"])
        return real(*a, **k)
    monkeypatch.setattr(runner, "run_execution", revoke_then_run)
    run_id = str(uuid.uuid4())
    await create_execution_run(run_id, p["id"], "tc:1", "job-1", "TC-1", "FUSION_TEST", "", "mock_v1", member["id"])
    jid = _job(p["id"])
    await run_execution_job(jid, run_id, p["id"], "tc:1", _definition(), "FUSION_TEST", member["id"])
    job = JOB_STORE[jid]
    assert job.status == JobStatus.FAILED and job.result is None
    run = await get_execution_run(run_id)
    assert run["overall_status"] == "ERROR"                       # not PASSED / FAILED / NOT_VERIFIED
    assert await get_execution_steps(run_id) == []                 # no step results written after revocation
    assert await get_execution_records(p["id"], tc_id="TC-1") == []  # no test_execution_records row


async def test_control_still_valid_scope_records_results(monkeypatch):
    owner, member, p = await _owner_member_project()
    run_id = str(uuid.uuid4())
    await create_execution_run(run_id, p["id"], "tc:1", "job-1", "TC-1", "FUSION_TEST", "", "mock_v1", member["id"])
    jid = _job(p["id"])
    await run_execution_job(jid, run_id, p["id"], "tc:1", _definition(), "FUSION_TEST", member["id"])
    assert JOB_STORE[jid].status == JobStatus.COMPLETE
    assert len(await get_execution_steps(run_id)) == 2


async def test_flow_execution_job_revoked_during_the_run(monkeypatch):
    owner, member, p = await _owner_member_project()
    import core.flow_execution_engine as fee
    calls = []

    async def fake_execute(**kw):
        calls.append(kw)
        await remove_project_member(p["id"], member["id"], owner["id"])
        return {"overall_status": "PASSED", "observed_message": "", "steps": [], "step_results": []}
    monkeypatch.setattr(fee, "execute_flow_version", fake_execute)
    jid = _job(p["id"])
    run_id = str(uuid.uuid4())
    await run_flow_execution_job(jid, run_id, p["id"], 1, "FUSION_TEST", member["id"])
    assert calls, "the flow engine was not invoked at all"
    job = JOB_STORE[jid]
    assert job.status == JobStatus.FAILED and "PASSED" not in (job.message or "")
