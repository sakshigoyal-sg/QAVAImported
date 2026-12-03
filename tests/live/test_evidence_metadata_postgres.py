"""
Wave 1 / Packet 1.6 (ADR-042 metadata half) — append-only enforcement proof.

Same isolation pattern as tests/live/test_fusion_execution.py and
tests/live/test_durable_jobs_postgres.py: skipped by default, only runs
against a real reachable PostgreSQL instance with RUN_LIVE_POSTGRES_TESTS=true.

Run explicitly with:
    RUN_LIVE_POSTGRES_TESTS=true POSTGRES_USER=oracle POSTGRES_PASSWORD=oracledev \\
    POSTGRES_DB=portal_test POSTGRES_HOST=localhost POSTGRES_PORT=5432 \\
    .venv/bin/python3 -m pytest tests/live/test_evidence_metadata_postgres.py -v
"""
import os
import sys
import time
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

asyncpg = pytest.importorskip("asyncpg")

from core.evidence_metadata import ensure_schema  # noqa: E402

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
        reason="Live PostgreSQL evidence-metadata tests require RUN_LIVE_POSTGRES_TESTS=true "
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
        p = await asyncpg.create_pool(dsn=_dsn(), min_size=1, max_size=2)
    except Exception as e:
        pytest.skip(f"PostgreSQL not reachable at {_dsn()!r}: {e}")
        return
    await ensure_schema(p)
    yield p
    async with p.acquire() as conn:
        # Cleanup uses a session-local trigger bypass, not app-path DELETE —
        # exercising the *real* delete-blocked path is exactly what the
        # tests below assert, so cleanup can't go through it either.
        await conn.execute("ALTER TABLE evidence_metadata DISABLE TRIGGER evidence_metadata_no_delete")
        await conn.execute("DELETE FROM evidence_metadata WHERE evidence_id LIKE 'test-%'")
        await conn.execute("ALTER TABLE evidence_metadata ENABLE TRIGGER evidence_metadata_no_delete")
    await p.close()


async def _insert_row(pool, evidence_id: str) -> None:
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO evidence_metadata "
            "(evidence_id, content_hash, path_or_uri, related_entity_type, related_entity_id, created_at) "
            "VALUES ($1, $2, $3, 'execution_step', 'step-1', $4)",
            evidence_id, "sha256:deadbeef", "/outputs/evidence/x.png", time.time(),
        )


@pytest.mark.anyio
async def test_insert_succeeds(pool):
    evidence_id = f"test-{uuid.uuid4()}"
    await _insert_row(pool, evidence_id)
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM evidence_metadata WHERE evidence_id = $1", evidence_id)
    assert row is not None
    assert row["content_hash"] == "sha256:deadbeef"


@pytest.mark.anyio
async def test_update_on_existing_row_is_rejected(pool):
    evidence_id = f"test-{uuid.uuid4()}"
    await _insert_row(pool, evidence_id)

    with pytest.raises(asyncpg.exceptions.RaiseError, match="append-only"):
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE evidence_metadata SET content_hash = 'tampered' WHERE evidence_id = $1",
                evidence_id,
            )

    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT content_hash FROM evidence_metadata WHERE evidence_id = $1", evidence_id)
    assert row["content_hash"] == "sha256:deadbeef", "row must be unchanged after the rejected UPDATE"


@pytest.mark.anyio
async def test_delete_on_existing_row_is_rejected(pool):
    evidence_id = f"test-{uuid.uuid4()}"
    await _insert_row(pool, evidence_id)

    with pytest.raises(asyncpg.exceptions.RaiseError, match="append-only"):
        async with pool.acquire() as conn:
            await conn.execute("DELETE FROM evidence_metadata WHERE evidence_id = $1", evidence_id)

    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT id FROM evidence_metadata WHERE evidence_id = $1", evidence_id)
    assert row is not None, "row must still exist after the rejected DELETE"
