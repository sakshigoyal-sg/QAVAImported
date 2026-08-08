"""
Execution-run producer for the knowledge-graph ingestion boundary (Phase 4).

Turns one completed automated execution run into an ObservationBatch — same
contract every other producer builds and hands to
core/knowledge_graph/ingestion.py::submit_observations(). Unlike
execution_feedback.py (which only merges a rollup onto an EXISTING process
entity), this producer creates a NEW first-class EXECUTION_RUN entity and
links it to the test case it ran, so a run is independently traceable in the
graph, not just folded into a process-level summary. The process-level
execution_summary rollup is still handled by execution_feedback.py — callers
run this producer AND that one after a completed automated run, not instead
of it.
"""
from __future__ import annotations

from typing import Dict

from ..entity_types import EntityType
from ..relations import Relation
from ..ingestion import EdgeObservation, Observation, ObservationBatch

_ORIGIN = "execution_feedback"


def build_observation_batch(project_id: str, run: Dict, tc_entity_id: str,
                             tc_entity_name: str, tc_entity_source_ref: str = "") -> ObservationBatch:
    """run: an execution_runs row dict (run_id, overall_status, environment,
    failure_classification, started_at, completed_at, ...). tc_entity_id: the
    existing TEST_CASE entity's id this run executed. tc_entity_name: that
    entity's CURRENT name, fetched by the caller (kg.get_entity(tc_entity_id)
    ["name"]) — required because add_entity's ON CONFLICT does
    `name = excluded.name` unconditionally (graph.py), so submitting a blank
    or wrong name here would silently corrupt the test case's display name.
    tc_entity_source_ref: that entity's CURRENT `_meta.source_ref` (its
    original job_id) — required for the same reason: ingestion.py's merge
    patch sets `_meta.source_ref` from this Observation's source_ref
    unconditionally, and evidence_queries.py's find_tests_never_executed
    joins test_execution_records on exactly this field. Leaving it blank
    (the Observation dataclass's default) would silently blank out the
    test case's real source_ref and break that join. Same reuse-existing-id
    identity_key pattern as execution_feedback.py."""
    run_ref = "run:0"
    tc_ref = "tc:existing"

    observations = [Observation(
        ref=run_ref,
        entity_type=EntityType.EXECUTION_RUN,
        name=f"Run {run.get('run_id', '')[:8]} — {run.get('overall_status', 'UNKNOWN')}",
        props={
            "run_id": run.get("run_id", ""),
            "environment": run.get("environment", ""),
            "adapter": run.get("adapter", ""),
            "overall_status": run.get("overall_status", ""),
            "failure_classification": run.get("failure_classification"),
            "started_at": run.get("started_at"),
            "completed_at": run.get("completed_at"),
        },
        origin=_ORIGIN,
        source_ref=run.get("job_id", ""),
        identity_key=f"run:{project_id}:{run.get('run_id', '')}",
    )]

    # tc_ref resolves via identity_key matching the already-existing entity id,
    # so submit_observations merges onto it (observation_count increments) —
    # not a duplicate. Empty props merge-patch is a no-op on existing keys.
    observations.append(Observation(
        ref=tc_ref,
        entity_type=EntityType.TEST_CASE,
        name=tc_entity_name,
        props={},
        origin=_ORIGIN,
        source_ref=tc_entity_source_ref,
        identity_key=tc_entity_id,
    ))

    edges = [EdgeObservation(from_ref=run_ref, to_ref=tc_ref, relation=Relation.EXECUTED, origin=_ORIGIN)]

    return ObservationBatch(project_id=project_id, source_type=_ORIGIN, observations=observations, edges=edges)
