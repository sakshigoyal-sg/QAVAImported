---
paths:
  - "core/scope_context.py"
  - "core/knowledge_base.py"
  - "core/kb_*.py"
  - "core/knowledge_graph/**"
  - "core/database.py"
  - "core/repository*.py"
---

Before changing project visibility, KB, KG or data access, read `docs/reference/tenant-scope.md`. Keep: `resolve_scope()` for any project claim; no IDENTITY-table join through a non-IDENTITY connection; unscoped helpers are internals, production code uses `core/kb_scoped_queries.py`; schema changes are a step in `core/schema/` plus a regenerated `tests/test_schema_snapshot.py`.
