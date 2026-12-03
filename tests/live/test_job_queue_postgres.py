"""
Wave 1 / Packet 1.5 (ADR-056) — core/job_queue.py's durable job envelope,
exercised directly against a real local PostgreSQL instance.

Proves the primitive (mark_job_running / mark_job_done / reclaim_orphaned_jobs)
before test_job_orphan_recovery.py proves the app.py-level caller — same
"prove the primitive, then prove the caller" pattern as every other
tests/live/*_postgres.py module this Wave.

Same isolation pattern: skipped by default, only runs with
RUN_LIVE_POSTGRES_TESTS=true against a reachable PostgreSQL instance, AND
with ENABLE_DURABLE_JOB_QUEUE=true (core/job_queue.py's functions are no-ops
otherwise, per its own best-effort design).

Run explicitly with:
    RUN_LIVE_POSTGRES_TESTS=true ENABLE_DURABLE_JOB_QUEUE=true \\
    POSTGRES_USER=oracle POSTGRES_PASSWORD=oracledev POSTGRES_DB=portal_test \\
    POSTGRES_HOST=localhost POSTGRES_PORT=5432 \\
    .venv/bin/python3 -m pytest tests/live/test_job_queue_postgres.py -v
"""
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

asyncpg = pytest.importorskip("asyncpg")

from core.job_queue import mark_job_running, mark_job_done, reclaim_orphaned_jobs  # noqa: E402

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
        reason="Live job-queue tests require RUN_LIVE_POSTGRES_TESTS=true, "
               "ENABLE_DURABLE_JOB_QUEUE=true, and a reachable POSTGRES_* instance.",
    ),
    _NOT_LIVE_APP_DB,
]


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def _fetch_jobs_row(job_id: str):
    import asyncpg as _asyncpg
    from core.job_queue import _dsn
    conn = await _asyncpg.connect(dsn=_dsn())
    try:
        return await conn.fetchrow("SELECT * FROM jobs WHERE job_id = $1", job_id)
    finally:
        await conn.close()


@pytest.mark.anyio
async def test_mark_job_running_writes_a_row():
    job_id = f"pytest-jq-{uuid.uuid4().hex[:8]}"
    await mark_job_running(job_id, "test_generation", 42, {"module": "ERP"})
    try:
        row = await _fetch_jobs_row(job_id)
        assert row is not None
        assert row["status"] == "running"
        assert row["job_type"] == "test_generation"
    finally:
        await mark_job_done(job_id)


@pytest.mark.anyio
async def test_mark_job_done_removes_the_row():
    job_id = f"pytest-jq-{uuid.uuid4().hex[:8]}"
    await mark_job_running(job_id, "test_generation", 42, {})
    await mark_job_done(job_id)
    row = await _fetch_jobs_row(job_id)
    assert row is None


@pytest.mark.anyio
async def test_reclaim_orphaned_jobs_finds_and_removes_running_rows():
    job_id = f"pytest-jq-{uuid.uuid4().hex[:8]}"
    await mark_job_running(job_id, "impact_analysis", 7, {"module": "SCM"})
    try:
        orphaned = await reclaim_orphaned_jobs()
        matches = [o for o in orphaned if o["job_id"] == job_id]
        assert len(matches) == 1
        assert matches[0]["job_type"] == "impact_analysis"
        assert matches[0]["user_id"] == 7
        assert matches[0]["params"] == {"module": "SCM"}
        # reclaim deletes the row — confirm it's actually gone
        row = await _fetch_jobs_row(job_id)
        assert row is None
    finally:
        await mark_job_done(job_id)  # no-op if already reclaimed — safety net


@pytest.mark.anyio
async def test_mark_job_running_is_idempotent_on_conflict():
    """ON CONFLICT (job_id) DO NOTHING — a duplicate mark_job_running() call
    for the same job_id (shouldn't happen, but must not raise) is a no-op,
    not an error."""
    job_id = f"pytest-jq-{uuid.uuid4().hex[:8]}"
    await mark_job_running(job_id, "test_generation", 1, {})
    await mark_job_running(job_id, "test_generation", 1, {})  # must not raise
    try:
        row = await _fetch_jobs_row(job_id)
        assert row is not None
    finally:
        await mark_job_done(job_id)
