"""
Wave 3 Packet 3.3 (ADR-067) — object repository and locator model.

Project-scoped reusable UI objects (semantic name, Oracle module/page,
Redwood/classic applicability, verification state) with an append-only
locator-candidate history: `automation_object_locator_versions` is a
DB-trigger-enforced append-only table (same pattern as `audit_log`'s
ADR-061 triggers) — a locator change is always a NEW version row, never an
UPDATE of a past one, so an old execution's evidence can still be traced
back to the locator set that was actually live when it ran.

**No automatic locator rewriting/healing lives here** — explicitly out of
scope per the packet text. This module only stores locator candidates a
human (or a future discovery process) supplies; it never infers or repairs
one.

Runtime-recording of "which locator candidate was actually used for a
given execution" (the packet's third exit-proof bullet) is NOT implemented
here — it requires an actual execution runtime resolving
`automation_flow_versions` against real adapters, which doesn't exist yet
(Packet 3.4 adds runtime capability enforcement; execution itself is a
later packet). This module supplies the data model that runtime will
record against (`get_current_object_locators` gives the runtime the
candidate list to try); recording which one won is deferred, honestly, to
whichever packet first executes a flow for real.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import core.database as db
from core.audit import AuditEvent, audit_log

logger = logging.getLogger(__name__)

VERIFICATION_UNVERIFIED = "unverified"
VERIFICATION_VERIFIED = "verified"
VERIFICATION_STALE = "stale"


class ObjectReferenceError(ValueError):
    """Raised when a flow references an object that doesn't exist, or
    doesn't belong to the calling project — the packet's 'invalid or
    cross-project object reference fails' exit-proof."""


async def create_object(
    project_id: int, semantic_name: str, oracle_module: str, oracle_page: str,
    locator_candidates: list, created_by: int,
    redwood_applicable: bool = True, classic_applicable: bool = False,
    source: str = "manual", fingerprint_metadata: Optional[dict] = None,
) -> dict:
    """Creates the object identity AND its first locator version (version
    1) in one call — an object with zero locator candidates isn't useful
    to a flow yet, so there's no legitimate "object with no locators"
    intermediate state to support."""
    obj = await db.create_automation_object(
        project_id, semantic_name, oracle_module, oracle_page,
        redwood_applicable, classic_applicable, source, created_by,
    )
    await db.insert_object_locator_version(
        obj["id"], project_id, 1, locator_candidates, fingerprint_metadata or {}, created_by,
    )
    audit_log(AuditEvent.AUTOMATION_OBJECT_CREATE, user_id=created_by, project_id=str(project_id),
              resource_id=str(obj["id"]), metadata={"semantic_name": semantic_name})
    return await get_object(project_id, obj["id"])


async def get_object(project_id: int, object_id: int) -> Optional[dict]:
    obj = await db.get_automation_object(project_id, object_id)
    if not obj:
        return None
    current = await db.get_current_object_locators(project_id, object_id)
    obj["current_locators"] = current["locator_candidates"] if current else []
    obj["locator_version_number"] = current["version_number"] if current else 0
    return obj


async def list_objects(project_id: int, active_only: bool = True) -> List[dict]:
    return await db.list_automation_objects(project_id, active_only=active_only)


async def update_locators(
    project_id: int, object_id: int, locator_candidates: list, actor_id: int,
    fingerprint_metadata: Optional[dict] = None,
) -> dict:
    """Appends a new locator version — never updates a past one. Raises
    ObjectReferenceError if the object doesn't exist in this project."""
    obj = await db.get_automation_object(project_id, object_id)
    if not obj:
        raise ObjectReferenceError(f"object {object_id} not found in project {project_id}")
    versions = await db.list_object_locator_versions(project_id, object_id)
    next_version_number = max((v["version_number"] for v in versions), default=0) + 1
    version = await db.insert_object_locator_version(
        object_id, project_id, next_version_number, locator_candidates,
        fingerprint_metadata or {}, actor_id,
    )
    audit_log(AuditEvent.AUTOMATION_OBJECT_LOCATORS_UPDATE, user_id=actor_id, project_id=str(project_id),
              resource_id=str(object_id), metadata={"new_version_number": next_version_number})
    return version


async def get_current_locators(project_id: int, object_id: int) -> Optional[dict]:
    return await db.get_current_object_locators(project_id, object_id)


async def get_locator_history(project_id: int, object_id: int) -> List[dict]:
    """Newest version_number first — the full append-only history, so a
    caller investigating an old run's evidence can find exactly which
    locator set was current at that run's timestamp."""
    return await db.list_object_locator_versions(project_id, object_id)


async def set_verification_state(project_id: int, object_id: int, state: str, release: str, actor_id: int) -> dict:
    if state not in (VERIFICATION_UNVERIFIED, VERIFICATION_VERIFIED, VERIFICATION_STALE):
        raise ValueError(f"unknown verification state {state!r}")
    updated = await db.set_object_verification_state(project_id, object_id, state, release)
    if updated is None:
        raise ObjectReferenceError(f"object {object_id} not found in project {project_id}")
    audit_log(AuditEvent.AUTOMATION_OBJECT_VERIFY, user_id=actor_id, project_id=str(project_id),
              resource_id=str(object_id), metadata={"state": state, "release": release})
    return updated


async def record_successful_execution(project_id: int, object_id: int) -> bool:
    """Best-effort telemetry write — called by a future execution runtime
    (not this packet) after an object's locator was successfully used.
    Never raises; mirrors this codebase's established best-effort
    telemetry convention (see core/redis_memory.py)."""
    try:
        return await db.record_object_successful_execution(project_id, object_id)
    except Exception as e:
        logger.warning("automation_object_repository: failed to record successful execution for object %s: %s",
                        object_id, e)
        return False


async def validate_object_refs(project_id: int, object_ref_ids: List[int]) -> None:
    """Raises ObjectReferenceError naming the FIRST invalid/cross-project
    reference found. Called by core/automation_flow_engine.py before a
    flow version leaves DRAFT (see submit_for_review) — this is the
    packet's 'invalid or cross-project object reference fails' exit-proof,
    applied at the natural checkpoint where a DRAFT's still-being-authored
    references must resolve to something real before review starts.

    A malformed entry (not an int — a dict, a string, ...) is rejected here
    with a clear type error rather than left to surface as a confusing
    'object reference {...} does not exist' from the DB lookup below
    (independent review flagged the latter as a diagnostics gap, even
    though it fails safely either way — SQLite's type affinity means a
    non-int param never matches the INTEGER id column)."""
    for object_id in object_ref_ids:
        if not isinstance(object_id, int):
            raise ObjectReferenceError(f"object reference {object_id!r} is not a valid object id (expected int)")
        if await db.get_automation_object(project_id, object_id) is None:
            raise ObjectReferenceError(
                f"object reference {object_id} does not exist in project {project_id} "
                f"(or belongs to a different project)"
            )
