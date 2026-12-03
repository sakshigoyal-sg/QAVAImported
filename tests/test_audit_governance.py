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
              resource_id="res-1", metadata={"email": "a@b.com", "module": "Finance"})

    entries = await get_audit_log(user_id=42)
    assert len(entries) == 1
    assert entries[0]["event"] == "login"
    assert entries[0]["metadata"]["module"] == "Finance"
    # PRIV-022: a raw email is never stored in the append-only log; with an
    # account id present the id is the actor reference and nothing else is kept.
    assert "email" not in entries[0]["metadata"]
    assert "a@b.com" not in entries[0]["metadata_json"]


async def test_audit_log_pseudonymises_email_when_no_account_id(_temp_db):
    """PRIV-022: no account id (unknown address) -> keyed pseudonym, stable per
    address, and an email-shaped resource_id is replaced too."""
    from core.pseudonym import email_pseudonym
    await init_db()
    audit_log(AuditEvent.LOGIN_FAILED, metadata={"email": "Typo@Example.com ", "detail": "bad credentials"})
    audit_log(AuditEvent.EVENT_LEAD_CAPTURED, resource_id="lead@example.com")

    rows = await get_audit_log()
    raw = " ".join(r["metadata_json"] + r["resource_id"] for r in rows).lower()
    assert "@" not in raw
    failed = [r for r in rows if r["event"] == "login_failed"][0]
    assert failed["metadata"]["email_hmac"] == email_pseudonym("typo@example.com")
    assert len(failed["metadata"]["email_hmac"]) == 16
    lead = [r for r in rows if r["event"] == "event_lead_captured"][0]
    assert lead["resource_id"] == "email_hmac:" + email_pseudonym("lead@example.com")


async def test_email_pseudonym_is_keyed(monkeypatch):
    import hashlib
    from core import pseudonym
    monkeypatch.setenv("AUDIT_PSEUDONYM_KEY", "key-one")
    one = pseudonym.email_pseudonym("a@b.com")
    monkeypatch.setenv("AUDIT_PSEUDONYM_KEY", "key-two")
    two = pseudonym.email_pseudonym("a@b.com")
    assert one != two
    assert one != hashlib.sha256(b"a@b.com").hexdigest()[:16]
    assert pseudonym.email_pseudonym("") == ""
    assert pseudonym.actor_ref(7, "a@b.com") == "user:7"
    assert pseudonym.actor_ref(0, "a@b.com") == "email_hmac:" + two


async def test_attach_actor_emails_resolves_at_read_time(_temp_db, monkeypatch):
    """PRIV-022: GET /api/audit stays useful - the id is resolved to an email
    when the log is read, only for accounts the viewer may see."""
    import core.settings as _settings
    from core.audit import attach_actor_emails
    from core.database import create_user_with_role, ensure_organization
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await init_db()
    org_a = await ensure_organization("Org A")
    org_b = await ensure_organization("Org B")
    alice = await create_user_with_role("alice@a.example", "alice", "x", "org_admin", org_id=org_a)
    bob = await create_user_with_role("bob@b.example", "bob", "x", "analyst", org_id=org_b)
    root = await create_user_with_role("root@a.example", "root", "x", "super_admin", org_id=org_a)
    audit_log(AuditEvent.LOGIN, user_id=alice["id"])
    audit_log(AuditEvent.LOGIN, user_id=bob["id"])
    audit_log(AuditEvent.LOGIN, user_id=987654)  # account no longer exists

    def by_uid(rows):
        return {r["user_id"]: r["actor_email"] for r in rows}

    seen_by_root = by_uid(await attach_actor_emails(await get_audit_log(), {**root, "role": "super_admin"}))
    assert seen_by_root[alice["id"]] == "alice@a.example"
    assert seen_by_root[bob["id"]] == "bob@b.example"
    assert seen_by_root[987654] is None

    seen_by_alice = by_uid(await attach_actor_emails(await get_audit_log(), {**alice, "role": "org_admin"}))
    assert seen_by_alice[alice["id"]] == "alice@a.example"
    assert seen_by_alice[bob["id"]] is None   # another organisation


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
