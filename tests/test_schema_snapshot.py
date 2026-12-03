"""CR-03: init_db() is a runner over ordered schema steps (core/schema/).

This snapshot pins what a fresh database looks like after init_db(): every
row of sqlite_master (tables, indexes, triggers, with their SQL text, in
creation order) and the schema_migrations step ids / outcomes in the order they
were recorded. Moving steps between modules must leave it identical.

Regenerate deliberately (a real schema change) with:
    SCHEMA_SNAPSHOT_UPDATE=1 .venv/bin/python3 -m pytest tests/test_schema_snapshot.py
"""
import json
import os
import sqlite3
from pathlib import Path

import pytest

import core.database as _database
from core.database import init_db

pytestmark = pytest.mark.anyio

SNAPSHOT = Path(__file__).parent / "fixtures" / "init_db_schema_snapshot.json"


@pytest.fixture(autouse=True)
def _temp_db(monkeypatch, tmp_path):
    db_path = tmp_path / "schema_snapshot_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    yield db_path


def _take(db_path) -> dict:
    conn = sqlite3.connect(str(db_path))
    try:
        master = [list(r) for r in conn.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY rowid")]
        ledger = [list(r) for r in conn.execute(
            "SELECT step_id, checksum, outcome FROM schema_migrations ORDER BY rowid")]
    finally:
        conn.close()
    return {"sqlite_master": master, "schema_migrations": ledger}


async def test_fresh_init_db_matches_snapshot(_temp_db):
    await init_db()
    got = _take(_temp_db)
    if os.environ.get("SCHEMA_SNAPSHOT_UPDATE") == "1":
        SNAPSHOT.write_text(json.dumps(got, indent=1) + "\n")
    expected = json.loads(SNAPSHOT.read_text())
    assert [r[:3] for r in got["sqlite_master"]] == [r[:3] for r in expected["sqlite_master"]]
    assert got["sqlite_master"] == expected["sqlite_master"]
    assert got["schema_migrations"] == expected["schema_migrations"]


async def test_second_init_db_leaves_schema_and_ledger_unchanged(_temp_db):
    await init_db()
    first = _take(_temp_db)
    await init_db()
    assert _take(_temp_db) == first
