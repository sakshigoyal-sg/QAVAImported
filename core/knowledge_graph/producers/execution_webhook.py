"""
Execution-webhook producer for the knowledge-graph ingestion boundary
(Wave 1 Packet 1.7, ADR-041/053).

Turns one incoming execution-webhook delivery's pass/fail/blocked counter
increment into a single-entity ObservationBatch — the same contract every
other producer builds and hands to
core/knowledge_graph/ingestion.py::submit_observations(). Replaces
app.py::execution_webhook's former direct kg.add_entity() call, which was
one of ADR-041's two documented known-exception direct-mutation sites (the
other, core/scenario_builder.py, is unchanged — out of scope here).

Merges onto an ALREADY-EXISTING test-case entity, never creates one: the
entity's own graph id is the identity_key, and `entity_name` must be that
entity's current name — add_entity's ON CONFLICT overwrites name
unconditionally (core/knowledge_graph/graph.py), so passing anything else
here would silently corrupt the test case's display name (same caution
execution_feedback.py's docstring already documents for its own
already-existing-entity case).

Only the changed counter fields go in `prop_updates` (not a full copy of the
entity's existing props) — add_entity's ON CONFLICT merges via SQLite's
json_patch, so omitted keys are left untouched at the DB level; sending only
what actually changed is both sufficient and safer under concurrent writers
touching other keys on the same entity than re-sending a stale full snapshot
would be.
"""
from __future__ import annotations

from typing import Dict

from ..entity_types import EntityType
from ..ingestion import Observation, ObservationBatch

_ORIGIN = "execution_feedback"  # this literally is execution feedback — just via webhook, not the batch rollup


def build_observation_batch(project_id: str, entity_id: str, entity_type: EntityType,
                             entity_name: str, prop_updates: Dict, run_id: str) -> ObservationBatch:
    """prop_updates: the already-computed incremented counter fields
    (execution_count/pass_count/fail_count/last_execution_status) — that
    computation stays in app.py (it needs the entity's just-fetched current
    props to increment from, a route-level concern), this producer only
    owns the write boundary."""
    observation = Observation(
        ref="tc:0",
        entity_type=entity_type,
        name=entity_name,
        props=dict(prop_updates),
        origin=_ORIGIN,
        source_ref=run_id,
        identity_key=entity_id,
    )
    return ObservationBatch(project_id=project_id, source_type=_ORIGIN, observations=[observation])
