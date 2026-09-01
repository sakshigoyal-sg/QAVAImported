"""
Wave 3 Packet 1D (ADR-082) — durable lineage between an automation_flow_version
and the governed library content it was generated from, plus the readiness
evaluator built on top of it.

Deliberately generic at the module/table level (`source_kind` discriminator,
default 'OTM_SCENARIO_LIBRARY') even though the OTM Scenario Library is the
only writer today — see core/otm_scenario_library.py's
build_scenario_query_text()/classify_scenario_readiness() for the OTM-specific
half of this bridge.

Nothing in this module changes core/automation_flow_engine.py's behavior for
a version with no lineage row: evaluate_readiness() returns
{"applicable": False} immediately for those, and both call sites in
automation_flow_engine.py (submit_for_review/activate_version) only enforce
anything when applicable is True. A manually-authored or KB-drafted flow is
completely unaffected by this module's existence.

Post-approval correctness pass (independent review, same ADR): generation and
lineage persistence are now one atomic DB transaction (persist_generated_
version, backed by core.database.update_draft_steps_with_lineage — see
finding #1), regeneration against an already-lineaged version is rejected
outright rather than silently replacing steps (LineageAlreadyExistsError,
ADR-082 Option A — finding #2), readiness fails closed on malformed/missing
step governance metadata instead of treating it as safe (finding #3), submit
and activate now carry separate blocking-reason lists so a submit failure
never cites an activation-only requirement while activation still requires
both (finding #5), and an OTM-derived version with UI steps but zero object
references is never activation-ready (finding #6).
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

import aiosqlite

import core.database as db


class LineageAlreadyExistsError(ValueError):
    """ADR-082 Option A (independent-review finding #2): a version that
    already carries scenario-library lineage rejects a second generation
    request outright — regeneration is not supported in this packet. Raised
    by persist_generated_version() when core.database's atomic insert hits
    the schema's UNIQUE(version_id) constraint; because that insert shares
    one transaction with the steps UPDATE, the steps are guaranteed
    unchanged when this is raised (the whole transaction rolled back)."""


# ── Step governance validation (finding #3: fail closed) ────────────────────

# Every action type FB_ACTIONS (static/pages/flow-builder.js) currently
# offers is a browser-UI action — none of them legitimately skip locator
# resolution. This set is where a future non-UI/API step type (e.g. a REST
# call, a wait-for-webhook step) would be added to legitimately exempt itself
# from needing needs_locator_resolution — an explicit, validated exemption,
# never inferred from a step simply missing the field.
NON_LOCATOR_ACTION_TYPES: frozenset = frozenset()

_VALID_SOURCE_TYPES = frozenset({"KB_REUSE", "GROUNDED_AI", "MANUAL"})


def _step_governance_errors(step: dict) -> List[str]:
    """Pure. Returns a list of human-readable defects — empty means the
    step's governance metadata is well-formed (not that the step is
    reviewed/resolved, just that those fields can be trusted at face
    value). A step failing this is NEVER treated as reviewed or
    locator-resolved, regardless of what its fields literally say —
    see _step_is_reviewed / _step_needs_locator below."""
    errors: List[str] = []
    rr = step.get("review_required")
    if not isinstance(rr, bool):
        errors.append(f"review_required missing or not boolean (got {rr!r})")
    action = step.get("action")
    if action not in NON_LOCATOR_ACTION_TYPES:
        nlr = step.get("needs_locator_resolution")
        if not isinstance(nlr, bool):
            errors.append(f"needs_locator_resolution missing or not boolean (got {nlr!r})")
    st = step.get("source_type")
    if not isinstance(st, str) or st not in _VALID_SOURCE_TYPES:
        errors.append(f"source_type missing or invalid (got {st!r})")
    conf = step.get("confidence")
    if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not (0.0 <= conf <= 1.0):
        errors.append(f"confidence missing or invalid (got {conf!r})")
    return errors


def _step_is_reviewed(step: dict, governance_errors: List[str]) -> bool:
    """Fail-closed: a governance error means review_required's literal
    value cannot be trusted, so the step always counts as still requiring
    review — never as safely reviewed, even if review_required says
    False."""
    if governance_errors:
        return False
    return step.get("review_required") is False


def _coerce_steps(raw: Any) -> "tuple[List[dict], List[str]]":
    """Fail-closed step-list validation (final-pass correctness fix): a
    version's `steps` field is caller-controlled JSON (a DRAFT can be
    PATCHed directly), so evaluate_readiness must never assume it's a
    well-formed list of dicts. Returns (steps, shape_errors) where `steps`
    is ALWAYS a list of dicts — a non-dict item is replaced with `{}` so
    every downstream per-step check (which calls .get() on each step) can
    never raise AttributeError/TypeError, and `{}` fails
    _step_governance_errors on all four fields, so it's automatically
    treated as malformed rather than silently skipped. `shape_errors`
    names anything invalid about the raw shape itself (not a list at all,
    or containing a non-object entry) as its own readiness signal."""
    errors: List[str] = []
    if not isinstance(raw, list):
        errors.append(f"steps is not a list (got {type(raw).__name__})")
        return [], errors
    coerced: List[dict] = []
    for i, item in enumerate(raw):
        if isinstance(item, dict):
            coerced.append(item)
        else:
            errors.append(f"step {i + 1} is not a valid step object (got {type(item).__name__})")
            coerced.append({})
    return coerced, errors


def _step_needs_locator(step: dict, governance_errors: List[str]) -> bool:
    """Fail-closed counterpart for locator resolution. A step whose action
    type is explicitly exempt (NON_LOCATOR_ACTION_TYPES) never needs
    locator resolution, governance errors or not — that exemption is a
    property of the step TYPE, not of whether its fields happen to be
    well-formed."""
    action = step.get("action")
    if action in NON_LOCATOR_ACTION_TYPES:
        return False
    if governance_errors:
        return True
    return bool(step.get("needs_locator_resolution"))


# ── Pure field-mapping helpers, shared by the atomic persist paths below ────

def build_lineage_fields(scenario: dict, collection: dict, generation_result: dict) -> Dict[str, Any]:
    """Pure — no I/O. Maps a freshly-generated scenario/collection/
    generation_result triple onto the exact keyword arguments
    core.database's lineage INSERT needs (minus version_id/project_id/
    flow_id/created_by, which the caller supplies separately since they're
    about identity/authorship, not content)."""
    coverage = generation_result.get("coverage") or {}
    return {
        "collection_id": collection["id"],
        "collection_key": collection["collection_key"],
        "content_hash": collection.get("content_hash", "") or "",
        "canonical_id": scenario["canonical_id"],
        "scenario_title": scenario.get("title") or scenario["canonical_id"],
        "source_snapshot_hash": scenario.get("source_snapshot_hash", "") or "",
        "oracle_source_refs": scenario.get("oracle_source_refs") or [],
        "source_maturity": scenario.get("source_maturity", "") or "",
        "ai_functional_review_status": scenario.get("ai_functional_review_status", "") or "",
        "automation_design_classification": scenario.get("automation_design_classification", "") or "",
        "generation_outcome": generation_result.get("outcome", "") or "",
        "warnings": generation_result.get("warnings") or [],
        "coverage": coverage,
    }


def build_lineage_fields_for_copy(base_lineage: dict) -> Dict[str, Any]:
    """Pure — no I/O. Maps an existing lineage row onto the same keyword
    shape build_lineage_fields produces, for cloning onto a new version."""
    return {
        "collection_id": base_lineage["collection_id"],
        "collection_key": base_lineage["collection_key"],
        "content_hash": base_lineage["content_hash"],
        "canonical_id": base_lineage["canonical_id"],
        "scenario_title": base_lineage["scenario_title"],
        "source_snapshot_hash": base_lineage["source_snapshot_hash"],
        "oracle_source_refs": base_lineage["oracle_source_refs"],
        "source_maturity": base_lineage["source_maturity"],
        "ai_functional_review_status": base_lineage["ai_functional_review_status"],
        "automation_design_classification": base_lineage["automation_design_classification"],
        "generation_outcome": base_lineage["generation_outcome"],
        "warnings": base_lineage["warnings"],
        "coverage": base_lineage["coverage"],
        "source_kind": base_lineage["source_kind"],
    }


async def persist_generated_version(
    project_id: int, version_id: int, flow_id: int, steps: list,
    scenario: dict, collection: dict, generation_result: dict, actor_id: int,
) -> Dict[str, Any]:
    """The single atomic operation for the generate-from-otm-scenario route
    (independent-review finding #1): validates the target version is still
    DRAFT and writes the generated steps AND the lineage row together,
    committing only when both succeed (core.database.
    update_draft_steps_with_lineage — one connection, one commit).

    Raises core.automation_flow_engine.VersionNotEditableError if the
    version left DRAFT before this call (lost a race). Raises
    LineageAlreadyExistsError (ADR-082 Option A, finding #2) if the version
    already has lineage — the steps UPDATE in that case never commits
    either, since it shares the failed transaction."""
    import core.automation_flow_engine as flow_engine

    version = await flow_engine.get_version(project_id, version_id)
    if not version or version["flow_id"] != flow_id:
        raise ValueError(
            f"version {version_id} does not belong to flow {flow_id} in project {project_id}"
        )

    lineage_fields = build_lineage_fields(scenario, collection, generation_result)
    full_fields = {
        "project_id": project_id, "flow_id": flow_id, "created_by": actor_id,
        **lineage_fields,
    }
    try:
        updated_version = await db.update_draft_steps_with_lineage(
            project_id, version_id, steps, full_fields,
        )
    except aiosqlite.IntegrityError as e:
        # Final-pass correctness fix: don't translate EVERY IntegrityError
        # into "regeneration rejected" — only the genuine UNIQUE(version_id)
        # lineage conflict. The failed INSERT's own transaction rolled back
        # (core.database.update_draft_steps_with_lineage's except-clause),
        # so checking "does a lineage row exist for this version NOW" is a
        # Python-version-independent, message-wording-independent way to
        # confirm it really is that conflict: a row can only be present
        # here because something else committed it before our attempt (this
        # request's own earlier success is impossible — we're still inside
        # the first attempt — so it's either a pre-existing row or a
        # concurrent winner). Any other IntegrityError (e.g. a future FK
        # violation) leaves no such row and is re-raised unchanged, so it
        # surfaces as a real 500, not a misleading 409.
        if await get_lineage(project_id, version_id) is not None:
            raise LineageAlreadyExistsError(
                f"version {version_id} already has scenario-library lineage; "
                f"regeneration is not supported — create a new draft instead"
            ) from e
        raise

    if updated_version is None:
        raise flow_engine.VersionNotEditableError(
            f"version {version_id} left DRAFT before this update committed"
        )

    lineage = await get_lineage(project_id, version_id)
    return {"version": updated_version, "lineage": lineage}


async def record_lineage(
    project_id: int, flow_id: int, version_id: int, scenario: dict, collection: dict,
    generation_result: dict, actor_id: int,
) -> dict:
    """Standalone lineage-only insert (own transaction) — used by test
    fixtures that need lineage attached without going through the full
    generate-from-otm-scenario route, and by any other direct/manual
    attach call. NOT used by the production route anymore (see
    persist_generated_version, which makes the steps-write and this insert
    one atomic operation) — kept because it is still a legitimate, simply
    non-atomic-with-content-write operation on its own."""
    import core.automation_flow_engine as flow_engine

    version = await flow_engine.get_version(project_id, version_id)
    if not version or version["flow_id"] != flow_id:
        raise ValueError(
            f"version {version_id} does not belong to flow {flow_id} in project {project_id}"
        )

    fields = build_lineage_fields(scenario, collection, generation_result)
    return await db.insert_flow_version_lineage(
        version_id=version_id, project_id=project_id, flow_id=flow_id, created_by=actor_id, **fields,
    )


async def get_lineage(project_id: int, version_id: int) -> Optional[dict]:
    return await db.get_flow_version_lineage(project_id, version_id)


async def copy_lineage_if_exists(
    project_id: int, base_version_id: int, new_version_id: int, actor_id: int,
) -> Optional[dict]:
    """Standalone lineage-copy (own transaction) — kept for direct/manual
    use and tests. Production cloning (core.automation_flow_engine::
    create_new_draft_from) no longer calls this: it now writes the cloned
    version and its lineage copy atomically via
    core.database.insert_flow_version_with_lineage_copy, so lineage
    preservation lives in the service/repository lifecycle rather than
    depending on a second, separately-committed call (independent-review
    finding #4)."""
    base_lineage = await get_lineage(project_id, base_version_id)
    if not base_lineage:
        return None
    fields = build_lineage_fields_for_copy(base_lineage)
    return await db.insert_flow_version_lineage(
        version_id=new_version_id, project_id=project_id, flow_id=base_lineage["flow_id"],
        created_by=actor_id, **fields,
    )


async def evaluate_readiness(project_id: int, version_id: int) -> Dict[str, Any]:
    """The one place library-derived readiness is computed — called from
    both the generate-from-otm-scenario route (for its response) and the
    submit_for_review/activate_version transition boundary in
    core/automation_flow_engine.py (for enforcement). Step-level counts
    are always recomputed from the version's CURRENT content, never
    trusted from the lineage snapshot — a human may have customized (or
    PATCHed) steps since generation, and a malformed/incomplete step is
    never interpreted as reviewed/resolved (finding #3 — see
    _step_governance_errors/_step_is_reviewed/_step_needs_locator above).
    Everything else (functional_review_status, scenario_classification,
    oracle_source provenance) is read from the lineage row's
    generation-time snapshot, matching core/otm_scenario_library.py's own
    'resolved once, never a live join' precedent for scenario data.

    Returns separate submit_blocking_reasons / activate_blocking_reasons
    (finding #5) — a submit failure never cites an activation-only
    requirement, and activation requires BOTH ready_for_submit AND
    ready_for_activate, even though the normal state machine already
    implies an earlier successful submission (steps can be edited again
    after approval via create_new_draft_from, so re-checking both at
    activate time is not redundant)."""
    import core.automation_flow_engine as flow_engine
    import core.automation_object_repository as object_repo
    import core.otm_scenario_library as otm_lib

    lineage = await get_lineage(project_id, version_id)
    if not lineage:
        return {"applicable": False}

    version = await flow_engine.get_version(project_id, version_id)
    raw_steps = (version or {}).get("steps")
    steps, step_shape_errors = _coerce_steps(raw_steps)

    coverage = lineage.get("coverage") or {}
    unresolved_action_count = int(coverage.get("unresolved") or 0)

    step_governance_errors: List[List[str]] = [_step_governance_errors(s) for s in steps]
    malformed_step_indices = [i for i, errs in enumerate(step_governance_errors) if errs]
    steps_requiring_review = sum(
        1 for i, s in enumerate(steps) if not _step_is_reviewed(s, step_governance_errors[i])
    )
    locator_resolution_gap_count = sum(
        1 for i, s in enumerate(steps) if _step_needs_locator(s, step_governance_errors[i])
    )

    object_ref_ids = (version or {}).get("object_refs") or []
    object_reference_validation: Dict[str, Any] = {"valid": True, "error": None}
    try:
        await object_repo.validate_object_refs(project_id, object_ref_ids)
    except object_repo.ObjectReferenceError as e:
        object_reference_validation = {"valid": False, "error": str(e)}

    overlay = await otm_lib.get_project_overlay(project_id, lineage["collection_id"])
    project_overlay_present = bool(overlay.get("overlay"))

    environment_binding = (version or {}).get("environment_binding") or {}
    profile_name = environment_binding.get("profile_name") if isinstance(environment_binding, dict) else None
    environment_binding_present = bool(profile_name)
    environment_profile_approved_active = False
    if profile_name:
        profile = await db.get_environment_profile_by_name(project_id, profile_name)
        if profile:
            not_expired = not profile.get("approval_expires_at") or profile["approval_expires_at"] > time.time()
            environment_profile_approved_active = bool(
                profile.get("is_active") and profile.get("approval_owner_id") and not_expired
            )

    oracle_source_provenance_present = bool(lineage.get("oracle_source_refs"))

    # finding #6 — an OTM-derived version whose steps include any browser-UI
    # action (i.e. not in NON_LOCATOR_ACTION_TYPES — today that's every
    # step, since the set is empty) needs at least one bound object
    # reference before it can activate; a browser flow with zero object
    # references has nothing to execute against.
    has_ui_steps = any(s.get("action") not in NON_LOCATOR_ACTION_TYPES for s in steps)
    object_refs_required_but_missing = has_ui_steps and not object_ref_ids

    submit_blocking_reasons: List[str] = []
    # Final-pass correctness fix: an empty (or shape-invalid) step list is
    # never submission-ready, regardless of generation-time coverage — a
    # version that HAD unresolved==0 at generation time can still be
    # PATCHed down to steps=[] afterward, and coverage is a snapshot that
    # says nothing about what the version currently contains. This is a
    # live inspection of `steps` (via _coerce_steps above), never the
    # lineage row's stored coverage.
    if not steps:
        submit_blocking_reasons.append("flow contains no executable steps")
    if step_shape_errors:
        submit_blocking_reasons.append(
            f"{len(step_shape_errors)} step-list defect(s) — {'; '.join(step_shape_errors)}"
        )
    if unresolved_action_count:
        submit_blocking_reasons.append(f"{unresolved_action_count} action(s) unresolved from scenario generation")
    if malformed_step_indices:
        detail = "; ".join(
            f"step {i + 1}: {', '.join(step_governance_errors[i])}" for i in malformed_step_indices
        )
        submit_blocking_reasons.append(f"{len(malformed_step_indices)} step(s) have missing/invalid governance metadata ({detail})")
    if steps_requiring_review:
        submit_blocking_reasons.append(f"{steps_requiring_review} step(s) still require review")

    ready_for_submit = not submit_blocking_reasons

    activate_blocking_reasons: List[str] = []
    if locator_resolution_gap_count:
        activate_blocking_reasons.append(f"{locator_resolution_gap_count} step(s) need locator resolution")
    if not object_reference_validation["valid"]:
        activate_blocking_reasons.append(f"object reference invalid: {object_reference_validation['error']}")
    if object_refs_required_but_missing:
        activate_blocking_reasons.append(
            "no object reference bound — this version has browser UI step(s) with no bound object "
            "reference; at least one is required before activation"
        )
    if not environment_binding_present:
        activate_blocking_reasons.append("no environment profile bound to this draft")
    elif not environment_profile_approved_active:
        activate_blocking_reasons.append(f"environment profile '{profile_name}' is not active/approved")

    # Activation requires BOTH readiness dimensions — a version can be
    # edited again after approval (create_new_draft_from), so ready_for_
    # submit is re-checked here rather than assumed from the state machine.
    ready_for_activate = ready_for_submit and not activate_blocking_reasons

    return {
        "applicable": True,
        "functional_review_status": lineage["ai_functional_review_status"],
        "scenario_classification": lineage["automation_design_classification"],
        "unresolved_action_count": unresolved_action_count,
        "malformed_step_count": len(malformed_step_indices),
        "steps_requiring_review": steps_requiring_review,
        "locator_resolution_gap_count": locator_resolution_gap_count,
        "object_reference_validation": object_reference_validation,
        "project_overlay_present": project_overlay_present,
        "environment_binding_present": environment_binding_present,
        "environment_profile_approved_active": environment_profile_approved_active,
        "oracle_source_provenance_present": oracle_source_provenance_present,
        "ready_for_submit": ready_for_submit,
        "ready_for_activate": ready_for_activate,
        "submit_blocking_reasons": submit_blocking_reasons,
        "activate_blocking_reasons": activate_blocking_reasons,
        # Backward-compat combined view — existing frontend rendering
        # (_fbLineageStatusHtml) reads this; new callers should prefer the
        # two split lists above per finding #5.
        "blocking_reasons": submit_blocking_reasons + activate_blocking_reasons,
    }
