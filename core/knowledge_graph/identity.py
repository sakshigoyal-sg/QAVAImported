"""
Entity identity/normalization for the knowledge graph — shared by every ingestion
producer (test-generation extraction today; video/browser discovery, execution
feedback, and manual correction later), so "is this the same business process I've
already seen" is answered one way, everywhere, not reinvented per producer.

Normalization is exact/near-exact string matching (whitespace-collapsed, lowercased) —
the same discipline already used for scenario dedup in core/test_generator.py's
_build_scenario_inventory. Deliberately not embeddings-based semantic matching; that's
a standing decision in this codebase, not an oversight here.
"""
from __future__ import annotations

import re
from typing import Optional

from .entity_types import EntityType
from .graph import KnowledgeGraph


def normalize_name(name: str) -> str:
    """Whitespace-collapsed, lowercased. Wording variations of the same underlying
    entity (e.g. two documents naming a process slightly differently) are an accepted,
    stated limitation — not resolved here, same as the existing scenario-dedup pass."""
    return re.sub(r"\s+", " ", (name or "").strip().lower())


def resolve_identity(kg: KnowledgeGraph, entity_type: EntityType, name: str,
                      project_id: str = "") -> Optional[str]:
    """Return the existing entity id for this (type, normalized name, project), or
    None if no such entity exists yet. Read-only — callers decide what to do next
    (create new vs. merge an observation into the existing entity); this function
    doesn't write anything itself, so it's safe to call speculatively."""
    target = normalize_name(name)
    if not target:
        return None
    # kg_entities has no normalized-name column — find_entities' name_contains is a
    # substring LIKE match, not exact, so candidates are normalized in Python here
    # rather than pushed into SQL. At this codebase's data volume (KB entries,
    # per-project process counts) this is the same tradeoff already made elsewhere
    # (e.g. review-queue dedup), not a new one.
    candidates = kg.find_entities(entity_type, project_id=project_id, limit=500)
    for c in candidates:
        if normalize_name(c.get("name", "")) == target:
            return c["id"]
    return None
