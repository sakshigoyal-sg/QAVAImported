"""
Login-lockout and token-revocation state (SYSTEM domain, SQLite).

Kept out of the users table on purpose: IDENTITY lives on PostgreSQL and its
shim only translates the query shapes core/database.py already uses, so
adding columns there would need dialect work. These two tables are
self-contained, created lazily, and keyed by lower-cased email / JWT jti.

Lockout rule (requested 2026-10-17): 3 consecutive failed sign-ins lock the
account for 24 hours. A successful sign-in clears the counter; an expired
lock starts the count again from zero. Unknown emails are counted exactly
like real ones, so the responses never reveal which emails exist.
Unlock early with scripts/unlock_account.py.
"""
import time
from typing import Optional

from core.repository import DatabaseDomain, router as _repo

MAX_FAILED_ATTEMPTS = 3
LOCKOUT_SECONDS = 24 * 60 * 60

# Database files whose tables are known to exist. Keyed by the current
# core.database.DB_PATH rather than a single process-wide flag, because tests
# repoint DB_PATH at a fresh temp file per test; keeps the per-request token
# check from issuing a schema write on every call.
_ready_paths: set = set()


async def _ensure_tables(conn) -> None:
    from core import database as _database
    key = str(_database.DB_PATH)
    if key in _ready_paths:
        return
    await conn.executescript("""
        CREATE TABLE IF NOT EXISTS login_lockouts (
            email           TEXT PRIMARY KEY,
            failed_count    INTEGER NOT NULL DEFAULT 0,
            locked_until    REAL    NOT NULL DEFAULT 0,
            last_failed_at  REAL    NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS revoked_tokens (
            jti         TEXT PRIMARY KEY,
            expires_at  REAL NOT NULL
        );
    """)
    await conn.commit()
    _ready_paths.add(key)


def _norm(email: str) -> str:
    return (email or "").strip().lower()


async def get_lock_state(email: str) -> dict:
    """{'locked': bool, 'locked_until': float, 'failed_count': int}."""
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        await _ensure_tables(conn)
        row = await (await conn.execute(
            "SELECT failed_count, locked_until FROM login_lockouts WHERE email=?", (_norm(email),)
        )).fetchone()
    if not row:
        return {"locked": False, "locked_until": 0.0, "failed_count": 0}
    failed, until = int(row[0]), float(row[1])
    now = time.time()
    if until and until <= now:  # lock expired — fresh start
        return {"locked": False, "locked_until": 0.0, "failed_count": 0}
    return {"locked": bool(until and until > now), "locked_until": until, "failed_count": failed}


async def record_failed_login(email: str) -> dict:
    """Count one failure; lock on the MAX_FAILED_ATTEMPTS-th. Returns the new
    state plus 'remaining' attempts before the lock."""
    key = _norm(email)
    now = time.time()
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        await _ensure_tables(conn)
        row = await (await conn.execute(
            "SELECT failed_count, locked_until FROM login_lockouts WHERE email=?", (key,)
        )).fetchone()
        failed = int(row[0]) if row else 0
        if row and float(row[1]) and float(row[1]) <= now:
            failed = 0  # previous lock expired
        failed += 1
        locked_until = now + LOCKOUT_SECONDS if failed >= MAX_FAILED_ATTEMPTS else 0.0
        await conn.execute("""
            INSERT INTO login_lockouts (email, failed_count, locked_until, last_failed_at)
            VALUES (?,?,?,?)
            ON CONFLICT(email) DO UPDATE SET
                failed_count = excluded.failed_count,
                locked_until = excluded.locked_until,
                last_failed_at = excluded.last_failed_at
        """, (key, failed, locked_until, now))
        await conn.commit()
    return {
        "locked": bool(locked_until),
        "locked_until": locked_until,
        "failed_count": failed,
        "remaining": max(0, MAX_FAILED_ATTEMPTS - failed),
    }


async def clear_failed_logins(email: str) -> None:
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        await _ensure_tables(conn)
        await conn.execute("DELETE FROM login_lockouts WHERE email=?", (_norm(email),))
        await conn.commit()


async def revoke_token(jti: str, expires_at: float) -> None:
    if not jti:
        return
    now = time.time()
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        await _ensure_tables(conn)
        await conn.execute("DELETE FROM revoked_tokens WHERE expires_at < ?", (now,))
        await conn.execute(
            "INSERT OR IGNORE INTO revoked_tokens (jti, expires_at) VALUES (?,?)",
            (jti, float(expires_at or now + LOCKOUT_SECONDS)),
        )
        await conn.commit()


async def is_token_revoked(jti: Optional[str]) -> bool:
    if not jti:
        return False
    async with _repo.connection(DatabaseDomain.SYSTEM) as conn:
        await _ensure_tables(conn)
        row = await (await conn.execute(
            "SELECT 1 FROM revoked_tokens WHERE jti=?", (jti,)
        )).fetchone()
    return bool(row)
