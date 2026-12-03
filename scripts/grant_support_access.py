#!/usr/bin/env python3
"""
Time-bound support access to a customer's project (G2-4).

Decision (2026-11-23): support access is a time-boxed project_members grant —
a privileged user grants a support engineer a role on a specific project for
N hours, and it is auto-revoked (core.database.sweep_expired_project_members,
run every cleanup cycle from app.py's cleanup_old_jobs loop) once it expires.
No new UI/route — same posture as scripts/unlock_account.py and
scripts/access_review_report.py: an operational action a person runs, backed
by functions core/database.py already exposes (add_project_member's
``expires_at``, remove_project_member, list_project_members).

    .venv/bin/python3 scripts/grant_support_access.py grant <project_id> <email> [--hours 24] [--role analyst]
    .venv/bin/python3 scripts/grant_support_access.py revoke <project_id> <email>
    .venv/bin/python3 scripts/grant_support_access.py list <project_id>

Every grant/revoke is already audited (AuditEvent.PROJECT_MEMBER_ADDED/REMOVED,
core/database.py), visible via GET /api/audit same as any other membership change.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from core import database as db  # noqa: E402


def _fmt(ts) -> str:
    if not ts:
        return "never"
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


async def _grant(project_id: int, email: str, hours: float, role: str) -> int:
    user = await db.get_user_by_email(email)
    if not user:
        print(f"No user with email {email}")
        return 1
    expires_at = time.time() + hours * 3600
    row = await db.add_project_member(project_id, user["id"], role=role, expires_at=expires_at)
    print(f"Granted {email} '{role}' on project {project_id}, expires {_fmt(row['expires_at'])}.")
    return 0


async def _revoke(project_id: int, email: str) -> int:
    user = await db.get_user_by_email(email)
    if not user:
        print(f"No user with email {email}")
        return 1
    removed = await db.remove_project_member(project_id, user["id"])
    print("Revoked." if removed else "No grant found for that user on that project.")
    return 0 if removed else 1


async def _list(project_id: int) -> int:
    members = await db.list_project_members(project_id)
    if not members:
        print("No explicit members on this project.")
        return 0
    now = time.time()
    for m in members:
        exp = m.get("expires_at")
        status = "permanent" if not exp else ("EXPIRED" if exp <= now else f"expires {_fmt(exp)}")
        print(f"  user_id={m['user_id']:<6} role={m['role']:<14} {status}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("grant")
    g.add_argument("project_id", type=int)
    g.add_argument("email")
    g.add_argument("--hours", type=float, default=24)
    g.add_argument("--role", default="analyst", choices=db.PROJECT_MEMBER_ROLES)

    r = sub.add_parser("revoke")
    r.add_argument("project_id", type=int)
    r.add_argument("email")

    l = sub.add_parser("list")
    l.add_argument("project_id", type=int)

    args = ap.parse_args(argv)
    if args.cmd == "grant":
        return asyncio.run(_grant(args.project_id, args.email, args.hours, args.role))
    if args.cmd == "revoke":
        return asyncio.run(_revoke(args.project_id, args.email))
    return asyncio.run(_list(args.project_id))


if __name__ == "__main__":
    sys.exit(main())
