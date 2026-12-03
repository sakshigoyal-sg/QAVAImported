"""
Wave 1 / Packet 1.3 (ADR-040) — durable jobs table: atomic-claim proof.

Same isolation pattern as tests/live/test_fusion_execution.py: lives under
tests/live/, excluded from a default `pytest tests/` run, and every test is
skipped unless explicitly enabled + the real dependency (here, a reachable
PostgreSQL instance) is actually present. This is deliberate — Packet 1.3's
own exit proof requires *real* concurrent claims racing against a real
database's row-level locking, which is exactly the thing a mock can't prove
(see ADR-040's amendment: SQLite's UPDATE...WHERE isn't guaranteed to
serialize identically to PostgreSQL under real concurrent load, which is why
this table is PostgreSQL-only in the first place).

Run explicitly with:
    RUN_LIVE_POSTGRES_TESTS=true POSTGRES_USER=oracle POSTGRES_PASSWORD=oracledev \\
    POSTGRES_DB=portal_test POSTGRES_HOST=localhost POSTGRES_PORT=5432 \\
    .venv/bin/python3 -m pytest tests/live/test_durable_jobs_postgres.py -v
"""
import os
import sys
import time
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

asyncpg = pytest.importorskip("asyncpg")

from core.durable_jobs import CLAIM_SQL, RECLAIM_STALE_SQL, ensure_schema  # noqa: E402

_LIVE_ENABLED = os.environ.get("RUN_LIVE_POSTGRES_TESTS", "false").lower() in ("1", "true", "yes")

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
        not _LIVE_ENABLED,
        reason="Live PostgreSQL job-queue tests require RUN_LIVE_POSTGRES_TESTS=true "
               "and a reachable POSTGRES_* instance (see module docstring).",
    ),
    _NOT_LIVE_APP_DB,
]


def _dsn() -> str:
    return (
        f"postgresql://{os.environ.get('POSTGRES_USER', 'oracle')}:"
        f"{os.environ.get('POSTGRES_PASSWORD', 'oracledev')}@"
        f"{os.environ.get('POSTGRES_HOST', 'localhost')}:"
        f"{os.environ.get('POSTGRES_PORT', '5432')}/"
        f"{os.environ.get('POSTGRES_DB', 'portal_test')}"
    )


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def pool():
    try:
        p = await asyncpg.create_pool(dsn=_dsn(), min_size=2, max_size=4)
    except Exception as e:
        pytest.skip(f"PostgreSQL not reachable at {_dsn()!r}: {e}")
        return
    await ensure_schema(p)
    yield p
    async with p.acquire() as conn:
        await conn.execute("DELETE FROM jobs WHERE job_id LIKE 'test-%'")
    await p.close()


async def _insert_pending(pool, job_id: str, job_type: str = "test_generation") -> None:
    now = time.time()
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO jobs (job_id, job_type, status, checkpoint_json, payload_json, created_at, updated_at) "
            "VALUES ($1, $2, 'pending', '{}', '{}', $3, $3)",
            job_id, job_type, now,
        )


@pytest.mark.anyio
async def test_single_worker_can_claim_pending_job(pool):
    job_id = f"test-{uuid.uuid4()}"
    await _insert_pending(pool, job_id)

    async with pool.acquire() as conn:
        row = await conn.fetchrow(CLAIM_SQL, "worker-A", time.time(), job_id)

    assert row is not None
    assert row["job_id"] == job_id

    async with pool.acquire() as conn:
        status = await conn.fetchval("SELECT status FROM jobs WHERE job_id = $1", job_id)
    assert status == "running"


@pytest.mark.anyio
async def test_two_concurrent_workers_only_one_wins(pool):
    """The actual exit-proof case: two 'workers' race the same atomic claim
    UPDATE against the same pending row. Exactly one must get a row back."""
    job_id = f"test-{uuid.uuid4()}"
    await _insert_pending(pool, job_id)

    async def try_claim(worker_id: str):
        async with pool.acquire() as conn:
            return await conn.fetchrow(CLAIM_SQL, worker_id, time.time(), job_id)

    import asyncio
    result_a, result_b = await asyncio.gather(try_claim("worker-A"), try_claim("worker-B"))

    winners = [r for r in (result_a, result_b) if r is not None]
    assert len(winners) == 1, (
        f"expected exactly one winner, got {len(winners)} "
        f"(result_a={result_a}, result_b={result_b}) — double-claim means two "
        "workers would process the same job concurrently"
    )


@pytest.mark.anyio
async def test_stale_heartbeat_job_becomes_reclaimable(pool):
    """A 'running' job whose worker died (no heartbeat update) must be
    re-claimable, not stuck 'running' forever — this is what makes restart
    recovery possible (ADR-040's whole point)."""
    job_id = f"test-{uuid.uuid4()}"
    await _insert_pending(pool, job_id)

    async with pool.acquire() as conn:
        claimed = await conn.fetchrow(CLAIM_SQL, "worker-dead", time.time(), job_id)
    assert claimed is not None

    stale_cutoff = time.time() + 1  # anything with heartbeat before "now + 1s" counts as stale here
    async with pool.acquire() as conn:
        reclaimed_rows = await conn.fetch(RECLAIM_STALE_SQL, stale_cutoff)
    reclaimed_ids = {r["job_id"] for r in reclaimed_rows}
    assert job_id in reclaimed_ids

    async with pool.acquire() as conn:
        status, worker_id = await conn.fetchrow(
            "SELECT status, worker_id FROM jobs WHERE job_id = $1", job_id
        )
    assert status == "pending"
    assert worker_id is None

    # And now a fresh worker CAN claim it again — proves the reclaim is not
    # just a status flip but genuinely re-enters the claimable pool.
    async with pool.acquire() as conn:
        reclaim_row = await conn.fetchrow(CLAIM_SQL, "worker-B", time.time(), job_id)
    assert reclaim_row is not None
