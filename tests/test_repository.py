"""
Wave 1 / Packet 1.1 (ADR-039/049) — core/repository.py unit coverage.

Distinct from what tests/test_webhook_security.py and
tests/test_project_isolation.py already prove: those exercise the
connection-factory indirectly (via core.database functions) and confirm
late-binding survived the refactor. This file tests core/repository.py's
own contract directly — the router's domain resolution, the fail-fast
backend validation, and the seam-audit invariant that no raw connection
call remains anywhere in core/database.py outside this module.
"""
from pathlib import Path

import pytest

import core.database as _database
import core.settings as _settings_module
from core.repository import DatabaseDomain, SQLiteConnectionProvider, router
from core.settings import settings

REPO_ROOT = Path(__file__).parent.parent


@pytest.fixture(autouse=True)
def _temp_db(monkeypatch, tmp_path):
    """Isolated DB, same pattern as tests/test_webhook_security.py — never
    the real data/portal.db."""
    db_path = tmp_path / "test_repository_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(settings.database_backend_map, "identity", "sqlite")
    yield db_path


# ── Late-binding ──────────────────────────────────────────────────────────────

@pytest.mark.anyio
async def test_connection_honors_monkeypatched_db_path(_temp_db):
    """The async path must resolve DB_PATH fresh at call time, not at import
    or construction time — this is what keeps every existing test's
    monkeypatch.setattr(core.database, "DB_PATH", ...) working unchanged."""
    provider = SQLiteConnectionProvider()
    async with provider.connection() as conn:
        await conn.execute("CREATE TABLE t (x INTEGER)")
        await conn.commit()
    assert _temp_db.exists(), "connection must have opened the monkeypatched temp path, not data/portal.db"


def test_connection_sync_honors_monkeypatched_db_path(_temp_db):
    provider = SQLiteConnectionProvider()
    conn = provider.connection_sync()
    try:
        conn.execute("CREATE TABLE t (x INTEGER)")
        conn.commit()
    finally:
        conn.close()
    assert _temp_db.exists(), "sync connection must have opened the monkeypatched temp path, not data/portal.db"


@pytest.mark.anyio
async def test_router_connection_also_honors_monkeypatched_db_path(_temp_db):
    """End-to-end: the router (what core/database.py actually calls), not
    just the provider directly."""
    async with router.connection(DatabaseDomain.IDENTITY) as conn:
        await conn.execute("CREATE TABLE t (x INTEGER)")
        await conn.commit()
    assert _temp_db.exists()


# ── Domain routing ────────────────────────────────────────────────────────────

@pytest.mark.anyio
@pytest.mark.parametrize("domain", list(DatabaseDomain))
async def test_router_resolves_every_domain_to_sqlite_by_default(domain, _temp_db):
    async with router.connection(domain) as conn:
        cur = await conn.execute("SELECT 1")
        row = await cur.fetchone()
        assert row[0] == 1


def test_router_raises_notimplemented_for_unconfigured_backend(monkeypatch, _temp_db):
    """Proves the domain-aware seam actually dispatches per domain — a
    single global flag (the design this packet's reviewed-and-rejected first
    draft used) couldn't express 'this one domain doesn't have a real
    backend', only 'the whole file does or doesn't'."""
    monkeypatch.setitem(settings.database_backend_map, "identity", "postgres")
    with pytest.raises(NotImplementedError):
        router.connection_sync(DatabaseDomain.IDENTITY)
    # Unaffected domains still resolve normally — proves the override is
    # scoped to the one domain, not global (the whole point of routing by
    # domain instead of one global settings.database_backend flag).
    conn = router.connection_sync(DatabaseDomain.JOBS)
    conn.close()


# ── Settings validation (fail fast, not on first query) ───────────────────────

def test_database_backend_map_rejects_unrecognized_value(monkeypatch):
    monkeypatch.setenv("DATABASE_BACKEND_JOBS", "mysql")
    with pytest.raises(ValueError, match="Unrecognized DATABASE_BACKEND"):
        _settings_module._load_database_backend_map()


def test_database_backend_map_normalizes_case_and_whitespace(monkeypatch):
    monkeypatch.setenv("DATABASE_BACKEND_JOBS", "  SQLite  ")
    m = _settings_module._load_database_backend_map()
    assert m["jobs"] == "sqlite"


# ── Seam audit — the enforced invariant ───────────────────────────────────────

def test_no_raw_connections_remain_in_database_module():
    """core/database.py must contain zero raw aiosqlite/sqlite3 connection
    calls after Packet 1.1 — every one routes through core/repository.py.
    This is a regression guard: it fails the build if a future edit
    reintroduces a direct connect() call instead of going through the
    router, silently reopening the exact gap this packet closed."""
    src = (REPO_ROOT / "core" / "database.py").read_text()
    assert "aiosqlite.connect(" not in src, (
        "core/database.py must not call aiosqlite.connect() directly — "
        "route through core.repository.router.connection(DatabaseDomain.X) instead"
    )
    assert "sqlite3.connect(" not in src, (
        "core/database.py must not call sqlite3.connect() directly — "
        "route through core.repository.router.connection_sync(DatabaseDomain.X) instead"
    )


def test_repository_module_is_where_real_connections_live():
    """Sanity check for the seam-audit test above: core/repository.py
    itself DOES call the real connect functions (that's its job) — proves
    the previous test isn't passing by accident (e.g. a typo'd assertion)."""
    src = (REPO_ROOT / "core" / "repository.py").read_text()
    assert "aiosqlite.connect(" in src
    assert "sqlite3.connect(" in src
