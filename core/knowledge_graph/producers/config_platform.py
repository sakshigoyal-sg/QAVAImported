"""
Configuration-platform producer (2026-11-01): writes the requirement →
document → config item → change → verification chain into the project's
graph, so traceability questions ("which requirements are configured but not
tested", "which changes depend on a pending integration") can be answered by
graph traversal as well as by the platform's own tables.

All entities are project-scoped (never GOVERNED_GLOBAL) and keyed with
deterministic identity_keys, so re-running is idempotent. The tables in
core/config_platform/store.py stay the source of truth; this mirrors them.
"""
from __future__ import annotations

from typing import Dict, List

from ..entity_types import EntityType
from ..ingestion import EdgeObservation, Observation, ObservationBatch
from ..relations import Relation


def _ci_key(project_id, obj: str, field: str, scope: str) -> str:
    return f"ci:{project_id}:{obj.lower()}:{field.lower()}:{scope.lower()}"


def build_design_batch(project_id: int, documents: List[Dict], requirements: List[Dict],
                       integrations: List[Dict]) -> ObservationBatch:
    pid = str(project_id)
    obs: List[Observation] = []
    edges: List[EdgeObservation] = []
    for d in documents:
        obs.append(Observation(ref=f"doc:{d['id']}", entity_type=EntityType.DOCUMENT,
                               name=f"{d['doc_type']} {d['title']} v{d['version']}",
                               props={"doc_type": d["doc_type"], "version": d["version"], "sha256": d["sha256"]},
                               origin="document_extraction", source_ref=f"document:{d['id']}",
                               identity_key=f"doc:{pid}:{d['id']}"))
    seen_ci = set()
    for r in requirements:
        ref = f"req:{r['id']}"
        obs.append(Observation(ref=ref, entity_type=EntityType.REQUIREMENT, name=r["text"][:200],
                               props={"status": r["status"], "kind": r["kind"], "page": r.get("page"),
                                      "section_path": r.get("section_path"), "quote": r["quote"][:500]},
                               origin="document_extraction", source_ref=f"document:{r['document_id']}",
                               identity_key=f"dreq:{pid}:{r['id']}"))
        edges.append(EdgeObservation(from_ref=ref, to_ref=f"doc:{r['document_id']}",
                                     relation=Relation.DERIVED_FROM, origin="document_extraction"))
        if r.get("target_object") and r.get("target_field"):
            key = _ci_key(pid, r["target_object"], r["target_field"], r.get("scope") or "")
            ci_ref = f"ci:{key}"
            if key not in seen_ci:
                seen_ci.add(key)
                obs.append(Observation(ref=ci_ref, entity_type=EntityType.CONFIG_ITEM,
                                       name=f"{r['target_object']}.{r['target_field']}"
                                            + (f" ({r['scope']})" if r.get("scope") else ""),
                                       props={"object": r["target_object"], "field": r["target_field"],
                                              "scope": r.get("scope") or ""},
                                       origin="document_extraction", identity_key=key))
            edges.append(EdgeObservation(from_ref=ref, to_ref=ci_ref, relation=Relation.SPECIFIES,
                                         origin="document_extraction"))
    for i, it in enumerate(integrations):
        ref = f"int:{i}"
        obs.append(Observation(ref=ref, entity_type=EntityType.INTEGRATION, name=it["name"][:200],
                               props={k: it.get(k) for k in ("source_system", "target_system", "interface",
                                                             "direction", "status", "missing_fields")},
                               origin="document_extraction",
                               identity_key=f"int:{pid}:{it['source_system']}:{it['target_system']}:{it['interface']}".lower()))
        # DEPENDS_ON only where the documents say so: the integration's own
        # name or documented mapping mentions the configured object.
        evidence = f"{it.get('name', '')} {it.get('data_mapping', '')}".lower()
        for ci in seen_ci:
            obj = ci.split(":")[2]
            if obj and obj in evidence:
                edges.append(EdgeObservation(from_ref=f"ci:{ci}", to_ref=ref, relation=Relation.DEPENDS_ON,
                                             origin="document_extraction"))
    return ObservationBatch(project_id=pid, source_type="document_extraction", observations=obs, edges=edges)


def build_change_batch(project_id: int, request: Dict, checks: List[Dict]) -> ObservationBatch:
    pid = str(project_id)
    plan = request.get("plan") or {}
    obj = plan.get("object") or "Department"
    scope = plan.get("scope") or ""
    obs = [Observation(ref="chg", entity_type=EntityType.CONFIG_CHANGE, name=request["title"][:200],
                       props={"state": request["state"], "task_code": request["task_code"],
                              "operation": request["operation"], "environment_id": request["environment_id"]},
                       origin="execution_feedback", source_ref=f"change:{request['id']}",
                       identity_key=f"chg:{pid}:{request['id']}")]
    edges = []
    for field in (plan.get("target") or {}):
        key = _ci_key(pid, obj, field, scope)
        obs.append(Observation(ref=f"ci:{key}", entity_type=EntityType.CONFIG_ITEM, name=f"{obj}.{field}",
                               props={"object": obj, "field": field, "scope": scope},
                               origin="execution_feedback", identity_key=key))
        edges.append(EdgeObservation(from_ref="chg", to_ref=f"ci:{key}", relation=Relation.MODIFIES,
                                     origin="execution_feedback"))
    for c in checks:
        ref = f"chk:{c['id']}"
        obs.append(Observation(ref=ref, entity_type=EntityType.VERIFICATION_CHECK,
                               name=f"{c['check_type']} {c['subject']}: {c['status']}",
                               props={"status": c["status"], "check_type": c["check_type"],
                                      "executed": bool(c["executed"])},
                               origin="execution_feedback", identity_key=f"chk:{pid}:{c['id']}"))
        edges.append(EdgeObservation(from_ref="chg", to_ref=ref, relation=Relation.VERIFIED_BY,
                                     origin="execution_feedback"))
    return ObservationBatch(project_id=pid, source_type="execution_feedback", observations=obs, edges=edges)
