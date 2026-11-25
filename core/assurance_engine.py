"""
Wave 2 Packet 2.5 (ADR-063) — canonical assurance state machine.

Today's validation_summary/citation_tier fields (core/impact_analyzer.py)
are a QUALITY SIGNAL computed fresh on every read — not a persisted state
machine. No `assurance_status` column exists anywhere in this codebase
before this packet (confirmed by grep before writing this file); the
concept was named in wave0-baseline.md without ever being built. This
module makes it real: a canonical, append-only, PostgreSQL-backed record
of an assessment's approval lifecycle, independent of whatever a route
recomputes for display.

Event-sourced, not mutated: "superseding retains full history, never
deleted, never overwritten" is implemented as EVERY transition inserting a
NEW row (version N+1, previous_id pointing at version N), never an UPDATE
on an existing row — enforced at the DB layer by the same append-only
BEFORE UPDATE/DELETE trigger pattern already used for audit_log
(ADR-061) and evidence_metadata (ADR-052). "Superseded" is therefore not a
separate mechanism from "transition" — it's the SAME transition() call
with to_status=SUPERSEDED, and the current state of one assessment lineage
is always "the latest version row for that assessment_id," never mutated
in place.

Scope note, stated honestly: this packet delivers the state machine and
its persistence/enforcement, proven by tests. It does NOT rewire
core/readiness_engine.py or the Excel/Word/PDF export builders to read
this canonical state instead of their current live computation — that is
a real, separate, behavior-changing step for an already-live, currently-
used feature (release impact analysis), and doing it in the same packet
that builds the state machine would risk exactly the kind of "current
users' features break" regression this session has been careful to avoid
at every other packet. Wiring readiness_engine.py/exports to prefer a
canonical APPROVED assessment when one exists (falling back to today's
live computation otherwise) is recorded as explicit follow-on work, not
silently dropped.
"""
from __future__ import annotations

import json
import logging
import os
import time
import uuid
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_schema_ready = False

# ── State machine ────────────────────────────────────────────────────────────

DRAFT = "DRAFT"
EVIDENCE_PENDING = "EVIDENCE_PENDING"
VALIDATED = "VALIDATED"
APPROVED = "APPROVED"
SUPERSEDED = "SUPERSEDED"
NEEDS_REVIEW = "NEEDS_REVIEW"
REJECTED = "REJECTED"

ALL_STATES = frozenset({DRAFT, EVIDENCE_PENDING, VALIDATED, APPROVED, SUPERSEDED, NEEDS_REVIEW, REJECTED})
TERMINAL_STATES = frozenset({SUPERSEDED, REJECTED})

# Only these transitions are ever permitted — this dict IS the enforcement.
# DRAFT/EVIDENCE_PENDING can never reach APPROVED directly: only VALIDATED
# can transition to APPROVED, so "a finding that fails validation cannot
# reach APPROVED through any code path" is a structural property of this
# table, not a runtime check layered on top of a more permissive engine.
ALLOWED_TRANSITIONS: Dict[str, frozenset] = {
    DRAFT: frozenset({EVIDENCE_PENDING, NEEDS_REVIEW, REJECTED}),
    EVIDENCE_PENDING: frozenset({VALIDATED, NEEDS_REVIEW, REJECTED}),
    VALIDATED: frozenset({APPROVED, NEEDS_REVIEW, REJECTED}),
    NEEDS_REVIEW: frozenset({VALIDATED, REJECTED}),
    APPROVED: frozenset({SUPERSEDED}),
    REJECTED: frozenset(),
    SUPERSEDED: frozenset(),
}


class InvalidTransitionError(ValueError):
    pass


class UnauthorizedTransitionError(ValueError):
    pass


def validate_transition(from_status: str, to_status: str) -> None:
    """Pure function — no DB, no I/O. Raises InvalidTransitionError if the
    transition isn't in ALLOWED_TRANSITIONS. This is the one place "can X
    become Y" is decided; transition() below calls this before writing
    anything, and nothing else in this module ever inserts a row without
    going through transition()."""
    if from_status not in ALL_STATES:
        raise InvalidTransitionError(f"unknown from_status {from_status!r}")
    if to_status not in ALL_STATES:
        raise InvalidTransitionError(f"unknown to_status {to_status!r}")
    if to_status not in ALLOWED_TRANSITIONS.get(from_status, frozenset()):
        raise InvalidTransitionError(
            f"{from_status} -> {to_status} is not a permitted transition "
            f"(allowed from {from_status}: {sorted(ALLOWED_TRANSITIONS.get(from_status, frozenset()))})"
        )


def requires_override(to_status: str, citation_tier_summary: Optional[Dict[str, Any]]) -> bool:
    """True if transitioning to APPROVED requires an explicit human
    override (actor + reason) because the underlying evidence is
    inferred-only — no VERIFIED or SUPPORTED citations back it. A caller
    with no citation_tier_summary at all is treated as inferred-only (the
    conservative default — missing evidence data is never grounds to skip
    the override requirement)."""
    if to_status != APPROVED:
        return False
    summary = citation_tier_summary or {}
    verified = summary.get("verified", 0)
    supported = summary.get("supported", 0)
    return (verified + supported) == 0


# ── Persistence (PostgreSQL, per-call connection — same pattern as
# core/job_queue.py and core/evidence_service.py after ADR-056's pooling
# fix) ────────────────────────────────────────────────────────────────────

DDL = """
CREATE TABLE IF NOT EXISTS assurance_assessments (
    id                    BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    assessment_id         TEXT NOT NULL,
    version                INTEGER NOT NULL,
    previous_id            BIGINT REFERENCES assurance_assessments(id),
    organization_id        TEXT NOT NULL DEFAULT '',
    project_id              TEXT NOT NULL,
    release                 TEXT NOT NULL DEFAULT '',
    source_job_id            TEXT NOT NULL DEFAULT '',
    status                   TEXT NOT NULL,
    citation_tier_summary_json TEXT NOT NULL DEFAULT '{}',
    approved_by               BIGINT,
    approved_at               DOUBLE PRECISION,
    override_reason           TEXT,
    created_by                BIGINT NOT NULL,
    created_at                DOUBLE PRECISION NOT NULL,
    metadata_json              TEXT NOT NULL DEFAULT '{}',
    UNIQUE(assessment_id, version)
);
CREATE INDEX IF NOT EXISTS idx_assurance_lineage ON assurance_assessments(assessment_id, version DESC);
CREATE INDEX IF NOT EXISTS idx_assurance_project ON assurance_assessments(project_id, created_at DESC);

CREATE OR REPLACE FUNCTION assurance_assessments_append_only() RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'assurance_assessments is append-only: % is not permitted on existing rows (id=%)', TG_OP, OLD.id;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS assurance_assessments_no_update ON assurance_assessments;
CREATE TRIGGER assurance_assessments_no_update
    BEFORE UPDATE ON assurance_assessments
    FOR EACH ROW EXECUTE FUNCTION assurance_assessments_append_only();

DROP TRIGGER IF EXISTS assurance_assessments_no_delete ON assurance_assessments;
CREATE TRIGGER assurance_assessments_no_delete
    BEFORE DELETE ON assurance_assessments
    FOR EACH ROW EXECUTE FUNCTION assurance_assessments_append_only();
"""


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
    """Best-effort, same contract as every other Postgres-backed module
    this Wave: returns None (never raises) if the service is disabled or
    unreachable. Gated behind ENABLE_ASSURANCE_STATE_MACHINE (default
    False) — no live route calls this module yet in this packet's scope."""
    global _schema_ready
    from core.settings import settings
    if not settings.enable_assurance_state_machine:
        return None
    try:
        import asyncpg
        conn = await asyncpg.connect(dsn=_dsn())
        if not _schema_ready:
            await conn.execute(DDL)
            _schema_ready = True
        return conn
    except Exception as e:
        logger.warning("assurance_engine: PostgreSQL unavailable: %s", e)
        return None


async def get_current(assessment_id: str, project_id: str) -> Optional[Dict[str, Any]]:
    """The lineage's latest (highest-version) row — this IS "the canonical
    state," never a separately-tracked/mutated field. Project-scoped:
    requires a matching project_id, same tenant-isolation convention as
    every other project-scoped read this Wave."""
    conn = await _connect()
    if conn is None:
        return None
    try:
        row = await conn.fetchrow(
            "SELECT * FROM assurance_assessments WHERE assessment_id=$1 AND project_id=$2 "
            "ORDER BY version DESC LIMIT 1",
            assessment_id, project_id,
        )
        return _row_to_dict(row) if row else None
    except Exception as e:
        logger.warning("assurance_engine: get_current failed for %s: %s", assessment_id, e)
        return None
    finally:
        await conn.close()


async def create_assessment(
    project_id: str, created_by: int, organization_id: str = "", release: str = "",
    source_job_id: str = "", citation_tier_summary: Optional[Dict[str, Any]] = None,
    metadata: Optional[Dict[str, Any]] = None, assessment_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Creates version 1 in status DRAFT. Returns None (best-effort) if the
    service is disabled/unreachable — callers treat None as "not recorded
    this call," same contract as every other best-effort write this Wave."""
    assessment_id = assessment_id or f"asr-{uuid.uuid4().hex[:16]}"
    conn = await _connect()
    if conn is None:
        return None
    try:
        now = time.time()
        row = await conn.fetchrow(
            """
            INSERT INTO assurance_assessments
            (assessment_id, version, previous_id, organization_id, project_id, release,
             source_job_id, status, citation_tier_summary_json, created_by, created_at, metadata_json)
            VALUES ($1,1,NULL,$2,$3,$4,$5,$6,$7,$8,$9,$10)
            RETURNING *
            """,
            assessment_id, organization_id, project_id, release, source_job_id, DRAFT,
            json.dumps(citation_tier_summary or {}), created_by, now, json.dumps(metadata or {}),
        )
        return _row_to_dict(row)
    except Exception as e:
        logger.warning("assurance_engine: create_assessment failed for %s: %s", assessment_id, e)
        return None
    finally:
        await conn.close()


async def transition(
    assessment_id: str, project_id: str, to_status: str, actor_id: int,
    actor_can_approve: bool, reason: str = "", override: bool = False,
    citation_tier_summary: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """The ONLY function that ever writes a new status for an assessment
    lineage — validate_transition() is called before any write, so an
    invalid transition never reaches the database. Returns
    {"ok": False, "reason": ...} on any rejection (bad transition, missing
    permission, missing override reason) rather than raising, so callers
    (route handlers) can turn this into a clean 4xx without a try/except
    around a raised exception for the expected-failure cases; unexpected
    failures (DB unreachable) still return {"ok": False, "reason": ...}
    too, for the same reason — the caller doesn't need two different
    handling paths for "your request was invalid" vs. "the service hiccuped."
    """
    current = await get_current(assessment_id, project_id)
    if current is None:
        return {"ok": False, "reason": f"no assessment found for {assessment_id} in this project"}

    try:
        validate_transition(current["status"], to_status)
    except InvalidTransitionError as e:
        return {"ok": False, "reason": str(e)}

    # Any override, for any transition, always requires a reason — checked
    # once, generally, rather than duplicated per to_status branch.
    if override and not reason:
        return {"ok": False, "reason": "override requires a reason"}

    # Carry forward the current row's already-PARSED citation_tier_summary/
    # metadata dicts (get_current()/_row_to_dict() already popped the raw
    # *_json keys, so re-reading a "..._json" key off `current` would
    # always miss and silently fall back to "{}" — found by this packet's
    # own live test run, not by the independent review pass: the first
    # version of this function did exactly that, which silently wiped a
    # verified-evidence assessment's citation data on its first
    # non-terminal transition, then wrongly demanded an override at
    # APPROVED time because the (wiped) summary looked inferred-only).
    effective_summary = citation_tier_summary if citation_tier_summary is not None else (current.get("citation_tier_summary") or {})
    effective_metadata = current.get("metadata") or {}

    if to_status == APPROVED:
        if not actor_can_approve:
            return {"ok": False, "reason": "actor lacks approval permission"}
        if requires_override(to_status, effective_summary) and not override:
            return {"ok": False, "reason": "evidence is inferred-only — approval requires an explicit override with a reason"}

    conn = await _connect()
    if conn is None:
        return {"ok": False, "reason": "assurance service unavailable"}
    try:
        now = time.time()
        new_version = current["version"] + 1
        row = await conn.fetchrow(
            """
            INSERT INTO assurance_assessments
            (assessment_id, version, previous_id, organization_id, project_id, release,
             source_job_id, status, citation_tier_summary_json, approved_by, approved_at,
             override_reason, created_by, created_at, metadata_json)
            VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15)
            RETURNING *
            """,
            assessment_id, new_version, current["id"], current["organization_id"], project_id,
            current["release"], current["source_job_id"], to_status, json.dumps(effective_summary),
            actor_id if to_status == APPROVED else None, now if to_status == APPROVED else None,
            reason or None, actor_id, now, json.dumps(effective_metadata),
        )
        return {"ok": True, "assessment": _row_to_dict(row)}
    except Exception as e:
        logger.warning("assurance_engine: transition failed for %s: %s", assessment_id, e)
        return {"ok": False, "reason": f"write failed: {e}"}
    finally:
        await conn.close()


async def get_history(assessment_id: str, project_id: str) -> List[Dict[str, Any]]:
    """Every version, oldest first — the full traceable lineage. Never
    filtered down to "just the current one," since the whole point of the
    event-sourced design is that old versions stay readable."""
    conn = await _connect()
    if conn is None:
        return []
    try:
        rows = await conn.fetch(
            "SELECT * FROM assurance_assessments WHERE assessment_id=$1 AND project_id=$2 ORDER BY version",
            assessment_id, project_id,
        )
        return [_row_to_dict(r) for r in rows]
    except Exception as e:
        logger.warning("assurance_engine: get_history failed for %s: %s", assessment_id, e)
        return []
    finally:
        await conn.close()


def _row_to_dict(row) -> Dict[str, Any]:
    d = dict(row)
    d["citation_tier_summary"] = json.loads(d.pop("citation_tier_summary_json") or "{}")
    d["metadata"] = json.loads(d.pop("metadata_json") or "{}")
    return d
