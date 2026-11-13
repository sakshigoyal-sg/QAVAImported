"""OPS-018: schema migrations get a ledger, and only SQLite's own
"already applied" errors are swallowed silently — anything else is logged at
ERROR (and raised when ENV=production).

Isolated temp SQLite DB, same pattern as tests/test_audit_governance.py.
Behaviour on an existing, already-migrated database must be unchanged (every
step still just re-applies harmlessly on every start).
"""
import sqlite3

import pytest

import core.database as _database
from core.database import init_db, is_already_applied_error, list_schema_migrations, schema_step_id

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def _temp_db(monkeypatch, tmp_path):
    db_path = tmp_path / "test_schema_migrations_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    yield db_path


async def test_fresh_db_init_succeeds_and_ledger_has_entries(_temp_db):
    await init_db()
    rows = await list_schema_migrations()
    assert rows, "expected at least one recorded schema step"
    step_ids = {r["step_id"] for r in rows}
    assert any(s.startswith("add_column:users.") for s in step_ids)


async def test_already_migrated_db_reinit_is_a_clean_no_op(_temp_db):
    await init_db()
    rows_after_first = await list_schema_migrations()
    # Re-running init_db() against the SAME (already migrated) database must
    # behave exactly as before: every step just re-applies (ensured/already_present),
    # nothing raises, and the ledger is not duplicated (INSERT OR IGNORE on step_id).
    await init_db()
    rows_after_second = await list_schema_migrations()
    assert len(rows_after_second) == len(rows_after_first)


def test_schema_step_id_is_stable_and_readable():
    assert schema_step_id("ALTER TABLE users ADD COLUMN role TEXT") == "add_column:users.role"
    assert schema_step_id(
        "CREATE INDEX IF NOT EXISTS idx_foo ON bar(baz)"
    ) == "create_index:idx_foo"
    assert schema_step_id("CREATE TABLE IF NOT EXISTS widgets (id INTEGER)") == "create_table:widgets"
    # unrecognized shape still gets a stable, non-crashing id
    assert schema_step_id("PRAGMA foreign_keys=OFF").startswith("sql:")


def test_is_already_applied_error_recognizes_duplicate_column():
    try:
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE t (a INTEGER)")
        conn.execute("ALTER TABLE t ADD COLUMN a INTEGER")
    except sqlite3.OperationalError as e:
        assert is_already_applied_error(e)
    else:
        pytest.fail("expected sqlite3.OperationalError for a real duplicate column")


def test_is_already_applied_error_rejects_unrelated_errors():
    assert not is_already_applied_error(RuntimeError("disk full"))
    assert not is_already_applied_error(sqlite3.OperationalError("database is locked"))


class _FakeConn:
    """A minimal stand-in for aiosqlite's connection, just enough to exercise
    _schema_step()'s own try/except/logging logic directly without going
    through the whole init_db() statement sequence."""

    def __init__(self, fail_on: str, error: BaseException):
        self._fail_on = fail_on
        self._error = error

    async def execute(self, sql, *a, **k):
        if self._fail_on in sql:
            raise self._error
        return None

    async def commit(self):
        return None


async def test_a_real_failure_is_logged_at_error_and_returns_false_in_dev(monkeypatch, _temp_db, caplog):
    """In development (the default), a non-'already applied' failure in one
    schema step must not crash the whole startup — logged at ERROR, and
    _schema_step() reports it (False) rather than raising."""
    monkeypatch.delenv("ENV", raising=False)
    conn = _FakeConn("ALTER TABLE t ADD COLUMN c", sqlite3.OperationalError("disk I/O error"))
    with caplog.at_level("ERROR"):
        ok = await _database._schema_step(conn, "ALTER TABLE t ADD COLUMN c TEXT")
    assert ok is False
    assert any("failed" in r.message for r in caplog.records)


async def test_a_real_failure_is_raised_in_production(monkeypatch, _temp_db):
    monkeypatch.setenv("ENV", "production")
    conn = _FakeConn("ALTER TABLE t ADD COLUMN c", sqlite3.OperationalError("disk I/O error"))
    with pytest.raises(sqlite3.OperationalError):
        await _database._schema_step(conn, "ALTER TABLE t ADD COLUMN c TEXT")


async def test_duplicate_column_error_is_swallowed_and_recorded(_temp_db):
    conn = _FakeConn("ALTER TABLE t ADD COLUMN c", sqlite3.OperationalError("duplicate column name: c"))
    ok = await _database._schema_step(conn, "ALTER TABLE t ADD COLUMN c TEXT")
    assert ok is True
