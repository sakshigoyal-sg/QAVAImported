"""G2-3: quarterly access review report (scripts/access_review_report.py).

Isolated temp SQLite DB — never data/portal.db. Mirrors tests/test_rotate_fernet_key_studio.py's
isolation fixture pattern.
"""
import importlib
import sys
import time
from pathlib import Path

import pytest

import core.database as _database
from core.repository import DatabaseDomain, router as _repo

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _isolated(monkeypatch, tmp_path):
    db_path = tmp_path / "isolated_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    from core.settings import settings
    monkeypatch.setitem(settings.database_backend_map, "identity", "sqlite")
    await _database.init_db()
    sys.modules.pop("access_review_report", None)
    mod = importlib.import_module("access_review_report")
    yield mod
    sys.modules.pop("access_review_report", None)


async def _seed(never_logged_in_days_ago=None):
    now = time.time()
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        await conn.execute(
            "INSERT INTO users (id, email, username, hashed_pw, role, created_at, last_login) "
            "VALUES (1,'owner@example.com','owner','x','super_admin',?,?)", (now, now))
        await conn.execute(
            "INSERT INTO users (id, email, username, hashed_pw, role, created_at, last_login) "
            "VALUES (2,'member@example.com','member','x','analyst',?,?)", (now, now))
        await conn.execute(
            "INSERT INTO users (id, email, username, hashed_pw, role, created_at, last_login) "
            "VALUES (3,'stale-admin@example.com','stale','x','org_admin',?,NULL)", (now,))
        await conn.execute(
            "INSERT INTO copilot_projects (id, user_id, name, client_name, status, created_at) "
            "VALUES (10,1,'Demo Project','Acme','active',?)", (now,))
        await conn.execute(
            "INSERT INTO project_members (project_id, user_id, role, joined_at) VALUES (10,2,'viewer',?)", (now,))
        await conn.commit()


async def test_privileged_users_are_listed_with_role_and_last_login(_isolated):
    mod = _isolated
    await _seed()
    report = await mod.build_report()
    privileged = {p["email"]: p["role"] for p in report["privileged_users"]}
    assert privileged == {"owner@example.com": "super_admin", "stale-admin@example.com": "org_admin"}
    assert "member@example.com" not in privileged


async def test_never_logged_in_accounts_are_flagged(_isolated):
    mod = _isolated
    await _seed()
    report = await mod.build_report()
    never = {u["email"] for u in report["users_never_logged_in"]}
    assert never == {"stale-admin@example.com"}


async def test_project_membership_is_grouped_with_owner_and_members(_isolated):
    mod = _isolated
    await _seed()
    report = await mod.build_report()
    assert len(report["projects"]) == 1
    p = report["projects"][0]
    assert p["name"] == "Demo Project" and p["owner_email"] == "owner@example.com"
    assert [m["email"] for m in p["explicit_members"]] == ["member@example.com"]
    assert p["explicit_members"][0]["role"] == "viewer"


async def test_report_runs_cleanly_with_no_data(_isolated):
    mod = _isolated
    report = await mod.build_report()
    assert report["total_users"] == 0
    assert report["privileged_users"] == []
    assert report["projects"] == []
