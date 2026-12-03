#!/usr/bin/env python3
"""
One-time cleanup (2026-11-05): per-user self-service LLM provider API keys are
retired — see CLAUDE.md's Security Controls and app.py's /api/admin/platform-keys.
No code reads or writes core/database.py's `api_keys` table any more; this
script empties it so no stored per-user key material is left on disk, then
drops the table.

Safe to re-run: if the table is already empty/missing, it reports that and exits.

    .venv/bin/python3 scripts/remove_legacy_user_api_keys.py [--dry-run]
"""
import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

# Must load .env before importing core.database, or IDENTITY silently falls
# back to the stale SQLite copy (see scripts/rotate_fernet_key.py).
load_dotenv(ROOT / ".env")

from core.repository import DatabaseDomain, router as repo  # noqa: E402


async def main(dry_run: bool) -> int:
    # IDENTITY may be SQLite or Postgres (ADR-055) — probe by trying the
    # SELECT itself rather than a backend-specific catalog query, so this
    # script works against either.
    async with repo.connection(DatabaseDomain.IDENTITY) as conn:
        try:
            rows = await (await conn.execute(
                "SELECT user_id, provider FROM api_keys"
            )).fetchall()
        except Exception as e:
            if "does not exist" in str(e) or "no such table" in str(e):
                print("api_keys table does not exist — nothing to do.")
                return 0
            raise

        print(f"{len(rows)} stored per-user key row(s) found "
              f"(providers: {sorted({r[1] for r in rows})})" if rows else "api_keys table is empty.")

        if dry_run:
            print("Dry run: nothing deleted, table not dropped.")
            return 0

        await conn.execute("DELETE FROM api_keys")
        await conn.execute("DROP TABLE api_keys")
        await conn.commit()
        print(f"Deleted {len(rows)} row(s) and dropped the api_keys table.")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    sys.exit(asyncio.run(main(ap.parse_args().dry_run)))
