"""
PRIV-008 — user deletion / anonymisation across the Postgres/SQLite boundary.

``users`` (and ``copilot_projects``, ``organizations``) live on Postgres in
this environment (``DATABASE_BACKEND_IDENTITY=postgres``); everything else —
``job_history``, ``copilot_chat_sessions``/``_messages``, ``project_members``,
``telemetry_events``, ``login_lockouts``, Automation Studio tables, KB JSON
files, ChromaDB — lives in SQLite or on disk. Declared ``ON DELETE CASCADE``
foreign keys never fire across that boundary, and in fact never fire even
within SQLite through this codebase's own connections (``core/repository.py``
opens plain ``aiosqlite.connect()``/``sqlite3.connect()`` calls with no
``PRAGMA foreign_keys=ON`` — see the identical observation in
``core/database.py``'s own schema comments around line 832). So every table
below is cleaned up explicitly, in Python, rather than relying on any
declared FK.

``delete_user(user_id, dry_run=True)`` is dry-run by default: it reports
per-table counts and does not write anything unless called with
``dry_run=False``. There is deliberately no HTTP route — this runs from
``scripts/delete_user.py``, an operator action.

Order of operations (only when ``dry_run=False``):
  1. Revoke every session for this user (``core.auth_store.revoke_all_user_tokens``) —
     first, so a deletion in progress can't be outrun by a still-valid token.
  2. Classify projects the user owns: a project with no OTHER member is
     deleted outright (its client documents + files, its project-scoped,
     non-global KB entries via ``KnowledgeBase.delete_entry`` — which already
     cascades to the knowledge graph — and its ``client_{project_id}``
     ChromaDB collection, then the project row itself). A project WITH other
     members is reassigned to ``reassign_to`` if given, otherwise the whole
     deletion is refused up front (nothing is changed) with a clear message
     naming the blocking projects.
  3. Per-user rows: ``project_members`` (their membership in projects they
     don't own), ``job_history``, ``copilot_chat_sessions`` (+ their
     ``copilot_chat_messages``), ``telemetry_events``, ``login_lockouts``
     (keyed by email).
  4. The ``users`` row itself (Postgres/IDENTITY), last.

``audit_log`` rows are never touched here — its ``BEFORE UPDATE``/``BEFORE
DELETE`` triggers make that unconditionally impossible (not just gated,
for UPDATE), by design (ADR-061). Rows written since PRIV-022 already carry
only the account id, never the email, so once the account itself is gone a
surviving row is no longer personally identifying beyond an id that no
longer resolves to anyone (the same outcome `core.audit.attach_actor_emails`
already handles for a deleted account — it returns ``actor_email: None``).
A legacy row written before PRIV-022 that still carries the raw email cannot
be edited; the report below counts those separately so an operator can see
exactly what, if anything, still needs a legal decision (PRIV-022's own
"is this a DSAR question" note).
"""
from __future__ import annotations

import logging
import time
from typing import Optional

logger = logging.getLogger(__name__)


class UserDeletionError(RuntimeError):
    pass


async def _project_other_members(conn, project_id: int, owner_id: int) -> list:
    async with conn.execute(
        "SELECT user_id FROM project_members WHERE project_id=? AND user_id!=?",
        (project_id, owner_id),
    ) as cur:
        return [r[0] for r in await cur.fetchall()]


async def delete_user(user_id: int, *, dry_run: bool = True, reassign_to: Optional[int] = None) -> dict:
    """See module docstring. Returns a report dict; never raises for a normal
    "nothing to do" / "blocked" outcome — only for a genuinely bad call
    (unknown user_id, reassign_to pointing at the same user, reassign_to
    unknown)."""
    import aiosqlite
    from core import database as _db
    from core.repository import DatabaseDomain, router as _repo

    user = await _db.get_user_by_id(user_id)
    if not user:
        raise UserDeletionError(f"no user with id={user_id}")
    if reassign_to is not None:
        if reassign_to == user_id:
            raise UserDeletionError("reassign_to must be a different user")
        if not await _db.get_user_by_id(reassign_to):
            raise UserDeletionError(f"reassign_to user id={reassign_to} does not exist")

    report: dict = {
        "dry_run": dry_run, "user_id": user_id, "email": user["email"],
        "status": "pending", "sessions_revoked": False,
        "projects_deleted": [], "projects_reassigned": [], "projects_blocking": [],
        "counts": {}, "audit_log_references": 0, "audit_log_legacy_with_email": 0,
    }

    # ── classify owned projects ──────────────────────────────────────────
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT id, name FROM copilot_projects WHERE user_id=?", (user_id,)
        ) as cur:
            owned = [dict(r) for r in await cur.fetchall()]
        for proj in owned:
            others = await _project_other_members(conn, proj["id"], user_id)
            if others:
                if reassign_to is not None:
                    report["projects_reassigned"].append({"id": proj["id"], "name": proj["name"]})
                else:
                    report["projects_blocking"].append({"id": proj["id"], "name": proj["name"],
                                                         "other_member_count": len(others)})
            else:
                report["projects_deleted"].append({"id": proj["id"], "name": proj["name"]})

    if report["projects_blocking"] and reassign_to is None:
        names = ", ".join(f"{p['name']} (id={p['id']})" for p in report["projects_blocking"])
        report["status"] = "blocked"
        report["message"] = (
            f"{user['email']} owns project(s) with other members: {names}. "
            "Pass reassign_to=<user_id> (scripts/delete_user.py --reassign-to <email>) "
            "to transfer ownership, or remove the other members first."
        )
        return report

    # ── audit_log references (read-only; these rows are never modified) ──
    email_lower = user["email"].strip().lower()
    async with _repo.connection(DatabaseDomain.GOVERNANCE) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("SELECT COUNT(*) AS n FROM audit_log WHERE user_id=?", (user_id,)) as cur:
            report["audit_log_references"] = (await cur.fetchone())["n"]
        async with conn.execute(
            "SELECT COUNT(*) AS n FROM audit_log WHERE lower(resource_id)=? OR lower(metadata_json) LIKE ?",
            (email_lower, f'%"{email_lower}"%'),
        ) as cur:
            report["audit_log_legacy_with_email"] = (await cur.fetchone())["n"]

    # ── dry-run counts for everything else ───────────────────────────────
    counts = report["counts"]
    async with _repo.connection(DatabaseDomain.JOBS) as conn:
        async with conn.execute("SELECT COUNT(*) FROM job_history WHERE user_id=?", (user_id,)) as cur:
            counts["job_history"] = (await cur.fetchone())[0]
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT id FROM copilot_chat_sessions WHERE user_id=?", (user_id,)
        ) as cur:
            session_ids = [r["id"] for r in await cur.fetchall()]
        counts["copilot_chat_sessions"] = len(session_ids)
        msg_count = 0
        for sid in session_ids:
            async with conn.execute(
                "SELECT COUNT(*) FROM copilot_chat_messages WHERE session_id=?", (sid,)
            ) as cur:
                msg_count += (await cur.fetchone())[0]
        counts["copilot_chat_messages"] = msg_count
        async with conn.execute("SELECT COUNT(*) FROM telemetry_events WHERE user_id=?", (user_id,)) as cur:
            counts["telemetry_events"] = (await cur.fetchone())[0]
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        async with conn.execute("SELECT COUNT(*) FROM project_members WHERE user_id=?", (user_id,)) as cur:
            counts["project_members"] = (await cur.fetchone())[0]
    counts["login_lockouts"] = await _count_login_lockouts(email_lower)

    kb_entries = _deleted_project_kb_entries(report["projects_deleted"])
    counts["kb_entries_in_deleted_projects"] = len(kb_entries)

    if dry_run:
        report["status"] = "dry_run"
        return report

    # ── apply ─────────────────────────────────────────────────────────────
    from core import auth_store as _auth_store
    await _auth_store.revoke_all_user_tokens(user_id)
    report["sessions_revoked"] = True

    if report["projects_reassigned"]:
        async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
            for proj in report["projects_reassigned"]:
                await conn.execute(
                    "UPDATE copilot_projects SET user_id=? WHERE id=?", (reassign_to, proj["id"])
                )
            await conn.commit()

    for proj in report["projects_deleted"]:
        await _delete_project_fully(proj["id"])

    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        await conn.execute("DELETE FROM project_members WHERE user_id=?", (user_id,))
        await conn.commit()
    async with _repo.connection(DatabaseDomain.JOBS) as conn:
        await conn.execute("DELETE FROM job_history WHERE user_id=?", (user_id,))
        await conn.commit()
    async with _repo.connection(DatabaseDomain.KNOWLEDGE) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT id FROM copilot_chat_sessions WHERE user_id=?", (user_id,)
        ) as cur:
            session_ids = [r["id"] for r in await cur.fetchall()]
        for sid in session_ids:
            await conn.execute("DELETE FROM copilot_chat_messages WHERE session_id=?", (sid,))
        await conn.execute("DELETE FROM copilot_chat_sessions WHERE user_id=?", (user_id,))
        await conn.execute("DELETE FROM telemetry_events WHERE user_id=?", (user_id,))
        await conn.commit()
    await _delete_login_lockout(email_lower)

    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        await conn.execute("DELETE FROM users WHERE id=?", (user_id,))
        await conn.commit()

    report["status"] = "deleted"
    logger.info("[user_deletion] deleted user id=%s (%d project(s) removed, %d reassigned)",
                user_id, len(report["projects_deleted"]), len(report["projects_reassigned"]))
    return report


async def _count_login_lockouts(email_lower: str) -> int:
    from core.repository import DatabaseDomain, router as _repo
    try:
        async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
            if not await _table_exists(conn, "login_lockouts"):
                return 0
            async with conn.execute(
                "SELECT COUNT(*) FROM login_lockouts WHERE email=?", (email_lower,)
            ) as cur:
                return (await cur.fetchone())[0]
    except Exception:
        return 0


async def _delete_login_lockout(email_lower: str) -> None:
    from core.repository import DatabaseDomain, router as _repo
    try:
        async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
            if not await _table_exists(conn, "login_lockouts"):
                return
            await conn.execute("DELETE FROM login_lockouts WHERE email=?", (email_lower,))
            await conn.commit()
    except Exception as exc:
        logger.warning("[user_deletion] could not clear login_lockouts for this user: %s", exc)


async def _table_exists(conn, table: str) -> bool:
    async with conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ) as cur:
        return (await cur.fetchone()) is not None


def _deleted_project_kb_entries(projects_deleted: list) -> list:
    """KB entries scoped (non-globally) to one of the projects being deleted.
    Read-only here — actual deletion happens in _delete_project_fully."""
    if not projects_deleted:
        return []
    from core.knowledge_base import KnowledgeBase
    project_ids = {str(p["id"]) for p in projects_deleted}
    kb = KnowledgeBase()
    matches = []
    for entry_type in ("test_generation", "impact_analysis", "video_analysis", "training"):
        for entry in kb.iter_entries(entry_type, scope_project_ids=None):
            if entry.get("scope_level") in ("global", "infobeans"):
                continue
            if str(entry.get("project_id") or "") in project_ids:
                matches.append(entry.get("kb_id"))
    return matches


async def _delete_project_fully(project_id: int) -> None:
    """Remove one solo-owned project being deleted: its client documents (row
    + file), its project-scoped KB entries (via delete_entry, so the KG/
    semantic-index cascade runs), its ChromaDB client collection, then the
    project row itself."""
    from pathlib import Path
    from core.knowledge_base import KnowledgeBase
    from core.repository import DatabaseDomain, router as _repo
    import aiosqlite

    kb = KnowledgeBase()
    for kb_id in _deleted_project_kb_entries([{"id": project_id}]):
        try:
            kb.delete_entry(kb_id)
        except Exception as exc:
            logger.warning("[user_deletion] could not delete KB entry %s: %s", kb_id, exc)

    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT file_path FROM copilot_client_documents WHERE project_id=?", (project_id,)
        ) as cur:
            file_paths = [r["file_path"] for r in await cur.fetchall()]
        await conn.execute("DELETE FROM copilot_client_documents WHERE project_id=?", (project_id,))
        await conn.commit()
    for fp in file_paths:
        if fp:
            try:
                Path(fp).unlink(missing_ok=True)
            except OSError:
                pass

    try:
        from core.copilot.vector_store import COLLECTION_CLIENT, _get_chroma
        _get_chroma().delete_collection(COLLECTION_CLIENT.format(project_id=project_id))
    except Exception as exc:
        logger.info("[user_deletion] no client ChromaDB collection to delete for project %s (%s)",
                    project_id, exc)

    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        await conn.execute("DELETE FROM copilot_projects WHERE id=?", (project_id,))
        await conn.commit()
