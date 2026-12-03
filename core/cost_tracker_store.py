"""OPS-013: durable storage for CostTracker's daily (utc_day, cost_usd, tokens)
counters, so a watchdog-triggered restart of app.py does not reset the day's
spend to $0 and let MAX_DAILY_COST_USD be exceeded across restarts.

A dedicated table in the SYSTEM-domain SQLite database (same physical file as
`data/portal.db` today, via core.repository's router) rather than a separate
file under data/ — one less file to back up/rotate/chmod, and it already gets
schema-ledger tracking (OPS-018) and the portal.db backup/restore tooling for
free. Only ever holds one row per UTC day; old days are left in place as cheap
history (one row/day), never queried except by day number.

Every function here is sync (sqlite3), matching core.cost_tracker's own
thread-based (not asyncio) design, and is used only through
core.cost_tracker._load_persisted()/_persist() — nothing else should import
this module directly.
"""
from __future__ import annotations

import logging
import sqlite3
import time
from typing import Optional

from core.repository import DatabaseDomain, router as _repo

logger = logging.getLogger(__name__)

_DDL = """
CREATE TABLE IF NOT EXISTS daily_cost_counters (
    utc_day     INTEGER PRIMARY KEY,
    cost_usd    REAL    NOT NULL DEFAULT 0.0,
    tokens      INTEGER NOT NULL DEFAULT 0,
    updated_at  REAL    NOT NULL
)
"""

def _ensure_table(conn: sqlite3.Connection) -> None:
    # No process-wide "already ensured" cache: tests redirect DB_PATH per test
    # (see core/repository.py's SQLiteConnectionProvider docstring), and
    # CREATE TABLE IF NOT EXISTS against the real file is cheap enough to run
    # on every call.
    conn.execute(_DDL)
    conn.commit()


def load_today(utc_day: int) -> Optional[dict]:
    """Returns {"cost_usd": float, "tokens": int} for utc_day, or None if no
    row exists yet (fresh day / fresh database)."""
    conn = _repo.connection_sync(DatabaseDomain.SYSTEM)
    try:
        _ensure_table(conn)
        row = conn.execute(
            "SELECT cost_usd, tokens FROM daily_cost_counters WHERE utc_day=?", (utc_day,)
        ).fetchone()
        if row is None:
            return None
        return {"cost_usd": row[0], "tokens": row[1]}
    finally:
        conn.close()


def save_today(utc_day: int, cost_usd: float, tokens: int) -> None:
    """Upsert the row for utc_day. Raises on failure — callers (CostTracker)
    decide how to treat that (log, never raise further, never reset state)."""
    conn = _repo.connection_sync(DatabaseDomain.SYSTEM)
    try:
        _ensure_table(conn)
        conn.execute(
            "INSERT INTO daily_cost_counters (utc_day, cost_usd, tokens, updated_at) VALUES (?,?,?,?) "
            "ON CONFLICT(utc_day) DO UPDATE SET cost_usd=excluded.cost_usd, tokens=excluded.tokens, "
            "updated_at=excluded.updated_at",
            (utc_day, cost_usd, tokens, time.time()),
        )
        conn.commit()
    finally:
        conn.close()
