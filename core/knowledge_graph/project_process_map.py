"""
Project-level Process Map — the graph-native counterpart to core/process_map.py.
Where that module builds a map from one job's in-memory requirements/test_cases,
this one aggregates PROCESS/REQUIREMENT/TEST_CASE entities already written into
the knowledge graph (core/knowledge_graph/ingestion.py) across every job tied to
one copilot_projects project. Same output shape as build_process_map so the
existing frontend renderer (pmRender() in static/portal.js) works unmodified.

Coverage math is not reimplemented here — core/process_map.py's _node_coverage
and _coverage_color_bucket are reused directly by reshaping graph entities into
the same {fr_id: {test_types_needed}} / [{requirement_id, test_type}] shapes
those functions already expect.
"""
from __future__ import annotations

from typing import List

from core.knowledge_graph.entity_types import EntityType
from core.knowledge_graph.relations import Relation
from core.knowledge_graph.graph import KnowledgeGraph
from core.process_map import _node_coverage


def _execution_status(execution_summary: dict) -> str:
    """Lightweight categorical signal for the Process Map overlay, derived
    directly from the process entity's own execution_summary prop (written
    by core/knowledge_graph/producers/execution_feedback.py) — not a call
    into core/evidence_engine.py, since that would mean one extra query per
    node on every map render. NOT_EXECUTED / FAILED / PASSED is the
    coarser, map-appropriate subset of evidence_engine's fuller vocabulary;
    the Project Dashboard's attention queue is where the full status detail
    lives."""
    if not execution_summary or not execution_summary.get("executed_count"):
        return "NOT_EXECUTED"
    if execution_summary.get("fail_count"):
        return "FAILED"
    return "PASSED"


def build_project_process_map(kg: KnowledgeGraph, project_id: str) -> dict:
    """project_id: the copilot_projects id, as a string (kg_entities.project_id
    is TEXT). Returns {"map_type": "project_graph", "nodes", "edges", "ungrouped"}
    — empty nodes/edges (not an error) when the project has no ingested processes
    yet."""
    processes = kg.find_entities(EntityType.PROCESS, project_id=project_id, limit=500)
    requirements = kg.find_entities(EntityType.REQUIREMENT, project_id=project_id, limit=2000)
    test_cases_kg = kg.find_entities(EntityType.TEST_CASE, project_id=project_id, limit=5000)

    if not processes:
        return {"map_type": "project_graph", "nodes": [], "edges": [], "ungrouped": None}

    all_ids: List[str] = [e["id"] for e in processes + requirements + test_cases_kg]
    edges = kg.get_edges_for_entities(all_ids)

    req_to_process = {e["from_id"]: e["to_id"] for e in edges if e["relation"] == Relation.PART_OF.value}
    tc_to_req = {e["from_id"]: e["to_id"] for e in edges if e["relation"] == Relation.TESTS.value}

    frs_by_id = {
        r["id"]: {"test_types_needed": (r.get("props") or {}).get("test_types_needed") or []}
        for r in requirements
    }
    test_cases = [
        {"requirement_id": tc_to_req.get(tc["id"]), "test_type": (tc.get("props") or {}).get("test_type", "")}
        for tc in test_cases_kg if tc["id"] in tc_to_req
    ]

    nodes = []
    covered_req_ids: set = set()
    for p in processes:
        req_ids = [rid for rid, pid in req_to_process.items() if pid == p["id"]]
        covered_req_ids.update(req_ids)
        cov = _node_coverage(req_ids, frs_by_id, test_cases)
        props = p.get("props") or {}
        nodes.append({
            "id": p["id"],
            "name": p.get("name", p["id"]),
            "description": props.get("description", ""),
            "navigation_path": props.get("navigation_path", ""),
            "roles": props.get("roles") or [],
            "complexity": props.get("complexity", ""),
            "priority": props.get("priority", ""),
            "fr_ids": req_ids,
            "fr_count": len(req_ids),
            "execution_status": _execution_status(props.get("execution_summary") or {}),
            **cov,
        })

    process_ids = {p["id"] for p in processes}
    style_by_relation = {Relation.PRECEDES.value: "sequence", Relation.REQUIRES.value: "dependency"}
    map_edges = [
        {"from": e["from_id"], "to": e["to_id"], "style": style_by_relation[e["relation"]]}
        for e in edges
        if e["from_id"] in process_ids and e["to_id"] in process_ids and e["relation"] in style_by_relation
    ]

    orphan_req_ids = [r["id"] for r in requirements if r["id"] not in covered_req_ids]
    ungrouped = None
    if orphan_req_ids:
        cov = _node_coverage(orphan_req_ids, frs_by_id, test_cases)
        ungrouped = {
            "id": "UNGROUPED",
            "name": "Ungrouped Requirements",
            "description": "Requirements not linked to a business process in the knowledge graph.",
            "navigation_path": "",
            "roles": [],
            "complexity": "",
            "priority": "",
            "fr_ids": orphan_req_ids,
            "fr_count": len(orphan_req_ids),
            **cov,
        }

    return {"map_type": "project_graph", "nodes": nodes, "edges": map_edges, "ungrouped": ungrouped}
