"""
Wave 1 / Packet 1.4 (ADR-055) — core/repository.py's PostgresConnectionProvider
shim, exercised directly against a real local PostgreSQL instance.

This proves the shim itself (_translate_placeholders / _needs_returning_id /
_PGConn / _PGExecuteResult / _PGCursor) before test_identity_cutover_postgres.py
proves the actual core/database.py IDENTITY functions built on top of it —
same "prove the primitive, then prove the caller" pattern as Packet 1.3's
tests/live/test_durable_jobs_postgres.py and Packet 1.6's
tests/live/test_evidence_metadata_postgres.py.

Same isolation pattern as the other tests/live/*_postgres.py modules:
skipped by default, only runs with RUN_LIVE_POSTGRES_TESTS=true against a
reachable PostgreSQL instance.

Run explicitly with:
    RUN_LIVE_POSTGRES_TESTS=true POSTGRES_USER=oracle POSTGRES_PASSWORD=oracledev \\
    POSTGRES_DB=portal_test POSTGRES_HOST=localhost POSTGRES_PORT=5432 \\
    .venv/bin/python3 -m pytest tests/live/test_identity_postgres_shim.py -v
"""
import os
import sys
import time
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

asyncpg = pytest.importorskip("asyncpg")

from core.repository import PostgresConnectionProvider  # noqa: E402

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
        reason="Live PostgreSQL identity-shim tests require RUN_LIVE_POSTGRES_TESTS=true "
               "and a reachable POSTGRES_* instance (see module docstring).",
    ),
    _NOT_LIVE_APP_DB,
]


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def conn():
    provider = PostgresConnectionProvider()
    try:
        async with provider.connection() as c:
            yield c
    except Exception as e:  # pragma: no cover - environment guard
        pytest.skip(f"PostgreSQL not reachable: {e}")


@pytest.fixture
async def org_id(conn):
    """A throwaway organizations row this test file owns end-to-end,
    deleted at teardown so it never pollutes the identity data Packet 1.2's
    migration reconciled against."""
    name = f"pytest-shim-org-{uuid.uuid4().hex[:8]}"
    cur = await conn.execute(
        "INSERT INTO organizations (name, created_at) VALUES (?,?)", (name, time.time())
    )
    await conn.commit()
    oid = cur.lastrowid
    assert oid is not None
    yield oid
    await conn.execute("DELETE FROM organizations WHERE id=?", (oid,))
    await conn.commit()


@pytest.mark.anyio
async def test_insert_returns_lastrowid(org_id):
    """The core mechanism this whole packet depends on: a plain `?`-placeholder
    INSERT with no RETURNING clause still yields a working `.lastrowid`,
    exactly like aiosqlite — proven by org_id fixture succeeding at all."""
    assert isinstance(org_id, int)


@pytest.mark.anyio
async def test_select_fetchone_and_dict_conversion(conn, org_id):
    async with conn.execute("SELECT id, name FROM organizations WHERE id=?", (org_id,)) as cur:
        row = await cur.fetchone()
    assert row is not None
    d = dict(row)
    assert d["id"] == org_id
    assert d["name"].startswith("pytest-shim-org-")


@pytest.mark.anyio
async def test_select_fetchall(conn, org_id):
    async with conn.execute(
        "SELECT id FROM organizations WHERE id=? OR id=?", (org_id, org_id)
    ) as cur:
        rows = await cur.fetchall()
    assert len(rows) == 1
    assert rows[0]["id"] == org_id


@pytest.mark.anyio
async def test_await_without_context_manager(conn, org_id):
    """The other call pattern used across core/database.py's IDENTITY
    functions: `cur = await conn.execute(...)` (no `async with`)."""
    cur = await conn.execute("SELECT id FROM organizations WHERE id=?", (org_id,))
    row = await cur.fetchone()
    assert row["id"] == org_id


@pytest.mark.anyio
async def test_update_no_returning_needed(conn, org_id):
    new_name = f"pytest-shim-org-renamed-{uuid.uuid4().hex[:8]}"
    await conn.execute("UPDATE organizations SET name=? WHERE id=?", (new_name, org_id))
    await conn.commit()
    async with conn.execute("SELECT name FROM organizations WHERE id=?", (org_id,)) as cur:
        row = await cur.fetchone()
    assert row["name"] == new_name


@pytest.mark.anyio
async def test_upsert_on_conflict_do_update(conn):
    """The exact SQL shape core/database.py's upsert_platform_api_key() uses —
    ON CONFLICT ... DO UPDATE SET col = excluded.col (lowercase, SQLite
    style) must work unchanged against Postgres (case-insensitive
    unquoted identifiers)."""
    org_name = f"pytest-shim-upsert-{uuid.uuid4().hex[:8]}"
    await conn.execute(
        """
        INSERT INTO organizations (name, created_at) VALUES (?,?)
        ON CONFLICT(name) DO UPDATE SET created_at = excluded.created_at
        """,
        (org_name, 111.0),
    )
    await conn.commit()
    await conn.execute(
        """
        INSERT INTO organizations (name, created_at) VALUES (?,?)
        ON CONFLICT(name) DO UPDATE SET created_at = excluded.created_at
        """,
        (org_name, 222.0),
    )
    await conn.commit()
    async with conn.execute("SELECT created_at FROM organizations WHERE name=?", (org_name,)) as cur:
        row = await cur.fetchone()
    assert row["created_at"] == 222.0
    await conn.execute("DELETE FROM organizations WHERE name=?", (org_name,))
    await conn.commit()


@pytest.mark.anyio
async def test_row_factory_attribute_is_a_harmless_noop(conn):
    """core/database.py sets `conn.row_factory = aiosqlite.Row` on every
    IDENTITY call site — must not raise against the Postgres shim."""
    conn.row_factory = object()  # any value — must be accepted silently
    async with conn.execute("SELECT 1") as cur:
        row = await cur.fetchone()
    assert row[0] == 1
