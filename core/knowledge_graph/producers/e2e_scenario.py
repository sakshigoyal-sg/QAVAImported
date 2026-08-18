"""
E2E-scenario producer for the knowledge-graph ingestion boundary
(Wave 2 Packet 2.10, ADR-041/053/058).

Closes ADR-041's second and last documented direct-mutation exception —
core/scenario_builder.py::_persist_to_kg used to call kg.add_entity()/
add_edge() directly. The first exception (app.py::execution_webhook) was
closed in Wave 1 Packet 1.7 (ADR-053); this producer is NOT a copy of that
one, because the shape genuinely differs (documented in ADR-053 itself):
execution_webhook merges onto one already-existing entity and writes no
edges, while a scenario CREATES a new E2E_SCENARIO entity and links it to
several already-existing MODULE/TEST_CASE entities.

submit_observations() (core/knowledge_graph/ingestion.py) only resolves
edge endpoints against `ref_to_id`, which is populated exclusively from
observations submitted in the SAME batch — it has no notion of "link to an
entity that already exists but isn't part of this batch." The pattern used
here to bridge that: every already-existing module/test-case entity this
scenario links to is ALSO submitted as an observation, with its own real
graph id passed as `identity_key`. Per ingestion.py's own logic,
`identity_key` is always used as the entity id verbatim (whether or not it
already exists) — so this is a safe upsert-merge onto the existing row, not
a create, and its ref becomes resolvable for the edge. Empty `props={}`
means add_entity's json_patch merge changes nothing but the `_meta`
observation-count bookkeeping — this producer never overwrites a module's
or test case's own fields.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from ..entity_types import EntityType
from ..relations import Relation
from ..ingestion import Observation, EdgeObservation, ObservationBatch

_ORIGIN = "document_extraction"  # scenario composition from existing KB/KG content, not live execution feedback


def build_observation_batch(
    project_id: str,
    scenario_id: str,
    scenario_name: str,
    scenario_props: Dict,
    module_entity_ids: List[str],
    module_names: Dict[str, str],
    test_case_entity_ids: List[str],
    test_case_names: Dict[str, str],
) -> ObservationBatch:
    """`module_entity_ids`/`test_case_entity_ids`: real graph ids of already-
    resolved MODULE/TEST_CASE entities to link this scenario to (resolution —
    the actual lookup — stays the caller's job, same division of labor as
    execution_webhook.py's producer: this module only owns the write
    boundary, not the entity-resolution logic). `module_names`/
    `test_case_names` map each id to its CURRENT name — add_entity's ON
    CONFLICT overwrites name unconditionally, so passing the wrong name here
    would silently rename an unrelated entity."""
    observations: List[Observation] = [
        Observation(
            ref="scenario:0",
            entity_type=EntityType.E2E_SCENARIO,
            name=scenario_name,
            props=dict(scenario_props),
            origin=_ORIGIN,
            source_ref=scenario_id,
            identity_key=f"e2e_{scenario_id[:12]}",
        )
    ]
    edges: List[EdgeObservation] = []

    for i, mod_id in enumerate(module_entity_ids):
        ref = f"mod:{i}"
        observations.append(Observation(
            ref=ref,
            entity_type=EntityType.MODULE,
            name=module_names.get(mod_id, mod_id),
            props={},
            origin=_ORIGIN,
            source_ref=scenario_id,
            identity_key=mod_id,
        ))
        edges.append(EdgeObservation(from_ref="scenario:0", to_ref=ref, relation=Relation.PART_OF, origin=_ORIGIN))

    for i, tc_id in enumerate(test_case_entity_ids):
        ref = f"tc:{i}"
        observations.append(Observation(
            ref=ref,
            entity_type=EntityType.TEST_CASE,
            name=test_case_names.get(tc_id, tc_id),
            props={},
            origin=_ORIGIN,
            source_ref=scenario_id,
            identity_key=tc_id,
        ))
        # Direction matches the original _persist_to_kg: tc -> scenario, "part of".
        edges.append(EdgeObservation(from_ref=ref, to_ref="scenario:0", relation=Relation.PART_OF, origin=_ORIGIN))

    return ObservationBatch(project_id=project_id, source_type=_ORIGIN, observations=observations, edges=edges)
