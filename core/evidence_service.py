"""
Wave 2 Packet 2.6 (ADR-042/062) — the one write boundary for execution
evidence: artifact bytes -> hash -> content-addressed filesystem write ->
immutable evidence_metadata insert -> evidence reference returned to the
caller. automation/runner.py and both adapters call this service; they do
not independently manage final evidence storage — that's the actual
architectural fix this packet delivers, not just "add a producer" on top
of Packet 1.6's schema-only table.

Storage backend: local filesystem under outputs/evidence/, content-
addressed by SHA-256 (per ADR-042's original deferral, made concrete here).
Acceptable for this single-server deployment ONLY because every caller
goes through this one module — a later swap to S3/MinIO changes this
file's internals, not any caller.

Best-effort, matching this codebase's established "Redis is best-effort,
the source of truth is durable elsewhere" posture (core/redis_memory.py,
core/job_queue.py): gated behind settings.enable_evidence_metadata_service
(default False — this table has zero producers wired anywhere in the live
app before this packet, so turning the flag on is a deliberate, separate
action, not implied by this packet landing). If disabled, unreachable, or
any step fails, every function here returns None/False rather than raising
— execution_steps' existing screenshot_path/trace_path/log_path columns
(core/database.py) remain the durable record either way; this table is a
richer, tamper-evident supplement, never a replacement a caller depends on.

Per-call asyncpg connection, no pool — same pattern core/job_queue.py
settled on after ADR-056 found a module-level pool breaks across event-loop
boundaries (this module's call volume is low enough that pooling buys
nothing, same reasoning).
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import mimetypes
import os
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from core.evidence_metadata import DDL

logger = logging.getLogger(__name__)

_schema_ready = False
STORAGE_ROOT = Path("outputs/evidence")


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
    """Returns None (never raises) if the service is disabled or PostgreSQL
    isn't reachable — every caller treats None as 'evidence not recorded
    this call,' continuing without it, same contract as core/job_queue.py's
    _connect()."""
    global _schema_ready
    from core.settings import settings
    if not settings.enable_evidence_metadata_service:
        return None
    try:
        import asyncpg
        conn = await asyncpg.connect(dsn=_dsn())
        if not _schema_ready:
            await conn.execute(DDL)
            _schema_ready = True
        return conn
    except Exception as e:
        logger.warning("evidence_service: PostgreSQL unavailable, evidence write skipped: %s", e)
        return None


def _content_address(content_hash: str, mime_type: str) -> Path:
    ext = mimetypes.guess_extension(mime_type) or ""
    return STORAGE_ROOT / content_hash[:2] / f"{content_hash}{ext}"


async def write_evidence(
    artifact_bytes: bytes,
    artifact_type: str,
    mime_type: str,
    run_id: str,
    related_entity_type: str,
    related_entity_id: str,
    producer: str,
    project_id: str = "",
    organization_id: str = "",
    step_id: str = "",
    retention_classification: str = "standard",
    superseded_evidence_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """The full path in one call. Returns the evidence reference dict on
    success, None on any failure (disabled, unreachable, write failure) —
    never raises into the caller's execution path."""
    content_hash = hashlib.sha256(artifact_bytes).hexdigest()
    dest = _content_address(content_hash, mime_type)
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            # Content-addressed: same hash should mean same bytes. Actually
            # re-hash the existing file rather than trusting a size-only
            # check — a same-length, different-content leftover from a
            # prior partial/corrupted write would silently pass a size
            # check while genuinely being wrong content at this path. A
            # true SHA-256 collision between the new and existing bytes
            # isn't the realistic risk here (cryptographically infeasible);
            # a corrupted prior write is. Found by an independent review
            # pass on this packet.
            existing_hash = hashlib.sha256(dest.read_bytes()).hexdigest()
            if existing_hash != content_hash:
                raise RuntimeError(f"content-address collision at {dest}: existing content hash differs")
        else:
            dest.write_bytes(artifact_bytes)
    except Exception as e:
        logger.warning("evidence_service: failed to write artifact bytes for run %s: %s", run_id, e)
        return None

    conn = await _connect()
    if conn is None:
        return None
    try:
        evidence_id = f"ev-{uuid.uuid4().hex[:16]}"
        now = time.time()
        await conn.execute(
            """
            INSERT INTO evidence_metadata
            (evidence_id, content_hash, path_or_uri, related_entity_type, related_entity_id,
             organization_id, project_id, artifact_type, mime_type, byte_size, storage_backend,
             run_id, step_id, producer, verification_state, retention_classification,
             superseded_evidence_id, metadata_json, created_at)
            VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,'local_fs',$11,$12,$13,'verified',$14,$15,'{}',$16)
            """,
            evidence_id, content_hash, str(dest), related_entity_type, related_entity_id,
            organization_id, project_id, artifact_type, mime_type, len(artifact_bytes),
            run_id, step_id, producer, retention_classification, superseded_evidence_id, now,
        )
        return {"evidence_id": evidence_id, "content_hash": content_hash, "path_or_uri": str(dest)}
    except Exception as e:
        logger.warning("evidence_service: metadata insert failed for run %s: %s", run_id, e)
        return None
    finally:
        await conn.close()


def write_evidence_sync(*args, **kwargs) -> Optional[Dict[str, Any]]:
    """Sync wrapper for automation/runner.py's synchronous context.

    Corrected after an independent review pass found the original version's
    claim false: automation/runner.py::run_execution() is NOT always
    invoked via asyncio.to_thread() with no event loop in the calling
    thread. scripts/seed_release_trend.py, scripts/seed_release_assurance_cycle.py,
    and scripts/reset_demo_presentation.py all call it synchronously from
    inside a coroutine already running under asyncio.run() — i.e. from a
    thread that DOES have a running event loop. Calling asyncio.run() again
    in that thread would raise "cannot be called from a running event loop".
    That exception was being silently swallowed by this function's own
    except clause, so evidence recording would have quietly no-op'd for
    every demo/seed run without ever surfacing the real cause.

    Fixed generally: detect whether a loop is already running in this
    thread. If not, asyncio.run() directly (the common case — the real
    /execute route via asyncio.to_thread). If one IS running, execute the
    coroutine in a separate, throwaway OS thread instead, so it always gets
    its own event loop regardless of what the calling thread is doing."""
    try:
        try:
            asyncio.get_running_loop()
            loop_already_running = True
        except RuntimeError:
            loop_already_running = False

        if not loop_already_running:
            return asyncio.run(write_evidence(*args, **kwargs))

        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, write_evidence(*args, **kwargs)).result()
    except Exception as e:
        logger.warning("evidence_service: write_evidence_sync failed: %s", e)
        return None


async def verify_evidence(evidence_id: str) -> bool:
    """Re-hashes the artifact bytes on disk and compares to the stored
    hash. Returns False — never True, never an ambiguous None — if the row
    doesn't exist, the file is missing, or the hash doesn't match. Callers
    must never present anything but a True result here as 'verified.'"""
    conn = await _connect()
    if conn is None:
        return False
    try:
        row = await conn.fetchrow(
            "SELECT content_hash, path_or_uri FROM evidence_metadata WHERE evidence_id=$1", evidence_id
        )
        if row is None:
            return False
        path = Path(row["path_or_uri"])
        if not path.exists():
            return False
        actual_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        return actual_hash == row["content_hash"]
    except Exception as e:
        logger.warning("evidence_service: verify_evidence failed for %s: %s", evidence_id, e)
        return False
    finally:
        await conn.close()


async def get_evidence_for_run(run_id: str, project_id: str = "") -> list:
    """Project-scoped read — project_id is required to be non-empty by
    convention here (unlike core/audit.py's get_audit_log, which trusts the
    caller), since evidence is exactly the kind of artifact a cross-tenant
    leak would be most damaging for. Returns [] (not an error) if
    project_id is empty, disabled, or unreachable."""
    if not project_id:
        return []
    conn = await _connect()
    if conn is None:
        return []
    try:
        rows = await conn.fetch(
            "SELECT * FROM evidence_metadata WHERE run_id=$1 AND project_id=$2 ORDER BY created_at",
            run_id, project_id,
        )
        return [dict(r) for r in rows]
    except Exception as e:
        logger.warning("evidence_service: get_evidence_for_run failed for %s: %s", run_id, e)
        return []
    finally:
        await conn.close()
