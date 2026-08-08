"""
Video-discovery producer for the knowledge-graph ingestion boundary.

Turns one completed video-analysis job's consolidated test case
(core/video_analyzer.py::analyze_video()'s output — a single flat dict, no
business_processes/functional_requirements layer like the document-extraction
pipeline) into an ObservationBatch — same contract every other producer
builds and hands to core/knowledge_graph/ingestion.py::submit_observations().
"""
from __future__ import annotations

from typing import List

from ..entity_types import EntityType
from ..relations import Relation
from ..ingestion import EdgeObservation, Observation, ObservationBatch

_ORIGIN = "video_discovery"


def build_observation_batch(project_id: str, job_id: str, test_case: dict) -> ObservationBatch:
    """test_case: the dict returned by analyze_video() — test_case_name,
    process_name, oracle_module, steps, raw_steps, frames_analyzed. Degrades
    gracefully (no process edge) when process_name is empty, same fallback
    posture as producers/test_generation.py."""
    observations: List[Observation] = []
    edges: List[EdgeObservation] = []

    tc_ref = "tc:0"
    observations.append(Observation(
        ref=tc_ref,
        entity_type=EntityType.TEST_CASE,
        name=test_case.get("test_case_name") or f"video:{job_id}",
        props={
            "oracle_module": test_case.get("oracle_module", ""),
            "steps_count": len(test_case.get("steps") or []),
            "frames_analyzed": test_case.get("frames_analyzed", 0),
        },
        origin=_ORIGIN,
        source_ref=job_id,
        identity_key=f"tc:{project_id}:{job_id}:video",
    ))

    process_name = (test_case.get("process_name") or "").strip()
    if process_name:
        bp_ref = "bp:0"
        observations.append(Observation(
            ref=bp_ref,
            entity_type=EntityType.PROCESS,
            name=process_name,
            props={"oracle_module": test_case.get("oracle_module", "")},
            origin=_ORIGIN,
            source_ref=job_id,
        ))
        edges.append(EdgeObservation(from_ref=tc_ref, to_ref=bp_ref, relation=Relation.TESTS, origin=_ORIGIN))

    return ObservationBatch(project_id=project_id, source_type=_ORIGIN, observations=observations, edges=edges)
