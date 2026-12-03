---
name: knowledge-graph-change
description: Use before touching core/knowledge_graph: entity and relation types, producers, identity and dedup, the five invariants and evidence_engine aggregation.
---

# Skill: Knowledge Graph Change

Use this skill before touching `core/knowledge_graph/` — entity types,
relation types, producers, or the aggregation logic in
`core/evidence_engine.py`. Primary reference is
`docs/architecture/knowledge-graph.md` — read that first; this skill is the
change checklist on top of it, not a re-explanation.

## Checklist for a new entity type

```
1. entity_types.py    — add to the EntityType enum
2. relations.py        — add a new Relation only if a genuinely new edge
                          semantics is needed; reuse an existing one if it fits
3. producers/           — new or updated producer function, building an
                          ObservationBatch (same contract every producer uses)
4. app.py                — wire the producer into the relevant job-completion
                            path (grep existing producer imports in app.py for
                            the insertion-point pattern)
5. graph.py               — never bypass its atomic upsert with a raw INSERT/
                             UPDATE against kg_entities/kg_edges — see
                             Invariant 2 in docs/architecture/knowledge-graph.md
6. evidence_engine.py      — if the new entity/relation affects derived
                             status, update the aggregation functions AND
                             tests/test_phase4_evidence.py
```

## Naming discipline

New entity or process names must resolve against `data/oracle_taxonomy.json`
first (CLAUDE.md's "Knowledge Layer — Non-Goals & Operating Rules", operating
rule 2). New entity *types* not covered by the taxonomy go in
`data/entity_registry.json`, not inline in a producer. Don't invent names
from general LLM knowledge.

## Identity and dedup

Use `core.knowledge_graph.identity.resolve_identity()` to check for an
existing entity before creating a new one — don't hand-roll a second
normalization/dedup scheme. It's deliberately exact-match (whitespace/case
normalized), not embeddings — that's a standing decision, not a gap to fill
opportunistically inside an unrelated change.

## The 5 architectural invariants

Restated from `docs/architecture/knowledge-graph.md` because they're the
actual gate, not just documentation:

1. Client/project isolation — every graph query in project-scoped code
   filters by `project_id`.
2. Producers own KG writes — nothing outside `producers/` calls
   `add_entity`/`add_edge` directly.
3. Execution evidence is append-only — never mutate an execution record in
   place, only supersede it.
4. Derived status comes from evidence — `evidence_engine.py` computes
   status from stored evidence; nothing hardcodes a status independent of it.
5. Client-specific truth must not leak across projects.

## Verification

`./dev/verify` runs `tests/test_phase4_evidence.py` (evidence aggregation
unit/integration tests) and `tests/test_project_isolation.py` (includes a
KG-backed route, `process-map`, specifically to check the graph layer
respects project scoping too, not just the flat `copilot_projects` table).
Both must still pass after any KG change.
