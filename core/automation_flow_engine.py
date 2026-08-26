"""
Wave 3 Packet 3.2 (ADR-066) — versioned automation-authoring model.

Canonical entity: an `automation_flow` (stable identity) with a series of
`automation_flow_versions` (the actual authored content — steps, object/
test-data references, environment binding, preconditions, assertions,
recovery policy). AI-generated and manually authored flows share this exact
model — there is no parallel "ai_flows" schema; `source` on a version is
just a provenance label ("manual" | "ai_generated" | ...), never a branch
in the data model.

Lifecycle: DRAFT -> IN_REVIEW -> APPROVED -> ACTIVE -> RETIRED, plus
IN_REVIEW -> DRAFT (rejected back for rework). Enforced here via
`ALLOWED_TRANSITIONS`, the same "one lookup dict, no DB round-trip to
validate the rule" pattern as core/assurance_engine.py's
`ALLOWED_TRANSITIONS` and core/capability_gate.py's ceiling computation.

Content-freeze rule: a DRAFT version's content fields may be updated in
place (still being authored — nothing citable exists yet). The instant a
version leaves DRAFT (submitted for review), its content is frozen — any
further change is a NEW version row referencing the frozen one via
`previous_version_id`, never an in-place edit. This module is the only
intended caller of core/database.py's automation_flow_* write functions,
so the freeze rule and the transition graph are enforced in exactly one
place (see `create_new_draft_from`, which is both "propose a content
change" and "roll back to an older approved version" — the plan explicitly
asks for rollback to be the same kind of new, controlled transition as any
other content change, never an in-place revert).

RBAC is NOT enforced here — this module has no FastAPI/request context.
The caller (an app.py route, when 3.5 wires one) is responsible for
checking `core/rbac.py`'s `Permission.APPROVE_AUTOMATION` before calling
`approve_version`/`reject_version`, exactly like Packet 2.2's
environment-profile approval routes check it before calling
`db.approve_environment_profile`. Every transition that changes state is
audited via core/audit.py (GOVERNANCE domain) — best-effort, never blocking
the transition itself, matching core/audit.py's own "never raises into the
caller" contract.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import core.automation_object_repository as object_repo
import core.database as db
from core.audit import AuditEvent, audit_log

logger = logging.getLogger(__name__)

STATUS_DRAFT = "DRAFT"
STATUS_IN_REVIEW = "IN_REVIEW"
STATUS_APPROVED = "APPROVED"
STATUS_ACTIVE = "ACTIVE"
STATUS_RETIRED = "RETIRED"

ALL_STATUSES = frozenset({STATUS_DRAFT, STATUS_IN_REVIEW, STATUS_APPROVED, STATUS_ACTIVE, STATUS_RETIRED})

# Maps current status -> set of statuses a single transition() call may move
# to. Rollback and "propose a content change" are NOT transitions of an
# existing row — they create a brand new DRAFT version instead (see
# create_new_draft_from), so they don't appear here.
ALLOWED_TRANSITIONS: Dict[str, frozenset] = {
    STATUS_DRAFT: frozenset({STATUS_IN_REVIEW}),
    STATUS_IN_REVIEW: frozenset({STATUS_APPROVED, STATUS_DRAFT}),  # DRAFT = rejected back for rework
    STATUS_APPROVED: frozenset({STATUS_ACTIVE}),
    STATUS_ACTIVE: frozenset({STATUS_RETIRED}),
    STATUS_RETIRED: frozenset(),
}

_TIMESTAMP_FIELD_FOR_STATUS = {
    STATUS_IN_REVIEW: "submitted_at",
    STATUS_APPROVED: "approved_at",
    STATUS_ACTIVE: "activated_at",
    STATUS_RETIRED: "retired_at",
}


class InvalidTransitionError(ValueError):
    pass


class VersionNotEditableError(ValueError):
    pass


class LibraryReadinessNotMetError(ValueError):
    """Wave 3 Packet 1D (ADR-082) — raised only for a version that carries
    library lineage (core/flow_scenario_lineage.py) and fails one of the
    readiness checks gated at this transition boundary. Never raised for a
    manually-authored or KB-drafted version — see submit_for_review/
    activate_version below, both of which check `applicable` first."""
    def __init__(self, message: str, blocking_reasons: Optional[List[str]] = None):
        super().__init__(message)
        self.blocking_reasons = blocking_reasons or []


def validate_transition(current_status: str, new_status: str) -> bool:
    """Pure function — no DB. True if a version currently in
    `current_status` may transition directly to `new_status`."""
    return new_status in ALLOWED_TRANSITIONS.get(current_status, frozenset())


async def create_flow(project_id: int, name: str, module: str, created_by: int) -> dict:
    return await db.create_automation_flow(project_id, name, module, created_by)


async def create_initial_draft(
    project_id: int, flow_id: int, created_by: int,
    steps: Optional[list] = None, object_refs: Optional[list] = None,
    locator_candidates: Optional[list] = None, test_data_refs: Optional[list] = None,
    environment_binding: Optional[dict] = None, preconditions: Optional[list] = None,
    assertions: Optional[list] = None, recovery_policy: Optional[dict] = None,
    source: str = "manual",
) -> dict:
    """version_number=1, no previous_version_id — the first version of a
    brand-new flow. For a rollback or a content change to an EXISTING flow,
    use create_new_draft_from instead.

    Ownership check is required here: unlike create_new_draft_from (which
    derives flow_id from a project-scoped get_flow_version lookup and so
    gets tenant-scoping for free), this function takes a raw caller-supplied
    flow_id. Without this check a caller could pass another project's
    flow_id and successfully insert a version row into it — an independent
    review caught this as a real cross-tenant write gap (project_id and
    flow_id were never cross-checked against each other)."""
    if await db.get_automation_flow(project_id, flow_id) is None:
        raise ValueError(f"flow {flow_id} not found in project {project_id}")
    version = await db.insert_flow_version(
        flow_id=flow_id, project_id=project_id, version_number=1, previous_version_id=None,
        steps=steps or [], object_refs=object_refs or [], locator_candidates=locator_candidates or [],
        test_data_refs=test_data_refs or [], environment_binding=environment_binding or {},
        preconditions=preconditions or [], assertions=assertions or [], recovery_policy=recovery_policy or {},
        source=source, created_by=created_by,
    )
    audit_log(AuditEvent.AUTOMATION_FLOW_VERSION_CREATE, user_id=created_by, project_id=str(project_id),
              resource_id=str(version["id"]), metadata={"flow_id": flow_id, "version_number": 1, "based_on": None})
    return version


async def create_new_draft_from(
    project_id: int, base_version_id: int, created_by: int, source: str = "manual",
    **content_overrides: Any,
) -> dict:
    """The single mechanism for BOTH "propose a content change" and
    "roll back to an older approved version" — both are, structurally, the
    same operation: clone an existing version's content into a brand-new
    DRAFT version that references the one it was cloned from. Rolling back
    to version 3 when version 7 is ACTIVE is just create_new_draft_from(...,
    base_version_id=<version 3's id>) — the new draft still goes through
    the normal DRAFT -> IN_REVIEW -> APPROVED -> ACTIVE review cycle, never
    an in-place revert of version 7 or a resurrection of version 3's row.

    `base_version_id` may be ANY existing version of the flow (not just the
    currently-ACTIVE one) — that's what makes rollback and "branch off an
    old approved version" the same call. Any field in `content_overrides`
    replaces the corresponding field from the base version; omitted fields
    are carried forward unchanged.
    """
    base = await db.get_flow_version(project_id, base_version_id)
    if not base:
        raise ValueError(f"base version {base_version_id} not found in project {project_id}")

    versions = await db.list_flow_versions(project_id, base["flow_id"])
    next_version_number = max((v["version_number"] for v in versions), default=0) + 1

    content_fields = (
        "steps", "object_refs", "locator_candidates", "test_data_refs",
        "environment_binding", "preconditions", "assertions", "recovery_policy",
    )
    content = {f: content_overrides.get(f, base[f]) for f in content_fields}

    # Wave 3 Packet 1D (ADR-082) — if the base version carries OTM Scenario
    # Library lineage, copy it onto the new draft in the SAME transaction as
    # the version insert (independent-review finding #4: lineage
    # preservation lives in this service function, not only in the app.py
    # route that happens to call it — any caller of create_new_draft_from
    # gets it for free). A manually-authored/KB-drafted base version has no
    # lineage row, so lineage_fields stays None and the clone is unaffected.
    import core.flow_scenario_lineage as scenario_lineage
    base_lineage = await scenario_lineage.get_lineage(project_id, base_version_id)
    lineage_fields = None
    if base_lineage:
        lineage_fields = {
            "project_id": project_id, "flow_id": base["flow_id"], "created_by": created_by,
            **scenario_lineage.build_lineage_fields_for_copy(base_lineage),
        }

    version = await db.insert_flow_version_with_lineage_copy(
        flow_id=base["flow_id"], project_id=project_id, version_number=next_version_number,
        previous_version_id=base["id"], source=source, created_by=created_by,
        lineage_fields=lineage_fields, **content,
    )
    audit_log(AuditEvent.AUTOMATION_FLOW_VERSION_CREATE, user_id=created_by, project_id=str(project_id),
              resource_id=str(version["id"]),
              metadata={"flow_id": base["flow_id"], "version_number": next_version_number, "based_on": base["id"]})
    return version


async def update_draft_content(project_id: int, version_id: int, actor_id: int, **content_fields: Any) -> dict:
    """Edits a DRAFT version's content in place — only legal while the
    version is still DRAFT (nothing has reviewed it yet). Once a version
    leaves DRAFT, use create_new_draft_from to propose the change as a new
    version instead."""
    current = await db.get_flow_version(project_id, version_id)
    if not current:
        raise ValueError(f"version {version_id} not found in project {project_id}")
    if current["status"] != STATUS_DRAFT:
        raise VersionNotEditableError(
            f"version {version_id} is {current['status']}, not DRAFT — its content is frozen; "
            f"use create_new_draft_from to propose a change instead"
        )
    updated = await db.update_draft_version_content(project_id, version_id, **content_fields)
    if updated is None:
        # Lost a race against a concurrent transition out of DRAFT — the
        # WHERE status='DRAFT' clause in db.update_draft_version_content is
        # the defense-in-depth layer that catches this.
        raise VersionNotEditableError(f"version {version_id} left DRAFT before this update committed")
    return updated


async def _transition(project_id: int, version_id: int, new_status: str, actor_id: int,
                       event: AuditEvent, extra_meta: Optional[dict] = None) -> dict:
    current = await db.get_flow_version(project_id, version_id)
    if not current:
        raise ValueError(f"version {version_id} not found in project {project_id}")
    if not validate_transition(current["status"], new_status):
        raise InvalidTransitionError(f"{current['status']} -> {new_status} is not an allowed transition")
    updated = await db.update_flow_version_status(
        project_id, version_id, new_status, actor_id,
        timestamp_field=_TIMESTAMP_FIELD_FOR_STATUS.get(new_status),
    )
    if updated is None:
        raise InvalidTransitionError(f"version {version_id} changed status before this transition committed")
    meta = {"flow_id": current["flow_id"], "from_status": current["status"], "to_status": new_status}
    if extra_meta:
        meta.update(extra_meta)
    audit_log(event, user_id=actor_id, project_id=str(project_id), resource_id=str(version_id), metadata=meta)
    return updated


async def submit_for_review(project_id: int, version_id: int, actor_id: int) -> dict:
    """Validates object_refs (Packet 3.3's object repository) BEFORE the
    status transition — a DRAFT is allowed to carry unresolved/placeholder
    object references while still being authored, but by the time review
    starts every reference must point at a real, same-project object. This
    is the packet 3.3 exit-proof's 'invalid or cross-project object
    reference fails' check, applied at this natural checkpoint rather than
    on every in-place DRAFT edit (which would block normal work-in-progress
    authoring)."""
    current = await db.get_flow_version(project_id, version_id)
    if not current:
        raise ValueError(f"version {version_id} not found in project {project_id}")
    if current["object_refs"]:
        await object_repo.validate_object_refs(project_id, current["object_refs"])

    # Wave 3 Packet 1D (ADR-082) — a version with no library lineage
    # (manually-authored, KB-drafted) is entirely unaffected: applicable
    # is False and this block is a no-op. Uses submit_blocking_reasons
    # ONLY (independent-review finding #5) — a submit failure must never
    # cite an activation-only requirement (locator gaps, object references,
    # environment profile), even though evaluate_readiness computes both.
    import core.flow_scenario_lineage as scenario_lineage
    readiness = await scenario_lineage.evaluate_readiness(project_id, version_id)
    if readiness["applicable"] and not readiness["ready_for_submit"]:
        raise LibraryReadinessNotMetError(
            f"version {version_id} is not ready for review: {'; '.join(readiness['submit_blocking_reasons'])}",
            blocking_reasons=readiness["submit_blocking_reasons"],
        )

    return await _transition(project_id, version_id, STATUS_IN_REVIEW, actor_id,
                              AuditEvent.AUTOMATION_FLOW_VERSION_SUBMIT)


async def approve_version(project_id: int, version_id: int, approver_id: int) -> dict:
    """Caller (the route layer) must already have checked
    Permission.APPROVE_AUTOMATION — this function does not, since it has no
    request context (see module docstring)."""
    return await _transition(project_id, version_id, STATUS_APPROVED, approver_id,
                              AuditEvent.AUTOMATION_FLOW_VERSION_APPROVE)


async def reject_version(project_id: int, version_id: int, approver_id: int, reason: str = "") -> dict:
    return await _transition(project_id, version_id, STATUS_DRAFT, approver_id,
                              AuditEvent.AUTOMATION_FLOW_VERSION_REJECT, extra_meta={"reason": reason})


async def activate_version(project_id: int, version_id: int, actor_id: int) -> dict:
    """Retires any currently-ACTIVE version of the same flow first, so at
    most one version is ever ACTIVE at a time — an execution runtime that
    resolves 'the active version of flow X' never finds two candidates.

    Known, accepted gap (flagged by independent review, not silently
    fixed): the retire and the activate below are two separate commits, not
    one transaction — each `_transition` call opens and commits its own
    connection. A process crash between the two leaves the flow with ZERO
    active versions (never two, since retirement always happens first) —
    this is a narrow window, not typical of an ordinary approval action,
    and 3.3/3.6's runtime resolution should treat "no active version" as a
    recoverable state (re-activate the intended version) rather than
    assuming activation is atomic. A single-transaction rewrite is
    straightforward if this proves to matter operationally."""
    current = await db.get_flow_version(project_id, version_id)
    if not current:
        raise ValueError(f"version {version_id} not found in project {project_id}")

    # Wave 3 Packet 1D (ADR-082) — same conditional guard as
    # submit_for_review above; a no-op for any version with no library
    # lineage. Fails closed (before any retirement/activation commits).
    # ready_for_activate already requires BOTH submit and activate
    # readiness (independent-review finding #5 — a version can be edited
    # again after approval via create_new_draft_from, so submit readiness
    # is re-checked here rather than assumed from the state machine); the
    # error message surfaces reasons from both dimensions since either can
    # be why activation is blocked.
    import core.flow_scenario_lineage as scenario_lineage
    readiness = await scenario_lineage.evaluate_readiness(project_id, version_id)
    if readiness["applicable"] and not readiness["ready_for_activate"]:
        combined_reasons = readiness["submit_blocking_reasons"] + readiness["activate_blocking_reasons"]
        raise LibraryReadinessNotMetError(
            f"version {version_id} is not ready for activation: {'; '.join(combined_reasons)}",
            blocking_reasons=combined_reasons,
        )

    prior_active = await db.get_active_flow_version(project_id, current["flow_id"])
    if prior_active and prior_active["id"] != version_id:
        await _transition(project_id, prior_active["id"], STATUS_RETIRED, actor_id,
                           AuditEvent.AUTOMATION_FLOW_VERSION_RETIRE,
                           extra_meta={"superseded_by": version_id})
    return await _transition(project_id, version_id, STATUS_ACTIVE, actor_id,
                              AuditEvent.AUTOMATION_FLOW_VERSION_ACTIVATE)


async def retire_version(project_id: int, version_id: int, actor_id: int) -> dict:
    return await _transition(project_id, version_id, STATUS_RETIRED, actor_id,
                              AuditEvent.AUTOMATION_FLOW_VERSION_RETIRE)


async def get_flow(project_id: int, flow_id: int) -> Optional[dict]:
    return await db.get_automation_flow(project_id, flow_id)


async def list_flows(project_id: int) -> List[dict]:
    return await db.list_automation_flows(project_id)


async def get_version(project_id: int, version_id: int) -> Optional[dict]:
    return await db.get_flow_version(project_id, version_id)


async def get_version_history(project_id: int, flow_id: int) -> List[dict]:
    """Newest version_number first — mirrors core/assurance_engine.py's
    get_history ordering convention."""
    return await db.list_flow_versions(project_id, flow_id)


async def compare_versions(project_id: int, version_id_a: int, version_id_b: int) -> Dict[str, Any]:
    """Pure diff over the two versions' content fields — no mutation. Used
    by 3.5's version-comparison UI; kept here (not in the frontend) so the
    comparison logic isn't duplicated once a second surface needs it (e.g.
    an API consumer or a future CLI)."""
    a = await db.get_flow_version(project_id, version_id_a)
    b = await db.get_flow_version(project_id, version_id_b)
    if not a or not b:
        raise ValueError("one or both versions not found in this project")
    if a["flow_id"] != b["flow_id"]:
        raise ValueError("versions belong to different flows — comparison is only meaningful within one flow")
    content_fields = (
        "steps", "object_refs", "locator_candidates", "test_data_refs",
        "environment_binding", "preconditions", "assertions", "recovery_policy",
    )
    diff = {f: {"a": a[f], "b": b[f], "changed": a[f] != b[f]} for f in content_fields}
    return {
        "flow_id": a["flow_id"],
        "version_a": {"id": a["id"], "version_number": a["version_number"], "status": a["status"]},
        "version_b": {"id": b["id"], "version_number": b["version_number"], "status": b["status"]},
        "fields": diff,
        "any_changed": any(d["changed"] for d in diff.values()),
    }
