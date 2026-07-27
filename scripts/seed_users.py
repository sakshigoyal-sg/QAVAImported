#!/usr/bin/env python3
"""
DESTRUCTIVE one-time reset: wipe every account and recreate exactly the
fixed internal-user set defined in core/seed_accounts.py.

This is NOT how the 3 accounts normally get created — app.py's lifespan
calls ensure_core_accounts() (the same account list, non-destructively) on
every server startup, which is what makes them show up automatically on any
machine, including future cloud instances. Run THIS script only when you
explicitly want to wipe out every other account that has accumulated
(dev/test junk, accounts added by hand, etc.) and go back to exactly the 3.

Usage:
  PYTHONPATH=. .venv/bin/python3 scripts/seed_users.py
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

from core.database import DB_PATH, init_db
from core.seed_accounts import CORE_ACCOUNTS, ensure_core_accounts


async def main():
    await init_db()

    async with aiosqlite.connect(DB_PATH) as conn:
        before = await (await conn.execute("SELECT COUNT(*) FROM users")).fetchone()
        await conn.execute("DELETE FROM users")
        await conn.execute("DELETE FROM api_keys")
        await conn.commit()
    print(f"Wiped {before[0]} existing user account(s) and their saved API keys.")

    await ensure_core_accounts()
    for acct in CORE_ACCOUNTS:
        print(f"  ensured {acct['email']:<32} role={acct['role']}")

    print("\nDone. These are the only accounts that can now log in.")
    print("Public self-registration is disabled — see app.py::auth_register.")


if __name__ == "__main__":
    asyncio.run(main())
