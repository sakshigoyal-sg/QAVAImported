"""
Wave 2 / Packet 2.4 (ADR-061) — proves core/audit.py no longer opens direct
sqlite3/aiosqlite connections (routes through core/repository.py's
RepositoryRouter, GOVERNANCE domain instead), and that audit_log rows are
enforced append-only at the database level (a direct UPDATE/DELETE against
the table is rejected, not just discouraged by convention).

Isolated temp SQLite DB, same pattern as tests/test_webhook_security.py.
"""
import sqlite3
import time

import pytest

import core.database as _database
from core.audit import AuditEvent, audit_log, get_audit_log
from core.database import init_db

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _temp_db(monkeypatch, tmp_path):
    db_path = tmp_path / "test_audit_governance_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    yield db_path


async def test_no_direct_sqlite_connections_remain_in_audit_module():
    """Checks actual code lines only — the module docstring legitimately
    mentions the old sqlite3.connect()/aiosqlite.connect() calls in prose,
    describing what Packet 2.4 removed, which isn't a live call site."""
    import ast
    import inspect
    import core.audit as audit_module
    source = inspect.getsource(audit_module)
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            call_str = ast.dump(node.func)
            assert not ("sqlite3" in call_str and "connect" in call_str), \
                f"found a live sqlite3.connect(...) call at line {node.lineno}"
            assert not ("aiosqlite" in call_str and "connect" in call_str), \
                f"found a live aiosqlite.connect(...) call at line {node.lineno}"


async def test_audit_log_write_then_read_round_trips(_temp_db):
    await init_db()
    audit_log(AuditEvent.LOGIN, user_id=42, project_id="proj-1",
              resource_id="res-1", metadata={"email": "a@b.com"})

    entries = await get_audit_log(user_id=42)
    assert len(entries) == 1
    assert entries[0]["event"] == "login"
    assert entries[0]["metadata"]["email"] == "a@b.com"


async def test_audit_log_filters_by_project_id(_temp_db):
    await init_db()
    audit_log(AuditEvent.KB_CREATE, user_id=1, project_id="proj-a")
    audit_log(AuditEvent.KB_CREATE, user_id=1, project_id="proj-b")

    entries = await get_audit_log(project_id="proj-a")
    assert len(entries) == 1
    assert entries[0]["project_id"] == "proj-a"


async def test_audit_log_rows_are_append_only_reject_update(_temp_db):
    """Direct SQL against the table (bypassing this module entirely) must
    still be rejected — the trigger, not application discipline, is what
    guarantees this."""
    await init_db()
    audit_log(AuditEvent.LOGIN, user_id=1)

    conn = sqlite3.connect(str(_temp_db))
    try:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("UPDATE audit_log SET event='tampered' WHERE user_id=1")
    finally:
        conn.close()


async def test_audit_log_rows_are_append_only_reject_delete(_temp_db):
    await init_db()
    audit_log(AuditEvent.LOGIN, user_id=1)

    conn = sqlite3.connect(str(_temp_db))
    try:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("DELETE FROM audit_log WHERE user_id=1")
    finally:
        conn.close()


async def test_audit_log_never_raises_on_write_failure(_temp_db, monkeypatch):
    """Never-raises contract: if the underlying connection fails, audit_log
    logs a warning and returns — it must not propagate into the caller's
    route/job path."""
    await init_db()

    def _boom(*args, **kwargs):
        raise RuntimeError("simulated connection failure")

    import core.audit as audit_module
    monkeypatch.setattr(audit_module._repo, "connection_sync", _boom)
    audit_log(AuditEvent.LOGIN, user_id=1)  # must not raise
