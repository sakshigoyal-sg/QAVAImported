---
name: knowledge-graph-governance
description: Use for governing what enters the project-scoped knowledge graph: reference modules and the Process Map, scoped statistics, producers, shared GOVERNED_GLOBAL entities, dedup, dangling edges and tenant scoping. Complements knowledge-graph-change, which is the code-change checklist.
---

# Knowledge graph governance

Reference: `docs/architecture/knowledge-graph.md`, `docs/reference/tenant-scope.md`. Code checklist: `knowledge-graph-change`.

- **Two kinds of entity.** Project entities belong to one project; release and module reference data is `GOVERNED_GLOBAL` and shared. Never write one project's state as global.
- **Reads are scoped.** Non-privileged callers use `KnowledgeGraph(visible_project_ids=[...])` (`_kg_for_user`); the default constructor is the full graph for internal callers only.
- **Module vocabulary** comes from `data/oracle_module_registry.json` (canonical Oracle names, aliases). A module already present under another name is not added twice; unresolved names stay unresolved, never guessed.
- **Process Map** lists every module of a project's pillars; modules with no tests show as gaps. Reference modules are seeded with `scripts/seed_reference_modules.py` (dry run first).
- **Integrity:** every edge endpoint must exist; scoped statistics must count `covered_modules` per project; re-seeding repairs entity collapse (`seed_from_kb_entry`).
- **Provenance:** every governed entity traces to a source (register row, taxonomy, registry). No entity from model memory.
- **Before merging a graph change:** run `tests/test_knowledge_review_fixes.py`, `tests/test_release_knowledge.py`, `tests/test_kb_tenant_scoping.py`; a producer change also needs a dry-run count before and after.
