#!/usr/bin/env python3
"""
PRIV-007 — data-subject export.

Read-only. Collects everything the platform holds about one person, keyed by
their email, into a single JSON file: user row (no password hash),
organisation, project memberships/ownership, job history, chat sessions and
messages, audit-log rows referencing them, event-booth leads with that email,
and Automation Studio records they created.

Usage:
    .venv/bin/python3 scripts/export_subject_data.py someone@example.com [--out dir]

Never touches data/portal.db directly for SQL — goes through the same
core/database.py functions and core/repository.py router every other caller
uses, so IDENTITY (Postgres in this environment) and the SQLite domains are
each read through their own backend. No cross-domain SQL JOIN is issued.

Known limitation (stated, not fixed here): customer documents inside
ChromaDB/KB JSON files are not indexed by person, so they are not part of
this export — see PRIV-007's row in the tracker.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


async def _collect(email: str) -> dict:
    import core.database as _db
    from core.repository import DatabaseDomain, router as _repo
    import aiosqlite

    email = (email or "").strip().lower()
    if not email or "@" not in email:
        raise SystemExit("a valid email address is required")

    user = await _db.get_user_by_email(email)  # includes hashed_pw — stripped below
    report: dict = {
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "requested_email": email,
        "user": None,
        "organization": None,
        "owned_projects": [],
        "project_memberships": [],
        "job_history": [],
        "chat_sessions": [],
        "audit_log": [],
        "event_leads": [],
        "studio_records": {},
    }

    if not user:
        report["note"] = "No user account found for this email."
        # Still worth checking for event leads / legacy audit rows by email
        report["event_leads"] = await _leads_for_email(_db, email)
        report["audit_log"] = await _audit_rows_for_email(_repo, email, user_id=None)
        return report

    user = dict(user)
    user.pop("hashed_pw", None)  # PRIV-007: never export the password hash
    report["user"] = user
    user_id = user["id"]

    if user.get("org_id"):
        async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
            conn.row_factory = aiosqlite.Row
            async with conn.execute("SELECT * FROM organizations WHERE id=?", (user["org_id"],)) as cur:
                row = await cur.fetchone()
                report["organization"] = dict(row) if row else None

    # Owned + member projects, via the same IDENTITY connection every other
    # caller in core/database.py uses for copilot_projects/project_members.
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM copilot_projects WHERE user_id=? ORDER BY created_at", (user_id,)
        ) as cur:
            report["owned_projects"] = [dict(r) for r in await cur.fetchall()]
        try:
            async with conn.execute(
                "SELECT pm.*, cp.name AS project_name FROM project_members pm "
                "JOIN copilot_projects cp ON cp.id = pm.project_id WHERE pm.user_id=?",
                (user_id,),
            ) as cur:
                report["project_memberships"] = [dict(r) for r in await cur.fetchall()]
        except Exception as exc:
            report["project_memberships_error"] = str(exc)

    report["job_history"] = await _db.get_history_for_user(user_id, limit=100000)

    chats = await _db.get_chat_sessions(user_id, limit=100000)
    for session in chats:
        session = dict(session)
        session["messages"] = await _db.get_chat_messages(session["id"], limit=100000)
        report["chat_sessions"].append(session)

    report["audit_log"] = await _audit_rows_for_email(_repo, email, user_id=user_id)
    report["event_leads"] = await _leads_for_email(_db, email)
    report["studio_records"] = await _studio_records_for_user(_repo, user_id)

    return report


async def _audit_rows_for_email(_repo, email: str, user_id: Optional[int]) -> list:
    """Rows identified by user_id (the normal case, post-PRIV-022), plus any
    legacy row still carrying the email in resource_id/metadata_json (written
    before that change — the audit log's append-only trigger means those were
    never rewritten)."""
    from core.repository import DatabaseDomain
    import aiosqlite
    clauses, params = [], []
    if user_id is not None:
        clauses.append("user_id = ?")
        params.append(user_id)
    clauses.append("lower(resource_id) = ?")
    params.append(email)
    clauses.append("lower(metadata_json) LIKE ?")
    params.append(f'%"{email}"%')
    where = " OR ".join(clauses)
    async with _repo.connection(DatabaseDomain.GOVERNANCE) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            f"SELECT * FROM audit_log WHERE {where} ORDER BY created_at", params
        ) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
    for r in rows:
        try:
            r["metadata"] = json.loads(r.get("metadata_json") or "{}")
        except Exception:
            r["metadata"] = {}
    return rows


async def _leads_for_email(_db, email: str) -> list:
    leads = await _db.get_event_leads()
    return [dict(lead) for lead in leads if str(lead.get("work_email", "")).strip().lower() == email]


_STUDIO_TABLES = {
    "environments":  ("studio_environments", "created_by"),
    "secrets":       ("studio_secrets", "created_by"),          # metadata only; value is encrypted and not read here
    "tests":         ("studio_tests", "created_by"),
    "test_versions": ("studio_test_versions", "created_by"),
    "objects":       ("studio_objects", "created_by"),
    "object_versions": ("studio_object_versions", "created_by"),
    "datasets":      ("studio_datasets", "created_by"),
    "suites":        ("studio_suites", "created_by"),
    "runs":          ("studio_runs", "requested_by"),
    "schedules":     ("studio_schedules", "created_by"),
    "sources":       ("studio_sources", "created_by"),
    "processes":     ("studio_processes", "created_by"),
    "discoveries":   ("studio_discoveries", "created_by"),
    "requirements":  ("studio_requirements", "created_by"),
    "test_designs":  ("studio_test_designs", "created_by"),
    "trace_links":   ("studio_trace_links", "created_by"),
}


async def _studio_records_for_user(_repo, user_id: int) -> dict:
    """Automation Studio records this user created, one key per table. A
    missing table (fresh DB, Studio schema not initialised) is skipped, not
    an error — this script must stay usable against any environment."""
    from core.repository import DatabaseDomain
    import aiosqlite
    out: dict = {}
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        for key, (table, column) in _STUDIO_TABLES.items():
            try:
                async with conn.execute(
                    f"SELECT * FROM {table} WHERE {column}=? ORDER BY id", (user_id,)
                ) as cur:
                    rows = [dict(r) for r in await cur.fetchall()]
            except Exception:
                continue  # table doesn't exist in this environment
            if table == "studio_secrets":
                for r in rows:
                    r.pop("value_encrypted", None)
                    r.pop("encrypted_value", None)
            if rows:
                out[key] = rows
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email", help="The data subject's email address")
    parser.add_argument("--out", default=".", help="Directory to write the export file into (default: cwd)")
    args = parser.parse_args(argv)

    report = asyncio.run(_collect(args.email))

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    safe_email = args.email.strip().lower().replace("@", "_at_").replace("/", "_")
    out_path = out_dir / f"subject_export_{safe_email}_{stamp}.json"
    out_path.write_text(json.dumps(report, indent=2, default=str, sort_keys=True))
    print(f"Wrote {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
