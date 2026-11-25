"""
Wave 1 / Packet 1.5 (ADR-056) — durable job envelope + startup orphan
recovery.

Scope, decided after reading app.py's actual Job/JOB_STORE usage (see
ADR-056 for the full record): the packet's original text ("worker process,
JOB_STORE dict removed") would mean either persisting Job's hot fields
(progress, a log list appended to hundreds of times per job) to PostgreSQL
on every tick, or replacing FastAPI's immediate BackgroundTasks dispatch
with a claim-based poller across all ~16 job-creating routes — both far
riskier than the actual bug needs. The actual bug: core/database.py's
job_history table is only written at terminal state, so a process killed
mid-job leaves no trace anywhere (JOB_STORE is gone with the process,
job_history was never written) — the job silently vanishes from /history.

This module's job envelope table (core/durable_jobs.py's DDL, PostgreSQL-
only, not routed through core/repository.py's RepositoryRouter per that
module's own docstring) exists ONLY to close that gap:
  - mark_job_running(): written once at job creation.
  - mark_job_done(): written once at terminal state (called from
    core/database.py::upsert_job, gated on job.status actually being
    terminal — some routes call upsert_job twice, once at creation with
    status=queued and once at completion, so the gate matters).
  - reclaim_orphaned_jobs(): called once, at app startup only. Nothing can
    legitimately be 'running' the instant a fresh process boots, so every
    such row belongs to a process that died mid-job.

Every function is best-effort: a PostgreSQL hiccup logs a warning and
no-ops, never raises into the caller's job-creation or job-completion path.
Same "Redis is best-effort, JSON/SQLite is always the source of truth"
precedent already established for core/redis_memory.py. Gated behind
settings.enable_durable_job_queue (default False) so an environment without
PostgreSQL configured for this sees zero behavior change.
"""
import json
import logging
import os
import time
from typing import Any, Dict, List, Optional

from core.durable_jobs import DDL

logger = logging.getLogger(__name__)

_schema_ready = False


def _dsn() -> str:
    from core.pg_password import require_postgres_password
    return (
        f"postgresql://{os.environ.get('POSTGRES_USER', 'oracle')}:"
        f"{require_postgres_password()}@"
        f"{os.environ.get('POSTGRES_HOST', 'localhost')}:"
        f"{os.environ.get('POSTGRES_PORT', '5432')}/"
        f"{os.environ.get('POSTGRES_DB', 'portal')}"
    )


async def _connect():
    """Opens one direct asyncpg connection per call, closed by the caller's
    `async with`. No pool: job-queue operations are infrequent (once per
    job creation, once per completion, once at startup) so pooling buys
    nothing — and a module-level pool would be bound to whichever event
    loop was active when it was first created, silently breaking every
    subsequent call if that loop is ever recreated (this is exactly what
    happened under pytest-anyio's per-test event loop teardown: "Event loop
    is closed" on the second test). A real long-running server process
    never hits that specific failure mode, but the fragility is real and
    not worth carrying — the identity shim's PostgresConnectionProvider
    (core/repository.py) already proves this per-call-connect pattern is
    fine at this call frequency. Returns None (never raises) if the durable
    job queue is disabled or PostgreSQL isn't reachable — every caller
    treats None as "durability unavailable this call, skip it"."""
    global _schema_ready
    from core.settings import settings
    if not settings.enable_durable_job_queue:
        return None
    try:
        import asyncpg
        conn = await asyncpg.connect(dsn=_dsn())
        if not _schema_ready:
            for stmt in DDL.strip().split(";\n\n"):
                stmt = stmt.strip()
                if stmt:
                    await conn.execute(stmt + ";")
            _schema_ready = True
        return conn
    except Exception as e:
        logger.warning("job_queue: PostgreSQL unavailable, durable job envelope disabled for this call: %s", e)
        return None


async def mark_job_running(job_id: str, job_type: str, user_id: int, params: Dict[str, Any]) -> bool:
    """Write the durable envelope at job creation. `params` should already be
    redacted (callers pass job.params, which is built via app.py's
    _safe_params()). Never raises; returns True only once the row is
    committed (or already existed), False if the queue is disabled or the
    write failed — app.py::_track_job awaits this before scheduling the job
    body and logs loudly on False (ADR-079(a))."""
    conn = await _connect()
    if conn is None:
        return False
    try:
        payload = json.dumps({"user_id": user_id, "job_type": job_type, "params": params}, default=str)
        now = time.time()
        await conn.execute(
            """
            INSERT INTO jobs (job_id, job_type, status, worker_id, heartbeat_at, payload_json, created_at, updated_at)
            VALUES ($1, $2, 'running', $3, $4, $5, $4, $4)
            ON CONFLICT (job_id) DO NOTHING
            """,
            job_id, job_type, f"pid-{os.getpid()}", now, payload,
        )
        return True
    except Exception as e:
        logger.error("job_queue.mark_job_running failed for %s: %s", job_id, e)
        return False
    finally:
        await conn.close()


async def mark_job_done(job_id: str) -> None:
    """Best-effort: remove the durable envelope once a job reaches a
    terminal state — job_history (SQLite, already written by the caller)
    is the durable record from this point on."""
    conn = await _connect()
    if conn is None:
        return
    try:
        await conn.execute("DELETE FROM jobs WHERE job_id = $1", job_id)
    except Exception as e:
        logger.warning("job_queue.mark_job_done failed for %s: %s", job_id, e)
    finally:
        await conn.close()


async def reclaim_orphaned_jobs() -> List[Dict[str, Any]]:
    """Call once, at app startup, before accepting any new jobs. Every row
    still 'running' belongs to a process that died mid-job (this fresh
    process couldn't have created any 'running' rows yet). Deletes each
    reclaimed row and returns enough to backfill job_history: job_id,
    job_type, and the payload captured at creation time (user_id, params)."""
    conn = await _connect()
    if conn is None:
        return []
    try:
        async with conn.transaction():
            rows = await conn.fetch("SELECT job_id, job_type, payload_json FROM jobs WHERE status = 'running'")
            if rows:
                await conn.execute("DELETE FROM jobs WHERE status = 'running'")
        orphaned = []
        for r in rows:
            try:
                payload = json.loads(r["payload_json"] or "{}")
            except (json.JSONDecodeError, TypeError):
                payload = {}
            orphaned.append({
                "job_id": r["job_id"],
                "job_type": r["job_type"],
                "user_id": payload.get("user_id", 0),
                "params": payload.get("params", {}),
            })
        return orphaned
    except Exception as e:
        logger.warning("job_queue.reclaim_orphaned_jobs failed: %s", e)
        return []
    finally:
        await conn.close()
