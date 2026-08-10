"""
Test-generation producer for the knowledge-graph ingestion boundary.

Turns one completed test-generation job's extracted business_processes /
functional_requirements / generated test_cases into an ObservationBatch —
the same contract every other producer (video discovery, browser discovery,
execution feedback, manual correction) is meant to build and hand to
core/knowledge_graph/ingestion.py::submit_observations(). This file owns only
the test-gen-specific field mapping; identity resolution, atomicity, and the
actual graph writes all live in ingestion.py/graph.py and are shared.
"""
from __future__ import annotations

from typing import List

from ..entity_types import EntityType
from ..relations import Relation
from ..ingestion import EdgeObservation, Observation, ObservationBatch

_ORIGIN = "document_extraction"


def build_observation_batch(project_id: str, job_id: str, requirements: dict,
                             test_cases: list) -> ObservationBatch:
    """requirements: a job's persisted `analysis` block (REQUIREMENTS_SCHEMA
    shape, see core/test_generator.py). test_cases: that job's persisted
    `test_cases` list. Degrades gracefully (empty lists) rather than raising
    when a job has no business_processes — same fallback posture as
    core/process_map.py's single-job build."""
    bps = requirements.get("business_processes") or []
    frs = requirements.get("functional_requirements") or []
    test_cases = test_cases or []

    observations: List[Observation] = []
    edges: List[EdgeObservation] = []

    # Business processes: identity resolved BY NAME (default — no identity_key)
    # so the same real-world process extracted from a second job for this same
    # project merges into one entity instead of duplicating. This is the
    # graph-native replacement for the ad-hoc cross-job Python merge an earlier
    # design would have needed to hand-write.
    bp_ref_by_extracted_id = {}
    for i, bp in enumerate(bps):
        ref = f"bp:{i}"
        bp_ref_by_extracted_id[bp.get("id")] = ref
        observations.append(Observation(
            ref=ref,
            entity_type=EntityType.PROCESS,
            name=bp.get("name") or bp.get("id") or ref,
            props={
                "description": bp.get("description", ""),
                "navigation_path": bp.get("navigation_path", ""),
                "roles": bp.get("roles") or [],
                "complexity": bp.get("complexity", ""),
                "priority": bp.get("priority", ""),
            },
            origin=_ORIGIN,
            source_ref=job_id,
        ))

    # Sequence + dependency edges — identical detection rule to
    # core/process_map.py::_build_edges (kept in sync deliberately, not
    # re-derived): document order is "precedes" (weak, accumulates as a real
    # occurrence count across jobs); upgraded to "requires" only when a later
    # process's own business_rules/preconditions text names an earlier
    # process by its extracted name.
    for i in range(len(bps) - 1):
        src, dst = bps[i], bps[i + 1]
        src_ref = bp_ref_by_extracted_id.get(src.get("id"))
        dst_ref = bp_ref_by_extracted_id.get(dst.get("id"))
        if not src_ref or not dst_ref:
            continue
        dst_text = " ".join(
            (dst.get("business_rules") or []) + (dst.get("preconditions") or [])
        ).lower()
        src_name = (src.get("name") or "").lower().strip()
        relation = (
            Relation.REQUIRES
            if (src_name and len(src_name) > 3 and src_name in dst_text)
            else Relation.PRECEDES
        )
        edges.append(EdgeObservation(from_ref=src_ref, to_ref=dst_ref, relation=relation, origin=_ORIGIN))

    # Requirements: identity is a deterministic per-job key, NOT name-based —
    # two unrelated jobs' FR descriptions can easily collide on wording, and
    # a name-based merge here would wrongly fold two different requirements
    # into one entity. See Observation.identity_key's docstring.
    fr_ref_by_extracted_id = {}
    for j, fr in enumerate(frs):
        ref = f"fr:{j}"
        fr_ref_by_extracted_id[fr.get("id")] = ref
        observations.append(Observation(
            ref=ref,
            entity_type=EntityType.REQUIREMENT,
            name=(fr.get("description", "") or fr.get("id") or ref)[:160],
            props={
                "fr_id": fr.get("id", ""),
                "acceptance_criteria": fr.get("acceptance_criteria", ""),
                "test_types_needed": fr.get("test_types_needed") or [],
            },
            origin=_ORIGIN,
            source_ref=job_id,
            identity_key=f"req:{project_id}:{job_id}:{fr.get('id') or j}",
        ))
        bp_ref = bp_ref_by_extracted_id.get(fr.get("process_id"))
        if bp_ref:
            edges.append(EdgeObservation(from_ref=ref, to_ref=bp_ref, relation=Relation.PART_OF, origin=_ORIGIN))

    # Test cases: same deterministic-identity reasoning as requirements.
    for k, tc in enumerate(test_cases):
        ref = f"tc:{k}"
        tc_id = tc.get("tc_id", "")
        observations.append(Observation(
            ref=ref,
            entity_type=EntityType.TEST_CASE,
            name=tc.get("tc_name") or tc_id or ref,
            props={
                "tc_id": tc_id,
                "test_type": tc.get("test_type", ""),
                "requirement_id": tc.get("requirement_id", ""),
            },
            origin=_ORIGIN,
            source_ref=job_id,
            identity_key=f"tc:{project_id}:{job_id}:{tc_id or k}",
        ))
        fr_ref = fr_ref_by_extracted_id.get(tc.get("requirement_id"))
        if fr_ref:
            edges.append(EdgeObservation(from_ref=ref, to_ref=fr_ref, relation=Relation.TESTS, origin=_ORIGIN))

    return ObservationBatch(project_id=project_id, source_type=_ORIGIN, observations=observations, edges=edges)
