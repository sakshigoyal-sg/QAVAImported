"""
Release-relationships producer — writes oracle_fusion_26d_relationships.json
(or any release's equivalently-shaped file) into the knowledge graph as
CHANGE/MODULE/PROCESS/INTEGRATION/AI_AGENT/RELEASE entities and edges.

This is the KG producer identified as the #2 Critical gap in analysis/
portal_knowledge_gaps.md — the relationships file is already graph-shaped
(11 relationship sub-keys per feature); this module is pure field-mapping
from that shape onto the existing entity_types.py/relations.py vocabulary
(the exact mapping is documented in analysis/portal_knowledge_schema.md),
not a redesign of either.

All entities written here are GOVERNED_GLOBAL (project_id="", governed_
global=True) — release/module/process/integration/agent knowledge is
reference data shared across every project, never one project's private
state (see docs/architecture/knowledge-graph.md's scope model, and
analysis/portal_knowledge_architecture_assessment.md §4's "release vs
customer knowledge must not be conflated" rule). A project's OWN test
cases/requirements still link to these shared entities via ordinary
PROJECT-scoped edges written by the existing producers — this module never
touches project-scoped data.

feature_to_business_process edges use the distinct RELATES_TO_PROCESS
relation (not AFFECTED_BY/TESTS) because the source file itself discloses
this edge is found by shared-terminology inference across module pages, not
an Oracle-stated fact (Tier 4, not Tier 2 — see portal_knowledge_schema.md's
"entities explicitly not created" note on BusinessProcess). Every other edge
here (module, integration, ai_agent, release) is Tier 2 — read directly off
Oracle's own classification in change_register.json.

feature_to_related_feature is intentionally NOT written as an edge — it is a
same-pillar cross-listing artifact of Oracle's documentation structure, not a
business relationship between two features (see the schema doc's rationale).
It is preserved as a prop on the CHANGE entity instead.
"""
from __future__ import annotations

from typing import Dict, List

from ..entity_types import EntityType
from ..relations import Relation
from ..ingestion import Observation, EdgeObservation, ObservationBatch

_ORIGIN = "document_extraction"  # read directly from an already-QC'd Oracle document, not live feedback


def _change_identity_key(release: str, feature_id: str) -> str:
    # Deterministic, not name-resolved — two different features could share a
    # name in principle, and a feature's own name can be edited/re-QC'd across
    # re-ingests of the same release; the feature_id is the real stable key.
    return f"change_{release}_{feature_id}"


def build_observation_batch(release: str, features: List[Dict]) -> ObservationBatch:
    """`features`: the `features` list from oracle_fusion_26d_relationships.json
    (or an equivalently-shaped list for another release) — each item has
    `feature_id`, `feature_name`, `relationships` (11 sub-keys), `provenance`."""
    observations: List[Observation] = []
    edges: List[EdgeObservation] = []

    release_ref = "release:0"
    observations.append(Observation(
        ref=release_ref, entity_type=EntityType.RELEASE, name=release,
        props={"release_code": release}, origin=_ORIGIN, source_ref=release,
        identity_key=f"release_{release}", governed_global=True,
    ))

    # Memoize module/process/integration/agent refs within this batch so two
    # features referencing "Payables" don't create two refs for the same
    # batch-local entity — resolve_identity would merge them at write time
    # regardless, but reusing one ref here keeps the edge count honest and
    # avoids relying on identity resolution to paper over it.
    module_refs: Dict[str, str] = {}
    process_refs: Dict[str, str] = {}
    integration_refs: Dict[str, str] = {}

    def _ref_for(cache: Dict[str, str], name: str, prefix: str) -> str:
        key = name.strip().lower()
        if key not in cache:
            cache[key] = f"{prefix}:{len(cache)}"
        return cache[key]

    for i, feature in enumerate(features):
        feature_id = feature.get("feature_id", "")
        feature_name = feature.get("feature_name", "")
        rel = feature.get("relationships", {})
        provenance = feature.get("provenance", {})
        if not feature_id:
            continue

        change_ref = f"change:{i}"
        to_module = rel.get("feature_to_module", {}) or {}
        to_related = rel.get("feature_to_related_feature", {}) or {}
        change_props = {
            "release": release,
            "feature_id": feature_id,
            "pillar": to_module.get("pillar", ""),
            "product_area": to_module.get("product_area", ""),
            "oracle_reference": provenance.get("oracle_reference", ""),
            "confidence": provenance.get("confidence", ""),
            "source_files": provenance.get("source_files", []),
            "configuration": rel.get("feature_to_configuration", {}),
            "security": rel.get("feature_to_security", {}),
            "workflow": rel.get("feature_to_workflow", {}),
            "reporting": rel.get("feature_to_reporting", {}),
            "testing": rel.get("feature_to_testing", {}),
            "redwood": rel.get("feature_to_redwood", {}),
            "related_features": to_related,
        }
        observations.append(Observation(
            ref=change_ref, entity_type=EntityType.CHANGE, name=feature_name,
            props=change_props, origin=_ORIGIN, source_ref=feature_id,
            identity_key=_change_identity_key(release, feature_id), governed_global=True,
        ))
        edges.append(EdgeObservation(from_ref=change_ref, to_ref=release_ref,
                                      relation=Relation.INTRODUCED_IN, origin=_ORIGIN))

        module_name = to_module.get("module", "")
        if module_name:
            mod_ref = _ref_for(module_refs, module_name, "module")
            if mod_ref not in {o.ref for o in observations}:
                observations.append(Observation(
                    ref=mod_ref, entity_type=EntityType.MODULE, name=module_name,
                    props={"pillar": to_module.get("pillar", "")}, origin=_ORIGIN,
                    source_ref=feature_id, governed_global=True,
                ))
            edges.append(EdgeObservation(from_ref=change_ref, to_ref=mod_ref,
                                          relation=Relation.BELONGS_TO, origin=_ORIGIN))

        for process_name in rel.get("feature_to_business_process", []) or []:
            if not process_name:
                continue
            proc_ref = _ref_for(process_refs, process_name, "process")
            if proc_ref not in {o.ref for o in observations}:
                observations.append(Observation(
                    ref=proc_ref, entity_type=EntityType.PROCESS, name=process_name,
                    props={}, origin=_ORIGIN, source_ref=feature_id, governed_global=True,
                ))
            edges.append(EdgeObservation(from_ref=change_ref, to_ref=proc_ref,
                                          relation=Relation.RELATES_TO_PROCESS, origin=_ORIGIN,
                                          weight=0.5))  # Tier 4 inference, not Tier 2 fact — lower weight

        to_integration = rel.get("feature_to_integration", {}) or {}
        if to_integration.get("integration_related"):
            for touch in (to_integration.get("touches") or ["unspecified"]):
                int_name = f"Integration: {touch}"
                int_ref = _ref_for(integration_refs, int_name, "integration")
                if int_ref not in {o.ref for o in observations}:
                    observations.append(Observation(
                        ref=int_ref, entity_type=EntityType.INTEGRATION, name=int_name,
                        props={"kind": touch}, origin=_ORIGIN, source_ref=feature_id,
                        governed_global=True,
                    ))
                edges.append(EdgeObservation(from_ref=change_ref, to_ref=int_ref,
                                              relation=Relation.USES, origin=_ORIGIN))

        to_agent = rel.get("feature_to_ai_agent", {}) or {}
        if to_agent.get("agentic"):
            agent_ref = f"agent:{i}"
            observations.append(Observation(
                ref=agent_ref, entity_type=EntityType.AI_AGENT, name=feature_name,
                props={
                    "ai_related": to_agent.get("ai_related", False),
                    "generative": to_agent.get("generative", False),
                    "category": to_agent.get("category", ""),
                },
                origin=_ORIGIN, source_ref=feature_id,
                identity_key=f"ai_agent_{release}_{feature_id}", governed_global=True,
            ))
            edges.append(EdgeObservation(from_ref=change_ref, to_ref=agent_ref,
                                          relation=Relation.USES, origin=_ORIGIN))
            edges.append(EdgeObservation(from_ref=agent_ref, to_ref=release_ref,
                                          relation=Relation.INTRODUCED_IN, origin=_ORIGIN))

    return ObservationBatch(project_id="", source_type=_ORIGIN, observations=observations, edges=edges)
