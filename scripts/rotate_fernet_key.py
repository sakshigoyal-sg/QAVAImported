#!/usr/bin/env python3
"""
Rotate the portal's Fernet key and re-encrypt every stored secret with it.

Covers every column written by core/database.py's encrypt_api_key() (the same
function Automation Studio's core/automation_studio/store.py::_enc() calls —
see SEC-006, this script originally missed these two):
  platform_api_keys.encrypted_key                 (IDENTITY domain)
  webhook_sources.secret_encrypted                (AUTOMATION domain)
  webhook_sources.previous_secret_encrypted       (AUTOMATION domain)
  studio_environments.credential_secret_enc       (AUTOMATION domain)
  studio_secrets.value_enc                        (AUTOMATION domain)

(The legacy per-user `api_keys` table was retired and dropped 2026-11-05,
ADR-090 — see scripts/remove_legacy_user_api_keys.py. Run that first on any
DB that still has it; this script no longer targets it.)

Safety order:
  1. Read the current key (PORTAL_FERNET_KEY or data/.fernet_key).
  2. Decrypt every row with it. ANY row that fails aborts before writing.
  3. Re-encrypt with a new key and verify each round-trips to the same value.
  4. Write the rows, then the new key file (0600). The old key is kept at
     data/.fernet_key.retired-<timestamp> (0600, never read by the app) for
     manual recovery only — delete it once you're satisfied.

Restart the server afterwards (it caches the key in memory). If
PORTAL_FERNET_KEY is set in .env, this script refuses: update the env var
yourself instead, because a file write would be ignored.

    .venv/bin/python3 scripts/rotate_fernet_key.py [--dry-run]
"""
import argparse
import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

# Must load .env before importing core.database, or IDENTITY silently falls
# back to the stale SQLite copy (see scripts/link_demo1_repo_test_cases.py).
load_dotenv(ROOT / ".env")

import os  # noqa: E402

from cryptography.fernet import Fernet  # noqa: E402

from core import database as db  # noqa: E402
from core.repository import DatabaseDomain, router as repo  # noqa: E402

_TARGETS = [
    # (domain, table, key column, [encrypted columns])
    (DatabaseDomain.IDENTITY, "platform_api_keys", "provider", ["encrypted_key"]),
    (DatabaseDomain.AUTOMATION, "webhook_sources", "id", ["secret_encrypted", "previous_secret_encrypted"]),
    # SEC-006: Automation Studio's own Fernet-encrypted columns (core/automation_
    # studio/store.py::_enc()/_dec() call the same core.database.encrypt_api_key),
    # previously missed by this script — the reason the retired key could not be
    # deleted (one fixture environment row only decrypted with it).
    (DatabaseDomain.AUTOMATION, "studio_environments", "id", ["credential_secret_enc"]),
    (DatabaseDomain.AUTOMATION, "studio_secrets", "id", ["value_enc"]),
]


async def main(dry_run: bool) -> int:
    if os.environ.get("PORTAL_FERNET_KEY", "").strip():
        print("PORTAL_FERNET_KEY is set in the environment; rotate it there, not via the key file.")
        return 2
    key_path = db._FERNET_KEY_PATH
    if not key_path.exists():
        print(f"No key file at {key_path}; nothing to rotate.")
        return 2

    old = Fernet(key_path.read_bytes().strip())
    new_key = Fernet.generate_key()
    new = Fernet(new_key)

    plan = []  # (domain, table, pk_col, pk, col, new_ciphertext)
    for domain, table, pk_col, cols in _TARGETS:
        async with repo.connection(domain) as conn:
            rows = await (await conn.execute(
                f"SELECT {pk_col}, {', '.join(cols)} FROM {table}")).fetchall()
        for row in rows:
            pk = row[0]
            for i, col in enumerate(cols, start=1):
                enc = row[i]
                if not enc:
                    continue
                try:
                    plain = old.decrypt(enc.encode())
                except Exception:
                    print(f"ABORT: {table}.{col} row {pk} does not decrypt with the current key.")
                    return 1
                re_enc = new.encrypt(plain).decode()
                assert new.decrypt(re_enc.encode()) == plain
                plan.append((domain, table, pk_col, pk, col, re_enc))
        print(f"{table}: {len(rows)} row(s) checked")

    print(f"{len(plan)} encrypted value(s) to re-encrypt")
    if dry_run:
        print("Dry run: nothing written.")
        return 0

    for domain, table, pk_col, pk, col, re_enc in plan:
        async with repo.connection(domain) as conn:
            await conn.execute(f"UPDATE {table} SET {col}=? WHERE {pk_col}=?", (re_enc, pk))
            await conn.commit()

    stamp = time.strftime("%Y%m%d-%H%M%S")
    retired = key_path.with_name(f"{key_path.name}.retired-{stamp}")
    db.write_secret_file(retired, key_path.read_bytes())
    db.write_secret_file(key_path, new_key)
    print(f"New key written to {key_path} (0600). Old key kept at {retired} (0600).")
    print("Restart the server so it loads the new key.")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    sys.exit(asyncio.run(main(ap.parse_args().dry_run)))
