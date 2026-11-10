"""
Wave 1 / Packet 1.5 (ADR-056) — proves the actual orphan-recovery path
app.py's startup hook runs, end to end: a job whose process died mid-
execution (nothing but a 'running' row in the durable envelope, no
job_history row at all — the literal scenario this packet's exit-proof
describes) gets a job_history row with status='failed' and a clear reason,
instead of silently vanishing from /history.

Does NOT touch the live running app.py process or restart anything —
calls the exact same functions (core.job_queue.reclaim_orphaned_jobs +
core.database.insert_orphaned_job_history) app.py's lifespan startup hook
calls, against this test's own synthetic job (no real background task was
ever running for it).

Same isolation pattern: skipped by default, only runs with
RUN_LIVE_POSTGRES_TESTS=true and ENABLE_DURABLE_JOB_QUEUE=true against a
reachable PostgreSQL instance (for the envelope) and the local SQLite
data/portal.db (for job_history) — same DB the running app actually uses,
so cleans up its own row at teardown.

Run explicitly with:
    RUN_LIVE_POSTGRES_TESTS=true ENABLE_DURABLE_JOB_QUEUE=true \\
    POSTGRES_USER=oracle POSTGRES_PASSWORD=oracledev POSTGRES_DB=portal_test \\
    POSTGRES_HOST=localhost POSTGRES_PORT=5432 \\
    .venv/bin/python3 -m pytest tests/live/test_job_orphan_recovery.py -v
"""
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

asyncpg = pytest.importorskip("asyncpg")

from core.job_queue import mark_job_running, reclaim_orphaned_jobs  # noqa: E402
import core.database as db  # noqa: E402

_LIVE_ENABLED = os.environ.get("RUN_LIVE_POSTGRES_TESTS", "false").lower() in ("1", "true", "yes")
_QUEUE_ENABLED = os.environ.get("ENABLE_DURABLE_JOB_QUEUE", "false").lower() in ("1", "true", "yes")

# Refuse to touch the live app's database: IDENTITY (users/organizations/
# copilot_projects) lives in POSTGRES_DB=portal, and an unset POSTGRES_DB falls
# back to 'portal' in core/*'s DSN builders. A hard crash mid-test there could
# leave rows in real tables. Use the dedicated portal_test database instead.
_NOT_LIVE_APP_DB = pytest.mark.skipif(
    os.environ.get("POSTGRES_DB", "portal").strip().lower() == "portal",
    reason="Refusing to run live PostgreSQL tests against POSTGRES_DB=portal (the live app's "
           "database, also the default when unset). Set POSTGRES_DB=portal_test — create it once "
           "with: docker compose exec postgres createdb -U oracle portal_test",
)

pytestmark = [
    pytest.mark.skipif(
        not (_LIVE_ENABLED and _QUEUE_ENABLED),
        reason="Live orphan-recovery test requires RUN_LIVE_POSTGRES_TESTS=true, "
               "ENABLE_DURABLE_JOB_QUEUE=true, and a reachable POSTGRES_* instance.",
    ),
    _NOT_LIVE_APP_DB,
]


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def cleanup_job_history():
    created_job_ids = []
    yield created_job_ids
    async with db._repo.connection(db.DatabaseDomain.JOBS) as conn:
        for jid in created_job_ids:
            await conn.execute("DELETE FROM job_history WHERE job_id=?", (jid,))
        await conn.commit()


@pytest.mark.anyio
async def test_orphaned_job_gets_marked_failed_in_history(cleanup_job_history):
    created_job_ids = cleanup_job_history
    job_id = f"pytest-orphan-{uuid.uuid4().hex[:8]}"
    created_job_ids.append(job_id)

    # Simulate a job creation whose process died before it ever reached a
    # terminal state (no upsert_job() call ever happened for it) — the exact
    # gap this packet closes. job_history has zero rows for it at this point.
    assert await db.get_job_by_id(job_id) is None
    await mark_job_running(job_id, "test_generation", 99, {"module": "HCM", "doc_type": "AUTO"})

    # This is exactly what app.py's lifespan startup hook does.
    orphaned = await reclaim_orphaned_jobs()
    matches = [o for o in orphaned if o["job_id"] == job_id]
    assert len(matches) == 1
    for o in matches:
        await db.insert_orphaned_job_history(
            job_id=o["job_id"], user_id=o["user_id"], job_type=o["job_type"],
            params=o["params"], error_message="Interrupted by server restart",
        )

    row = await db.get_job_by_id(job_id)
    assert row is not None
    assert row["status"] == "failed"

    import json
    assert json.loads(row["params_json"]) == {"module": "HCM", "doc_type": "AUTO"}


@pytest.mark.anyio
async def test_insert_orphaned_job_history_does_not_overwrite_real_completion(cleanup_job_history):
    """If a real job_history row already exists for a job_id (a legitimate
    completion), insert_orphaned_job_history must never clobber it — its ON
    CONFLICT DO UPDATE only applies to a non-terminal row (ADR-091). Guards
    against a pathological race where a job completes in the same window the
    startup scan runs."""
    created_job_ids = cleanup_job_history
    job_id = f"pytest-orphan-{uuid.uuid4().hex[:8]}"
    created_job_ids.append(job_id)

    class _FakeJob:
        pass
    fake = _FakeJob()
    fake.job_id = job_id
    fake.job_type = "test_generation"
    fake.status = "complete"
    fake.progress = 100
    fake.message = "Done"
    fake.error = None
    fake.created_at = 0.0
    fake.output_excel_path = None
    fake.output_json_path = None
    fake.output_word_path = None
    fake.output_pdf_path = None
    fake.stats = {}
    fake.params = {}
    fake.project_id = None

    await db.upsert_job(fake, 99)
    await db.insert_orphaned_job_history(job_id, 99, "test_generation", {}, "Interrupted by server restart")

    row = await db.get_job_by_id(job_id)
    assert row["status"] == "complete"  # unchanged — the real completion wins


@pytest.mark.anyio
async def test_kill_between_track_job_and_run_is_recovered_end_to_end(monkeypatch, tmp_path):
    """ADR-091, against real PostgreSQL: app.py::_track_job writes the envelope
    (awaited), the process "dies" before the job body runs (JOB_STORE wiped,
    body never scheduled), and app.py::_recover_orphaned_jobs — the function
    lifespan startup calls — turns it into a 'failed' job_history row.
    job_history goes to an isolated temp SQLite DB, not data/portal.db."""
    import app as _app
    from core.auth import hash_password
    from core.settings import settings

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "live_orphan_recovery_portal.db")
    monkeypatch.setitem(settings.database_backend_map, "identity", "sqlite")
    monkeypatch.setattr(settings, "enable_durable_job_queue", True)
    await db.init_db()
    s = uuid.uuid4().hex[:8]
    user = await db.create_user_with_role(f"live-orphan-{s}@test.local", f"live-orphan-{s}",
                                          hash_password("test-password-not-real"), "analyst")

    job = _app.Job(job_id=f"pytest-orphan-e2e-{s}", job_type=_app.JobType.IMPACT_ANALYSIS,
                   params={"module": "SCM"})
    await _app._track_job(job, user["id"])
    assert not any(e["level"] in ("warning", "error") for e in job.log), job.log  # real envelope written
    _app.JOB_STORE.pop(job.job_id, None)  # the kill

    recovered = await _app._recover_orphaned_jobs()

    assert job.job_id in recovered
    row = await db.get_job_by_id(job.job_id)
    assert row is not None and row["status"] == "failed"
    assert job.job_id not in [o["job_id"] for o in await reclaim_orphaned_jobs()]  # envelope row consumed
