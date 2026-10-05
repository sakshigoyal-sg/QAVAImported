"""
The general knowledge-graph ingestion boundary.

Every producer — test-generation extraction today; video discovery, browser
discovery, execution feedback, and manual SME correction later — builds an
ObservationBatch and calls submit_observations(). Nothing downstream of this
function knows or cares which producer built the batch; nothing in a producer
knows or cares how the batch is written. That separation is deliberate: it's
what lets a future producer (or a future queue consumer standing in front of
this same function) be added without touching this file.

submit_observations() is written as a self-contained handler — one payload in,
one result out, no reach into caller-specific state — so today's direct
in-process call and a future async queue consumer can call it identically.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .entity_types import EntityType
from .relations import Relation
from .graph import KnowledgeGraph
from .identity import resolve_identity

# Deterministic default confidence per origin — never an LLM-guessed float. Matches
# the discovery-sense vocabulary from the platform strategy doc (Section 18):
# document/video/browser discovery, execution feedback, manual correction, and
# promoted cross-client patterns are the six sources this platform actually has or
# has designed for; nothing else is a valid origin.
ORIGIN_CONFIDENCE: Dict[str, float] = {
    "document_extraction": 0.7,
    "video_discovery": 0.5,
    "browser_discovery": 0.75,
    "execution_feedback": 0.85,
    "manual_correction": 0.95,
    "pattern_promotion": 0.5,
}
VALID_ORIGINS = frozenset(ORIGIN_CONFIDENCE.keys())


@dataclass
class Observation:
    """One entity, as seen by one producer. `ref` is a batch-local identifier
    (e.g. "bp:0") that EdgeObservations use to point at this observation before
    it has a real graph id — resolved during submit_observations, not before.

    Identity resolution: by default, resolved by normalized name within
    (entity_type, project_id) via identity.py — the right behavior for entities
    that SHOULD merge across producers/jobs when they share a name, like a
    business process ("Create Standard PO" extracted from two different
    documents is the same real-world process). Set `identity_key` instead for
    entities whose name is NOT a safe merge key — a test case or requirement's
    name/description can easily collide across two unrelated jobs, and
    resolve_identity's name match would wrongly fold them into one entity.
    Pass a deterministic key (e.g. f"tc:{project_id}:{job_id}:{tc_id}") and
    that key becomes the graph entity id directly, idempotent across re-runs
    of the same job without any cross-job name-based merging."""
    ref: str
    entity_type: EntityType
    name: str
    props: Dict[str, Any] = field(default_factory=dict)
    origin: str = "document_extraction"
    confidence: Optional[float] = None       # None -> ORIGIN_CONFIDENCE[origin]
    source_ref: str = ""                     # e.g. a job_id
    observed_at: Optional[float] = None      # None -> batch submission time
    identity_key: Optional[str] = None       # None -> resolve by normalized name
    governed_global: bool = False            # True -> graph.py's GOVERNED_GLOBAL scope
                                               # (shared reference data, e.g. a release's
                                               # CHANGE/MODULE/INTEGRATION/AI_AGENT
                                               # entities — see producers/release_
                                               # relationships.py). Default False keeps
                                               # every existing producer's behavior
                                               # unchanged: project_id supplied -> PROJECT,
                                               # otherwise UNCLASSIFIED, exactly as before
                                               # this field existed.


@dataclass
class EdgeObservation:
    from_ref: str
    to_ref: str
    relation: Relation
    origin: str = "document_extraction"
    weight: float = 1.0


@dataclass
class ObservationBatch:
    project_id: str
    source_type: str
    observations: List[Observation] = field(default_factory=list)
    edges: List[EdgeObservation] = field(default_factory=list)
    submitted_at: Optional[float] = None


@dataclass
class IngestionResult:
    entities_created: int = 0
    entities_merged: int = 0
    edges_written: int = 0
    ref_to_id: Dict[str, str] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def submit_observations(kg: KnowledgeGraph, batch: ObservationBatch) -> IngestionResult:
    """Write a batch of observations into the graph. Never raises for one bad
    observation or edge — logs into result.errors and continues, matching this
    codebase's validation-never-crashes convention; a caller decides whether
    partial ingestion is acceptable (for the test-generation producer, it is —
    see core/knowledge_graph/producers/test_generation.py)."""
    result = IngestionResult()
    now = batch.submitted_at or time.time()

    for obs in batch.observations:
        try:
            if obs.origin not in VALID_ORIGINS:
                result.errors.append(f"observation {obs.ref}: unknown origin '{obs.origin}'")
                continue
            confidence = obs.confidence if obs.confidence is not None else ORIGIN_CONFIDENCE[obs.origin]

            if obs.identity_key:
                existing_id = obs.identity_key if kg.get_entity(obs.identity_key) else None
                entity_id_to_use = obs.identity_key
            else:
                existing_id = resolve_identity(kg, obs.entity_type, obs.name, batch.project_id)
                entity_id_to_use = existing_id

            observed_at = obs.observed_at or now
            meta: Dict[str, Any] = {
                "origin": obs.origin,
                "confidence": confidence,
                "source_ref": obs.source_ref or "",
                # These three are only meaningful on a first-time INSERT (no conflict
                # yet to atomically recompute from) — graph.py::add_entity's ON
                # CONFLICT path always recomputes them from the existing row instead
                # of trusting these values, so passing them here is a no-op on merge
                # and correct initialization on create. See that function's docstring.
                "observation_count": 1,
                "first_observed_at": observed_at,
                "last_observed_at": observed_at,
            }
            # Deliberately omit "verified" entirely unless this observation itself
            # is a manual correction — see graph.py::add_entity's docstring. Setting
            # it to False here would let a later automated re-observation silently
            # un-verify an entity an SME already confirmed, since json_patch treats
            # an absent key as "leave unchanged" but a present key as "overwrite."
            if obs.origin == "manual_correction":
                meta["verified"] = True

            props = dict(obs.props)
            props["_meta"] = meta

            eid = kg.add_entity(
                obs.entity_type, obs.name, props=props,
                project_id="" if obs.governed_global else batch.project_id,
                entity_id=entity_id_to_use, governed_global=obs.governed_global,
            )
            result.ref_to_id[obs.ref] = eid
            if existing_id:
                result.entities_merged += 1
            else:
                result.entities_created += 1
        except Exception as e:
            result.errors.append(f"observation {obs.ref} failed: {e}")

    for edge in batch.edges:
        try:
            from_id = result.ref_to_id.get(edge.from_ref)
            to_id = result.ref_to_id.get(edge.to_ref)
            if not from_id or not to_id:
                result.errors.append(
                    f"edge {edge.from_ref}->{edge.to_ref} skipped: unresolved ref "
                    f"(entity observation for one side was missing or failed)"
                )
                continue
            kg.add_edge(from_id, to_id, edge.relation, weight=edge.weight)
            result.edges_written += 1
        except Exception as e:
            result.errors.append(f"edge {edge.from_ref}->{edge.to_ref} failed: {e}")

    return result
