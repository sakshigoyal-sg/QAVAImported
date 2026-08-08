"""
Execution-feedback producer for the knowledge-graph ingestion boundary.

Turns a project's fresh per-process pass/fail/blocked rollup (already
computed by core/database.py::get_execution_summary_for_project) into a
single-entity ObservationBatch — same contract every other producer builds
and hands to core/knowledge_graph/ingestion.py::submit_observations().

Unlike the test-generation and video-discovery producers, this one merges
onto an ALREADY-EXISTING process entity rather than creating one: bp_key is
the target entity's own id (see core/database.py's test_execution_records
docstring), so the Observation always carries identity_key=bp_key and must
reuse that entity's current name — add_entity's ON CONFLICT overwrites name
unconditionally (core/knowledge_graph/graph.py), so passing a stale or
placeholder name here would silently corrupt the process's display name.
"""
from __future__ import annotations

from typing import Dict

from ..entity_types import EntityType
from ..ingestion import Observation, ObservationBatch

_ORIGIN = "execution_feedback"


def build_observation_batch(project_id: str, bp_key: str, process_name: str,
                             summary: Dict, job_id: str) -> ObservationBatch:
    """summary: one row from get_execution_summary_for_project's per-bp_key
    dict (pass_count/fail_count/blocked_count/executed_count/first_run/
    last_run). Single observation, no edges — the process entity already has
    its TESTS/PART_OF edges from whichever producer first ingested it."""
    observation = Observation(
        ref="bp:0",
        entity_type=EntityType.PROCESS,
        name=process_name,
        props={"execution_summary": dict(summary)},
        origin=_ORIGIN,
        source_ref=job_id,
        identity_key=bp_key,
    )
    return ObservationBatch(project_id=project_id, source_type=_ORIGIN, observations=[observation])
