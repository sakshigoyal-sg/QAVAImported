"""PRIV-008 — core/user_deletion.py and scripts/delete_user.py. Isolated temp
DB AND isolated KB directory (same pattern as tests/test_data_retention.py's
KB-purge tests) — never touches data/portal.db, a real Postgres, or the
real knowledge_base/ folder. delete_user() deletes project-scoped KB entries
via KnowledgeBase.delete_entry(), which reads core.knowledge_base's module-
level KB_DIR/SUBDIR_* globals directly, so those must be redirected too —
monkeypatching DB_PATH alone is not enough (a fresh temp DB's first project
gets SQLite id=1, which can collide with real committed KB entries tagged
project_id=1, as a real review found happened in an earlier pass)."""
import importlib.util
import time
from pathlib import Path

import pytest

import core.database as _database
import core.knowledge_base as _kb_module
import core.settings as _settings
from core.database import (
    add_project_member,
    create_chat_session,
    create_project,
    create_user_with_role,
    init_db,
    save_chat_message,
    upsert_job,
)
from core.user_deletion import UserDeletionError, delete_user

pytestmark = pytest.mark.anyio

_SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "delete_user.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("delete_user_script", _SCRIPT_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_user_deletion_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")

    kb_dir = tmp_path / "knowledge_base"
    monkeypatch.setattr(_kb_module, "KB_DIR", kb_dir)
    monkeypatch.setattr(_kb_module, "SUBDIR_TG", kb_dir / "test_generation")
    monkeypatch.setattr(_kb_module, "SUBDIR_IA", kb_dir / "impact_analysis")
    monkeypatch.setattr(_kb_module, "SUBDIR_VA", kb_dir / "video_analysis")
    monkeypatch.setattr(_kb_module, "SUBDIR_TR", kb_dir / "training")

    await init_db()
    yield


class _FakeJob:
    def __init__(self, job_id):
        self.job_id = job_id
        self.job_type = "test_generation"
        self.status = "complete"
        self.progress = 100
        self.message = "done"
        self.error = None
        self.created_at = time.time()
        self.completed_at = time.time()
        self.params = {}
        self.stats = {}
        self.output_excel_path = None
        self.output_json_path = None
        self.output_word_path = None
        self.output_pdf_path = None


async def test_dry_run_reports_counts_without_deleting():
    user = await create_user_with_role("alice@example.com", "Alice", "x", role="analyst")
    await upsert_job(_FakeJob("job-1"), user["id"])
    session = await create_chat_session(user["id"], None, title="t")
    await save_chat_message(session["id"], "user", "hi")
    await create_project(user["id"], "Solo Project", "Acme", [])

    report = await delete_user(user["id"], dry_run=True)
    assert report["status"] == "dry_run"
    assert report["counts"]["job_history"] == 1
    assert report["counts"]["copilot_chat_sessions"] == 1
    assert len(report["projects_deleted"]) == 1

    # Nothing actually removed
    from core.database import get_user_by_id, get_history_for_user
    assert await get_user_by_id(user["id"]) is not None
    assert len(await get_history_for_user(user["id"])) == 1


async def test_execute_deletes_user_and_solo_project_and_revokes_sessions():
    user = await create_user_with_role("bob@example.com", "Bob", "x", role="analyst")
    await upsert_job(_FakeJob("job-2"), user["id"])
    proj = await create_project(user["id"], "Bob's Solo", "Acme", [])

    report = await delete_user(user["id"], dry_run=False)
    assert report["status"] == "deleted"
    assert report["sessions_revoked"] is True
    assert report["projects_deleted"] == [{"id": proj["id"], "name": "Bob's Solo"}]

    from core.database import get_user_by_id, get_history_for_user, get_project
    assert await get_user_by_id(user["id"]) is None
    assert await get_history_for_user(user["id"]) == []
    assert await get_project(proj["id"], user["id"]) is None

    from core import auth_store
    # revoke_all_user_tokens was called — a token issued before 'now' must be rejected
    reason = await auth_store.token_rejection_reason(None, None, user["id"], issued_at=time.time() - 10)
    assert reason is not None


async def test_project_with_other_members_blocks_without_reassign():
    owner = await create_user_with_role("owner@example.com", "Owner", "x", role="analyst")
    member = await create_user_with_role("member@example.com", "Member", "x", role="analyst")
    proj = await create_project(owner["id"], "Shared Project", "Acme", [])
    await add_project_member(proj["id"], member["id"], role="analyst")

    report = await delete_user(owner["id"], dry_run=False)
    assert report["status"] == "blocked"
    assert "Shared Project" in report["message"]

    from core.database import get_user_by_id
    assert await get_user_by_id(owner["id"]) is not None  # nothing changed


async def test_project_with_other_members_reassigned_when_given():
    owner = await create_user_with_role("owner2@example.com", "Owner2", "x", role="analyst")
    member = await create_user_with_role("member2@example.com", "Member2", "x", role="analyst")
    new_owner = await create_user_with_role("newowner@example.com", "NewOwner", "x", role="analyst")
    proj = await create_project(owner["id"], "Shared Project 2", "Acme", [])
    await add_project_member(proj["id"], member["id"], role="analyst")

    report = await delete_user(owner["id"], dry_run=False, reassign_to=new_owner["id"])
    assert report["status"] == "deleted"
    assert report["projects_reassigned"] == [{"id": proj["id"], "name": "Shared Project 2"}]

    from core.database import get_project_for_user, get_user_by_id
    assert await get_user_by_id(owner["id"]) is None
    still_there = await get_project_for_user(proj["id"], {"id": new_owner["id"], "role": "analyst"})
    assert still_there is not None
    assert still_there["user_id"] == new_owner["id"]


async def test_unknown_user_id_raises():
    with pytest.raises(UserDeletionError):
        await delete_user(999999, dry_run=True)


async def test_reassign_to_unknown_user_raises():
    owner = await create_user_with_role("owner3@example.com", "Owner3", "x", role="analyst")
    with pytest.raises(UserDeletionError):
        await delete_user(owner["id"], dry_run=True, reassign_to=999999)


async def test_cli_dry_run_by_default(capsys):
    import asyncio
    mod = _load_script()
    await create_user_with_role("clideluser@example.com", "CLI Del", "x", role="analyst")
    rc = await asyncio.to_thread(mod.main, ["clideluser@example.com"])
    assert rc == 0
    out = capsys.readouterr().out
    assert '"dry_run": true' in out

    from core.database import get_user_by_email
    assert await get_user_by_email("clideluser@example.com") is not None


async def test_cli_execute_deletes():
    import asyncio
    mod = _load_script()
    await create_user_with_role("clideluser2@example.com", "CLI Del2", "x", role="analyst")
    rc = await asyncio.to_thread(mod.main, ["clideluser2@example.com", "--execute"])
    assert rc == 0

    from core.database import get_user_by_email
    assert await get_user_by_email("clideluser2@example.com") is None


async def test_cli_blocked_exit_code_nonzero():
    import asyncio
    mod = _load_script()
    owner = await create_user_with_role("cliowner@example.com", "CLI Owner", "x", role="analyst")
    member = await create_user_with_role("climember@example.com", "CLI Member", "x", role="analyst")
    proj = await create_project(owner["id"], "CLI Shared", "Acme", [])
    await add_project_member(proj["id"], member["id"], role="analyst")

    rc = await asyncio.to_thread(mod.main, ["cliowner@example.com", "--execute"])
    assert rc == 1
