"""
ADR-079(a) / ADR-091 — durable job envelope written BEFORE a job is queued,
failure handling, and crash recovery.

1. Ordering: app.py::_track_job must write the durable envelope
   (core/job_queue.py::mark_job_running) before the job body is scheduled.
   The fake envelope writer takes 0.2s on purpose, standing in for a real
   PostgreSQL round trip; the old fire-and-forget asyncio.create_task version
   failed these tests.
2. Failure: a failed envelope write falls back to a marked SQLite job_history
   row; if that also fails, the job is logged CRITICAL. Never silent.
3. Crash: a "kill" between scheduling and running (the job body never runs and
   JOB_STORE is wiped, as when the process dies) is recovered by
   app.py::_recover_orphaned_jobs — the exact function lifespan startup calls —
   as a 'failed' job_history row.

The PostgreSQL envelope here is an in-memory stand-in with the same contract
as core/job_queue.py (mark_job_running / reclaim_orphaned_jobs). job_history is
a real, isolated SQLite DB. The real-PostgreSQL version of the crash case is
tests/live/test_job_orphan_recovery.py.
"""
import asyncio
import json
import logging
import uuid

import httpx
import pytest

import app as _app
import core.database as _database
import core.job_queue as _job_queue
import core.settings as _settings
from core.auth import get_current_user, hash_password
from core.database import create_user_with_role, get_job_by_id, init_db

pytestmark = pytest.mark.anyio

_ENVELOPES: dict = {}


async def _slow_fake_mark_job_running(job_id, job_type, user_id, params):
    await asyncio.sleep(0.2)
    _ENVELOPES[job_id] = {"job_type": job_type, "user_id": user_id, "params": params}
    return True


async def _fake_reclaim_orphaned_jobs():
    rows = [{"job_id": jid, "job_type": e["job_type"], "user_id": e["user_id"], "params": e["params"]}
            for jid, e in _ENVELOPES.items()]
    _ENVELOPES.clear()
    return rows


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "test_durable_job_envelope_portal.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    monkeypatch.setattr(_settings.settings, "enable_durable_job_queue", True)
    monkeypatch.setattr(_job_queue, "mark_job_running", _slow_fake_mark_job_running)
    monkeypatch.setattr(_job_queue, "reclaim_orphaned_jobs", _fake_reclaim_orphaned_jobs)
    _ENVELOPES.clear()
    await init_db()
    yield
    _ENVELOPES.clear()


async def _make_user():
    s = uuid.uuid4().hex[:8]
    user = await create_user_with_role(f"envelope-{s}@test.local", f"envelope-{s}",
                                       hash_password("test-password-not-real"), "analyst")
    return user["id"]


def _job(job_type=None, job_id=None):
    return _app.Job(job_id=job_id or f"durable-{uuid.uuid4().hex[:8]}",
                    job_type=job_type or _app.JobType.TEST_GENERATION, params={"module": "ERP"})


async def _post_scenario(user_id, monkeypatch, job_body):
    monkeypatch.setattr(_app, "run_scenario_job_with_fallback", job_body)
    _app.app.dependency_overrides[get_current_user] = lambda: {"id": user_id, "email": "t@test.local",
                                                                "role": "analyst"}
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
            r = await c.post("/scenario/generate", data={
                "api_key": "test-key-not-real", "provider": "anthropic",
                "objective": "Create a supplier", "expected_result": "Supplier saved",
            })
    finally:
        _app.app.dependency_overrides.pop(get_current_user, None)
    assert r.status_code == 202, r.text
    return r.json()["job_id"]


def _simulate_process_kill(job_id):
    """What a kill leaves behind: no in-memory JOB_STORE entry, job body never ran."""
    _app.JOB_STORE.pop(job_id, None)


# ── 1. ordering ──────────────────────────────────────────────────────────────

async def test_track_job_returns_only_after_envelope_row_is_written():
    job = _job()
    await _app._track_job(job, 42)
    assert _ENVELOPES[job.job_id]["user_id"] == 42
    assert _app.JOB_STORE[job.job_id] is job
    _app.JOB_STORE.pop(job.job_id, None)


async def test_route_writes_envelope_before_job_body_starts(monkeypatch):
    seen = {}

    async def _job_body(job_id, params, user_id):
        seen[job_id] = job_id in _ENVELOPES

    job_id = await _post_scenario(await _make_user(), monkeypatch, _job_body)
    assert seen == {job_id: True}, "job body started before its durable envelope row was written"
    _app.JOB_STORE.pop(job_id, None)


async def test_flag_off_skips_envelope_write(monkeypatch):
    monkeypatch.setattr(_settings.settings, "enable_durable_job_queue", False)
    job = _job()
    await _app._track_job(job, 1)
    assert job.job_id not in _ENVELOPES
    assert _app.JOB_STORE[job.job_id] is job
    _app.JOB_STORE.pop(job.job_id, None)


# ── 2. crash between scheduling and run ──────────────────────────────────────

async def test_kill_between_scheduling_and_run_is_recovered_as_failed(monkeypatch):
    """/scenario/generate also upserts a 'queued' job_history row at creation;
    before ADR-091 orphan recovery's ON CONFLICT DO NOTHING left it 'queued'
    forever. It must now come back 'failed'."""
    async def _never_runs(job_id, params, user_id):
        return None

    job_id = await _post_scenario(await _make_user(), monkeypatch, _never_runs)
    _simulate_process_kill(job_id)
    assert job_id in _ENVELOPES

    recovered = await _app._recover_orphaned_jobs()

    assert job_id in recovered
    row = await get_job_by_id(job_id)
    assert row is not None and row["status"] == "failed"
    assert job_id not in _ENVELOPES


async def test_kill_with_no_prior_job_history_row_is_recovered():
    user_id = await _make_user()
    job = _job(_app.JobType.IMPACT_ANALYSIS)
    await _app._track_job(job, user_id)
    _simulate_process_kill(job.job_id)
    assert await get_job_by_id(job.job_id) is None

    await _app._recover_orphaned_jobs()

    row = await get_job_by_id(job.job_id)
    assert row is not None and row["status"] == "failed" and row["job_type"] == "impact_analysis"


async def test_recovery_never_overwrites_a_completed_job():
    user_id = await _make_user()
    job = _job()
    await _app._track_job(job, user_id)
    job.status = _app.JobStatus.COMPLETE
    await _database.upsert_job(job, user_id)  # mark_job_done is called here, but against real PG only
    _ENVELOPES[job.job_id] = {"job_type": "test_generation", "user_id": user_id, "params": {}}  # stale envelope

    await _app._recover_orphaned_jobs()

    assert (await get_job_by_id(job.job_id))["status"] == "complete"
    _app.JOB_STORE.pop(job.job_id, None)


# ── 3. failed envelope write ─────────────────────────────────────────────────

async def test_failed_envelope_write_falls_back_and_crash_is_still_recovered(monkeypatch, caplog):
    async def _failing(job_id, job_type, user_id, params):
        return False

    monkeypatch.setattr(_job_queue, "mark_job_running", _failing)
    user_id = await _make_user()
    job = _job(_app.JobType.IMPACT_ANALYSIS)
    with caplog.at_level(logging.ERROR):
        await _app._track_job(job, user_id)
    assert any("envelope row NOT written" in r.getMessage() for r in caplog.records)
    assert _app.JOB_STORE[job.job_id] is job

    row = await get_job_by_id(job.job_id)
    assert row is not None and row["status"] == "queued"
    assert json.loads(row["params_json"])[_database.ENVELOPE_FALLBACK_MARKER] is True

    _simulate_process_kill(job.job_id)
    recovered = await _app._recover_orphaned_jobs()
    assert job.job_id in recovered
    assert (await get_job_by_id(job.job_id))["status"] == "failed"


async def test_raising_envelope_write_is_caught_and_falls_back(monkeypatch, caplog):
    async def _raising(job_id, job_type, user_id, params):
        raise RuntimeError("boom")

    monkeypatch.setattr(_job_queue, "mark_job_running", _raising)
    user_id = await _make_user()
    job = _job()
    with caplog.at_level(logging.ERROR):
        await _app._track_job(job, user_id)  # must not raise into the route
    assert any("envelope write raised" in r.getMessage() for r in caplog.records)
    assert (await get_job_by_id(job.job_id))["status"] == "queued"
    _app.JOB_STORE.pop(job.job_id, None)


async def test_envelope_and_fallback_both_failing_is_logged_critical(monkeypatch, caplog):
    async def _failing(job_id, job_type, user_id, params):
        return False

    async def _fallback_failing(job, user_id):
        return False

    monkeypatch.setattr(_job_queue, "mark_job_running", _failing)
    monkeypatch.setattr(_database, "insert_job_history_recovery_marker", _fallback_failing)
    job = _job()
    with caplog.at_level(logging.CRITICAL):
        await _app._track_job(job, 1)
    assert any(r.levelno == logging.CRITICAL and "NO crash-recovery record" in r.getMessage()
               for r in caplog.records)
    assert any(e["level"] == "error" for e in job.log)
    _app.JOB_STORE.pop(job.job_id, None)


async def test_completed_fallback_job_is_not_failed_by_recovery(monkeypatch):
    async def _failing(job_id, job_type, user_id, params):
        return False

    monkeypatch.setattr(_job_queue, "mark_job_running", _failing)
    user_id = await _make_user()
    job = _job()
    await _app._track_job(job, user_id)
    job.status = _app.JobStatus.COMPLETE
    await _database.upsert_job(job, user_id)

    assert job.job_id not in await _app._recover_orphaned_jobs()
    assert (await get_job_by_id(job.job_id))["status"] == "complete"
    _app.JOB_STORE.pop(job.job_id, None)


# ── 4. OPS-006: catch-all for a pre-ADR-091 row with no marker at all ────────

async def test_pre_adr091_queued_row_with_no_marker_is_still_reclaimed():
    """Reproduces the exact OPS-006 gap: a job_history row stuck 'queued' with
    NO ENVELOPE_FALLBACK_MARKER and no durable envelope entry — exactly what a
    row written before ADR-091 existed looks like. Neither
    fail_marked_orphaned_job_history() nor the envelope reclaim path can see
    it; only the OPS-006 catch-all sweep does."""
    user_id = await _make_user()
    job_id = f"legacy-{uuid.uuid4().hex[:8]}"
    async with _database._repo.connection(_database.DatabaseDomain.JOBS) as conn:
        await conn.execute(
            "INSERT INTO job_history (job_id, user_id, job_type, status, progress, message, error, "
            "created_at, completed_at, params_json, stats_json) "
            "VALUES (?,?,?,?,0,'',NULL,?,NULL,?,'{}')",
            (job_id, user_id, "test_generation", "queued", 1.0, json.dumps({"module": "ERP"})),
        )
        await conn.commit()

    recovered = await _app._recover_orphaned_jobs()

    assert job_id in recovered
    row = await get_job_by_id(job_id)
    assert row is not None and row["status"] == "failed"


async def test_catch_all_does_not_double_count_a_row_the_marker_already_caught(monkeypatch):
    async def _failing(job_id, job_type, user_id, params):
        return False

    monkeypatch.setattr(_job_queue, "mark_job_running", _failing)
    user_id = await _make_user()
    job = _job(_app.JobType.IMPACT_ANALYSIS)
    await _app._track_job(job, user_id)   # writes the ENVELOPE_FALLBACK_MARKER row
    _simulate_process_kill(job.job_id)

    recovered = await _app._recover_orphaned_jobs()

    assert recovered.count(job.job_id) == 1
    assert (await get_job_by_id(job.job_id))["status"] == "failed"


async def test_a_terminal_row_is_never_touched_by_the_catch_all():
    user_id = await _make_user()
    job_id = f"legacy-done-{uuid.uuid4().hex[:8]}"
    async with _database._repo.connection(_database.DatabaseDomain.JOBS) as conn:
        await conn.execute(
            "INSERT INTO job_history (job_id, user_id, job_type, status, progress, message, error, "
            "created_at, completed_at, params_json, stats_json) "
            "VALUES (?,?,?,'complete',100,'done',NULL,?,?,'{}','{}')",
            (job_id, user_id, "test_generation", 1.0, 2.0),
        )
        await conn.commit()

    assert job_id not in await _app._recover_orphaned_jobs()
    assert (await get_job_by_id(job_id))["status"] == "complete"
