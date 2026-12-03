#!/usr/bin/env python3
"""
PRIV-008 — delete (erase) one user's data. Dry run unless --execute.

    .venv/bin/python3 scripts/delete_user.py someone@example.com
    .venv/bin/python3 scripts/delete_user.py someone@example.com --execute
    .venv/bin/python3 scripts/delete_user.py someone@example.com --execute --reassign-to admin@example.com

A project the user owns that has other members blocks the deletion with a
clear message unless --reassign-to is given, in which case ownership of
those projects transfers and only the user's own data is removed.

See core/user_deletion.py for exactly what is deleted/anonymised and what
cannot be (audit_log, append-only by design).
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


async def _run(email: str, execute: bool, reassign_to_email: str) -> dict:
    import core.database as _db
    from core.user_deletion import delete_user, UserDeletionError

    user = await _db.get_user_by_email(email)
    if not user:
        raise SystemExit(f"no user with email={email!r}")

    reassign_to = None
    if reassign_to_email:
        target = await _db.get_user_by_email(reassign_to_email)
        if not target:
            raise SystemExit(f"--reassign-to user {reassign_to_email!r} does not exist")
        reassign_to = target["id"]

    try:
        return await delete_user(user["id"], dry_run=not execute, reassign_to=reassign_to)
    except UserDeletionError as exc:
        raise SystemExit(str(exc)) from exc


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("email", help="The account to delete")
    parser.add_argument("--execute", action="store_true", help="Actually delete (default: dry run / count only)")
    parser.add_argument("--reassign-to", default="", help="Email of a user to transfer owned, "
                                                           "multi-member projects to")
    args = parser.parse_args(argv)

    report = asyncio.run(_run(args.email, args.execute, args.reassign_to))
    print(json.dumps(report, indent=2, default=str, sort_keys=True))
    if report.get("status") == "blocked":
        print(f"\nBLOCKED: {report.get('message')}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
