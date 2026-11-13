"""
Wave 3 Packet 1G (ADR-085) — the human-reviewed path from a completed
Release Impact Analysis job's regression predictions to a real, executable
`automation_suite`, plus the durable lineage record of that approval.

Mirrors core/flow_scenario_lineage.py's structure (Packet 1D, ADR-082) on
purpose: a preview/build step that persists nothing, an approve step that
re-validates and writes atomically, and a typed "already exists" error
raised only after confirming the actual conflict — never a broad
except-and-guess. The two differences from that packet's problem shape:

1. Idempotency here is content-aware, not merely presence-aware.
   UNIQUE(impact_job_id) alone only proves "a suite already exists for this
   job" — it says nothing about whether a RETRY of the exact same reviewed
   selection should succeed (200, same suite) or a genuinely DIFFERENT
   selection against the same job should be rejected (409, pointing at the
   suite that already exists). preview_hash/selected_ids_hash exist so that
   comparison can be made without re-deriving intent from scratch.
2. The source data (RegressionPredictor's candidate list) is genuinely
   time-varying — an executable_test_definitions row a reviewer saw as
   ACTIVE in the preview can be superseded by a completely unrelated
   approval workflow before they click Approve. approve_regression_suite()
   re-resolves everything at commit time (core.database.
   create_regression_suite_with_lineage does this inside the SAME
   transaction as the suite insert) rather than trusting the preview's
   snapshot — a stale preview fails closed (StalePreviewError -> 409),
   never silently substitutes a different definition id/version than the
   reviewer actually saw.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from typing import Any, Dict, List, Optional

import aiosqlite

import core.database as db
from core.regression_predictor import RegressionPredictor


class RegressionSuiteAlreadyExistsError(ValueError):
    """Raised by approve_regression_suite() when impact_job_id already has
    a lineage row whose preview_hash/selected_ids_hash do NOT match this
    request — i.e. a genuinely different selection is being approved for a
    job that was already actioned. `existing` carries the prior lineage row
    (dict) so the caller can return a 409 that identifies what already
    exists rather than a bare error."""

    def __init__(self, message: str, existing: dict):
        super().__init__(message)
        self.existing = existing


class StalePreviewMismatchError(ValueError):
    """Raised by approve_regression_suite() when the freshly-recomputed
    preview_hash no longer matches the hash the reviewer approved against
    — the candidate set, a risk score, or an executable-definition
    id/version changed since the preview was shown. The route maps this to
    409, never silently proceeds with a different set than was reviewed."""


def _canonical_json(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def compute_selected_ids_hash(tc_entity_ids: List[str]) -> str:
    return hashlib.sha256(_canonical_json(sorted(tc_entity_ids)).encode()).hexdigest()


def compute_approval_context_hash(name: str, description: str, tc_entity_ids: List[str]) -> str:
    """Follow-up review item #6 — selected_ids_hash alone proved two
    requests picked the same test cases, but said nothing about whether
    they also agreed on the suite's name/description. Without this, a
    caller resubmitting the exact same selection under a DIFFERENT name
    was silently treated as an identical retry, returning the ORIGINAL
    suite/name unchanged — which reads as if the new name had been
    applied when it was actually discarded. name/description are
    normalized (stripped) before hashing so pure whitespace differences
    don't force a spurious 409."""
    payload = {"name": (name or "").strip(), "description": (description or "").strip(),
               "selected_tc_entity_ids": sorted(tc_entity_ids)}
    return hashlib.sha256(_canonical_json(payload).encode()).hexdigest()


def _compute_preview_hash(preview: dict) -> str:
    """Deterministic hash over exactly the fields Packet 1G requirement #4
    names: impact job id + project id, candidate tc_entity_ids, risk/
    selection reasons, ACTIVE executable-definition ids+versions, the
    module/evidence context each candidate was matched from, and the
    manual-only/rejected classifications. Anything that changes any of
    these between preview and approve must change this hash, so approve's
    hash-mismatch check (Design §4 — stale preview -> 409) actually
    catches it."""
    payload = {
        "impact_job_id": preview["impact_job_id"],
        "project_id": preview["project_id"],
        "automation_ready": sorted(
            [{"tc_entity_id": c["tc_entity_id"], "executable_definition_id": c["executable_definition_id"],
              "executable_definition_version": c["executable_definition_version"],
              "risk_score": c["risk_score"], "reason": c["reason"], "source": c["source"],
              "module": c["module"]} for c in preview["automation_ready"]],
            key=lambda x: x["tc_entity_id"],
        ),
        "manual_only": sorted(
            [{"tc_entity_id": c["tc_entity_id"], "risk_score": c["risk_score"],
              "reason": c["reason"], "source": c["source"], "module": c["module"]}
             for c in preview["manual_only"]],
            key=lambda x: x["tc_entity_id"],
        ),
        # Follow-up review item #6 — lower_priority is real, reviewer-
        # visible response data (rendered in its own section on the review
        # page); a change in this list between preview and approve is just
        # as much a "the preview changed" signal as automation_ready/
        # manual_only changing, so it belongs in the hash too.
        "lower_priority": sorted(
            [{"tc_entity_id": c.get("tc_entity_id", ""), "risk_score": c.get("risk_score"),
              "reason": c.get("reason", ""), "source": c.get("source", ""), "module": c.get("module", "")}
             for c in preview.get("lower_priority", [])],
            key=lambda x: x["tc_entity_id"],
        ),
        "rejected": sorted(preview["rejected"], key=lambda x: x.get("tc_entity_id", "")),
    }
    return hashlib.sha256(_canonical_json(payload).encode()).hexdigest()


async def build_preview(analysis: dict, impact_job_id: str, project_id: int) -> dict:
    """Persists nothing. Runs the now-project-scoped RegressionPredictor,
    resolves every candidate against project-scoped ACTIVE
    executable_test_definitions (core.database.
    find_active_executable_definitions_for_tc_entities — the repository-
    boundary function, Packet 1G requirement #3/#5), and reports the
    funnel counts requirement #2 asks for separately rather than collapsed
    into one number. Also checks for and surfaces an already-existing
    lineage row for this job, so a caller can show "already promoted to
    suite X" instead of re-offering preview/approve."""
    # The predictor walks the knowledge graph with a burst of synchronous SQLite
    # queries per impacted module (and build_preview runs on every Release Cycle
    # page load) — run it off the event loop.
    prediction = await asyncio.to_thread(
        lambda: RegressionPredictor().predict(analysis, project_id=str(project_id)))

    candidate_tests = prediction.get("candidate_tests", [])
    tc_entity_ids = [c["tc_entity_id"] for c in candidate_tests]
    resolved = await db.find_active_executable_definitions_for_tc_entities(project_id, tc_entity_ids)

    automation_ready: List[dict] = []
    manual_only: List[dict] = []
    for c in candidate_tests:
        defn = resolved.get(c["tc_entity_id"])
        if defn:
            automation_ready.append({
                **c,
                "executable_definition_id": defn["id"],
                "executable_definition_version": defn["version"],
            })
        else:
            manual_only.append({**c, "reason_not_includable": "NO_ACTIVE_EXECUTABLE_DEFINITION"})

    # Structural note (requirement #5): a "rejected/foreign" bucket is kept
    # in the response shape for completeness, but core.knowledge_graph.
    # graph.py's traverse()/find_entities() project-scoping fix (Design §1)
    # already makes it impossible for RegressionPredictor to return another
    # project's tc_entity_id in the first place — there is no code path
    # today that populates this list. It stays empty by construction, not
    # by convention, matching this packet's "honest empty state" pattern
    # (Packet 1F's Confirmed/Not-Applicable buckets).
    rejected: List[dict] = []

    existing_lineage = await db.get_regression_suite_lineage(impact_job_id, project_id)

    preview = {
        "impact_job_id": impact_job_id,
        "project_id": project_id,
        "impacted_module_count": prediction.get("impacted_module_count", 0),
        "modules_with_candidate_tests_count": prediction.get("modules_with_candidate_tests_count", 0),
        "module_match_coverage": prediction.get("module_match_coverage", 0.0),
        "confidence": prediction.get("confidence", "low"),
        "automation_ready": automation_ready,
        "manual_only": manual_only,
        "lower_priority": prediction.get("lower_priority", []),
        "rejected": rejected,
        "module_resolution": prediction.get("module_resolution", []),
        "already_has_suite": existing_lineage,
        "project_scoped": prediction.get("project_scoped", False),
    }
    preview["preview_hash"] = _compute_preview_hash(preview)
    return preview


_LINEAGE_UNIQUE_CONSTRAINT_MARKER = "impact_regression_suite_lineage.impact_job_id"


async def approve_regression_suite(
    analysis: dict, impact_job_id: str, project_id: int, name: str, description: str,
    selected_tc_entity_ids: List[str], preview_hash: str, approved_by: int,
) -> dict:
    """Checks for an existing lineage row FIRST, before building any fresh
    preview (mandatory correction: rebuilding the preview first means a
    legitimate network retry of an already-approved request can be
    misclassified as 'stale' if unrelated definitions drifted after the
    original approval — this function must return the ORIGINAL suite for an
    exact retry regardless of what changed afterward). Only when no lineage
    row exists yet does it fall through to build a fresh preview, verify
    preview_hash, and attempt the atomic create — the UNIQUE(impact_job_id)
    constraint remains the concurrency backstop for two simultaneous
    first-time approvals racing each other (handled in the except block
    below), not the primary idempotency mechanism."""
    # A repeated id in the request (a double-clicked checkbox, a client bug) must
    # not reach the member insert nor change the idempotency hashes: the same
    # selection with and without the duplicate is the same selection.
    selected_tc_entity_ids = list(dict.fromkeys(selected_tc_entity_ids or []))
    existing_first = await db.get_regression_suite_lineage(impact_job_id, project_id)
    if existing_first:
        context_hash_first = compute_approval_context_hash(name, description, selected_tc_entity_ids)
        if (existing_first["preview_hash"] == preview_hash
                and existing_first.get("approval_context_hash") == context_hash_first):
            members = await db.get_suite_member_definitions(existing_first["automation_suite_id"])
            return {"suite_id": existing_first["automation_suite_id"], "project_id": project_id,
                     "impact_job_id": impact_job_id, "member_count": len(members),
                     "created_at": existing_first["approved_at"], "idempotent_replay": True}
        raise RegressionSuiteAlreadyExistsError(
            "A regression suite was already created from this impact job with a different selection, "
            "name, or description.",
            existing=existing_first,
        )

    fresh_preview = await build_preview(analysis, impact_job_id, project_id)
    if fresh_preview["preview_hash"] != preview_hash:
        raise StalePreviewMismatchError(
            "The regression-suite preview has changed since it was shown — refresh and review again."
        )

    valid_ids = {c["tc_entity_id"] for c in fresh_preview["automation_ready"]}
    invalid_selected = [tc for tc in selected_tc_entity_ids if tc not in valid_ids]
    if invalid_selected:
        raise ValueError(
            f"{len(invalid_selected)} selected test case(s) are not in the reviewed candidate set."
        )
    if not selected_tc_entity_ids:
        raise ValueError("At least one test case must be selected to create a suite.")

    selected_ids_hash = compute_selected_ids_hash(selected_tc_entity_ids)
    approval_context_hash = compute_approval_context_hash(name, description, selected_tc_entity_ids)
    reviewed_definitions = {
        c["tc_entity_id"]: {"id": c["executable_definition_id"], "version": c["executable_definition_version"]}
        for c in fresh_preview["automation_ready"] if c["tc_entity_id"] in selected_tc_entity_ids
    }
    selection_reasons = {
        c["tc_entity_id"]: {"risk_score": c["risk_score"], "reason": c["reason"], "source": c["source"],
                             "module": c["module"], "executable_definition_id": c["executable_definition_id"],
                             "executable_definition_version": c["executable_definition_version"]}
        for c in fresh_preview["automation_ready"] if c["tc_entity_id"] in selected_tc_entity_ids
    }
    excluded = [
        {"tc_entity_id": c["tc_entity_id"], "tc_name": c.get("tc_name", ""),
         "reason": "NOT_SELECTED_BY_REVIEWER"}
        for c in fresh_preview["automation_ready"] if c["tc_entity_id"] not in selected_tc_entity_ids
    ] + [
        {"tc_entity_id": c["tc_entity_id"], "tc_name": c.get("tc_name", ""),
         "reason": c.get("reason_not_includable", "NO_ACTIVE_EXECUTABLE_DEFINITION")}
        for c in fresh_preview["manual_only"]
    ]

    try:
        result = await db.create_regression_suite_with_lineage(
            project_id=project_id, impact_job_id=impact_job_id, name=name, description=description,
            selected_tc_entity_ids=selected_tc_entity_ids, reviewed_definitions=reviewed_definitions,
            preview_hash=preview_hash, selected_ids_hash=selected_ids_hash,
            approval_context_hash=approval_context_hash,
            selection_reason_json=_canonical_json(selection_reasons),
            excluded_json=_canonical_json(excluded), approved_by=approved_by,
        )
        result["idempotent_replay"] = False
        return result
    except db.StalePreviewError:
        raise
    except aiosqlite.IntegrityError as e:
        # UNIQUE(impact_job_id) may have been hit by a genuinely concurrent
        # first-time approval racing this one — the backstop the upfront
        # lineage check above cannot cover (both requests saw "no existing
        # row" at the same instant). Do NOT treat every IntegrityError as
        # this expected case: verify the message names the specific
        # constraint before reinterpreting it as an idempotent-replay
        # signal; an unrelated member/suite/future constraint failure must
        # propagate as a genuine error, not be silently swallowed here.
        if _LINEAGE_UNIQUE_CONSTRAINT_MARKER not in str(e):
            raise
        existing = await db.get_regression_suite_lineage(impact_job_id, project_id)
        if not existing:
            raise  # genuinely unexpected — re-raise the original error
        if existing["preview_hash"] == preview_hash and existing.get("approval_context_hash") == approval_context_hash:
            members = await db.get_suite_member_definitions(existing["automation_suite_id"])
            return {"suite_id": existing["automation_suite_id"], "project_id": project_id,
                     "impact_job_id": impact_job_id, "member_count": len(members),
                     "created_at": existing["approved_at"], "idempotent_replay": True}
        raise RegressionSuiteAlreadyExistsError(
            "A regression suite was already created from this impact job with a different selection, "
            "name, or description.",
            existing=existing,
        )
