#!/usr/bin/env python3
"""
Quarterly access review report (G2-3).

Decision (2026-11-23): periodic access review happens quarterly, reviewed by
Shailesh — matching the existing quarterly restore-drill cadence
(docs/operations/operational-readiness-assessment.md §3.4). No new UI; this
script is the review artifact: every user's account role plus every explicit
project membership, so a human can scan for anything that shouldn't still be
there (an ex-contractor, a role broader than the person's current work, a
membership nobody remembers granting).

Read-only. Does not revoke or change anything itself — core.database already
has add_project_member/remove_project_member/update_user_role for acting on
what this report turns up.

    .venv/bin/python3 scripts/access_review_report.py [--json]

Suggested cadence: run manually each quarter alongside the restore drill, or
add to a quarterly calendar reminder — this is a review a person reads, not
something to cron unattended.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

# Must load .env before importing core.database, or IDENTITY silently falls
# back to the stale SQLite copy (see scripts/rotate_fernet_key.py's own note).
load_dotenv(ROOT / ".env")

from core import database as db  # noqa: E402
from core.repository import DatabaseDomain, router as repo  # noqa: E402

_PRIVILEGED_ROLES = {"org_admin", "super_admin"}


def _days_since(ts) -> str:
    if not ts:
        return "never"
    return "%d days ago" % int((time.time() - float(ts)) / 86400)


async def _project_members_by_project() -> dict:
    async with repo.connection(DatabaseDomain.IDENTITY) as conn:
        rows = await (await conn.execute(
            "SELECT project_id, user_id, role, joined_at FROM project_members ORDER BY project_id, joined_at"
        )).fetchall()
    by_project: dict = {}
    for r in rows:
        by_project.setdefault(r[0], []).append({"user_id": r[1], "role": r[2], "joined_at": r[3]})
    return by_project


async def _projects() -> dict:
    async with repo.connection(DatabaseDomain.IDENTITY) as conn:
        rows = await (await conn.execute(
            "SELECT id, name, client_name, user_id, status FROM copilot_projects ORDER BY id"
        )).fetchall()
    return {r[0]: {"name": r[1], "client_name": r[2], "owner_id": r[3], "status": r[4]} for r in rows}


async def build_report() -> dict:
    users = await db.get_all_users()
    users_by_id = {u["id"]: u for u in users}
    projects = await _projects()
    members = await _project_members_by_project()

    privileged = [
        {"id": u["id"], "email": u["email"], "role": u["role"], "last_login": _days_since(u.get("last_login"))}
        for u in users if u.get("role") in _PRIVILEGED_ROLES
    ]
    never_logged_in = [
        {"id": u["id"], "email": u["email"], "role": u["role"], "created_at": _days_since(u.get("created_at"))}
        for u in users if not u.get("last_login")
    ]
    project_rows = []
    for pid, meta in projects.items():
        owner = users_by_id.get(meta["owner_id"], {})
        explicit = [
            {"email": users_by_id.get(m["user_id"], {}).get("email", f"user#{m['user_id']} (deleted)"),
             "role": m["role"], "joined": _days_since(m["joined_at"])}
            for m in members.get(pid, [])
        ]
        project_rows.append({
            "project_id": pid, "name": meta["name"], "client_name": meta["client_name"],
            "status": meta["status"], "owner_email": owner.get("email", f"user#{meta['owner_id']} (deleted)"),
            "explicit_members": explicit,
        })

    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "total_users": len(users),
        "privileged_users": privileged,
        "users_never_logged_in": never_logged_in,
        "projects": project_rows,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    report = asyncio.run(build_report())

    if args.json:
        print(json.dumps(report, indent=2, default=str))
        return 0

    print("Access review — generated %s" % report["generated_at"])
    print("Total users: %d\n" % report["total_users"])
    print("Privileged accounts (org_admin / super_admin) — review each is still warranted:")
    for p in report["privileged_users"]:
        print("  %-30s role=%-12s last login: %s" % (p["email"], p["role"], p["last_login"]))
    if not report["privileged_users"]:
        print("  (none)")
    print("\nAccounts that have never logged in — review whether still needed:")
    for u in report["users_never_logged_in"]:
        print("  %-30s role=%-12s created: %s" % (u["email"], u["role"], u["created_at"]))
    if not report["users_never_logged_in"]:
        print("  (none)")
    print("\nProjects and their explicit membership:")
    for p in report["projects"]:
        print("  [%s] %s (%s) — owner: %s" % (p["project_id"], p["name"], p["status"], p["owner_email"]))
        for m in p["explicit_members"]:
            print("      member: %-30s role=%-10s joined: %s" % (m["email"], m["role"], m["joined"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
