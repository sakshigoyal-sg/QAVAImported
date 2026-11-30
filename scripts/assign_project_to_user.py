#!/usr/bin/env python3
"""Move one project to another existing user (and that user's organisation).

Updates copilot_projects (IDENTITY domain: owner and organisation) and the job_history rows of
that project that belong to the previous owner (JOBS domain), so the new owner sees its history.
Test definitions, runs, knowledge-graph rows and presentation data are keyed by project id and
stay as they are. Dry run by default; --execute writes. The previous owner loses access unless
you also add them as a member (core.database.add_project_member).

    python3 scripts/assign_project_to_user.py --project-id 230 --email hcm@infobeans.com [--execute]
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")

import aiosqlite


from core.database import get_user_by_email
from core.repository import DatabaseDomain, router as _repo


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project-id", type=int, required=True)
    ap.add_argument("--email", required=True)
    ap.add_argument("--execute", action="store_true")
    a = ap.parse_args()

    user = await get_user_by_email(a.email)
    if not user:
        print(f"No user {a.email}. Create it first (set its password variable and start the app, or run ensure_core_accounts).")
        return 1
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute("SELECT id, name, user_id, org_id FROM copilot_projects WHERE id=?", (a.project_id,)) as cur:
            proj = await cur.fetchone()
    if not proj:
        print(f"No project {a.project_id}.")
        return 1
    proj = dict(proj)
    print(f"Project {proj['id']} {proj['name']!r}: owner {proj['user_id']} -> {user['id']}, org {proj['org_id']} -> {user.get('org_id')}")
    async with _repo.connection(DatabaseDomain.JOBS) as conn:
        async with conn.execute("SELECT COUNT(*) FROM job_history WHERE project_id=? AND user_id=?",
                                (a.project_id, proj["user_id"])) as cur:
            n_jobs = (await cur.fetchone())[0]
    print(f"job_history rows to reassign: {n_jobs}")
    if proj["user_id"] == user["id"]:
        print("Already owned by that user.")
        return 0
    if not a.execute:
        print("Dry run. Re-run with --execute to write.")
        return 0
    async with _repo.connection(DatabaseDomain.IDENTITY) as conn:
        await conn.execute("UPDATE copilot_projects SET user_id=?, org_id=? WHERE id=?",
                           (user["id"], user.get("org_id"), a.project_id))
        await conn.commit()
    async with _repo.connection(DatabaseDomain.JOBS) as conn:
        await conn.execute("UPDATE job_history SET user_id=? WHERE project_id=? AND user_id=?",
                           (user["id"], a.project_id, proj["user_id"]))
        await conn.commit()
    print("Done.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
