"""
Mirror the configuration platform's traceability chain into the project's
knowledge graph (core/knowledge_graph/producers/config_platform.py). Best
effort: the platform's own tables stay the source of truth, so a graph write
failure is logged and never blocks extraction or a change request.
"""
from __future__ import annotations

import logging

from core.config_platform import store

logger = logging.getLogger(__name__)


def sync_design(project_id: int) -> dict:
    try:
        from core.design_extraction import consolidated_integrations
        from core.knowledge_graph.graph import KnowledgeGraph
        from core.knowledge_graph.ingestion import submit_observations
        from core.knowledge_graph.producers.config_platform import build_design_batch

        batch = build_design_batch(project_id, store.list_documents(project_id),
                                   [r for r in store.list_requirements(project_id) if r["status"] != "outdated"],
                                   consolidated_integrations(project_id))
        res = submit_observations(KnowledgeGraph(), batch)
        return {"ok": res.ok, "created": res.entities_created, "merged": res.entities_merged,
                "edges": res.edges_written, "errors": res.errors[:5]}
    except Exception:
        logger.exception("knowledge-graph sync of design documents failed (non-blocking)")
        return {"ok": False}


def sync_change(project_id: int, request_id: int) -> dict:
    try:
        from core.knowledge_graph.graph import KnowledgeGraph
        from core.knowledge_graph.ingestion import submit_observations
        from core.knowledge_graph.producers.config_platform import build_change_batch

        req = store.get_change_request(project_id, request_id)
        res = submit_observations(KnowledgeGraph(), build_change_batch(project_id, req,
                                                                        store.list_checks(project_id, request_id)))
        return {"ok": res.ok, "created": res.entities_created, "edges": res.edges_written, "errors": res.errors[:5]}
    except Exception:
        logger.exception("knowledge-graph sync of a change request failed (non-blocking)")
        return {"ok": False}
