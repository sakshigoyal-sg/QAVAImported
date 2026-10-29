#!/usr/bin/env python3
"""
Clear a sign-in lockout before its 24 hours are up (core/auth_store.py).

    .venv/bin/python3 scripts/unlock_account.py demo1@infobeans.com
    .venv/bin/python3 scripts/unlock_account.py --list
"""
import argparse
import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

from core import auth_store  # noqa: E402
from core.repository import DatabaseDomain, router as repo  # noqa: E402


async def main(args) -> int:
    if args.list:
        async with repo.connection(DatabaseDomain.SYSTEM) as conn:
            await auth_store._ensure_tables(conn)
            rows = await (await conn.execute(
                "SELECT email, failed_count, locked_until FROM login_lockouts ORDER BY email")).fetchall()
        now = time.time()
        for email, failed, until in rows:
            state = f"LOCKED until {time.strftime('%Y-%m-%d %H:%M', time.localtime(until))}" if until > now else "not locked"
            print(f"{email}: {failed} failed, {state}")
        if not rows:
            print("No failed sign-ins recorded.")
        return 0
    if not args.email:
        print("Give an email, or --list.")
        return 2
    await auth_store.clear_failed_logins(args.email)
    print(f"Unlocked {args.email.strip().lower()}.")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("email", nargs="?")
    ap.add_argument("--list", action="store_true")
    sys.exit(asyncio.run(main(ap.parse_args())))
