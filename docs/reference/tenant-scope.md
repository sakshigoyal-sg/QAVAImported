<!-- Moved verbatim from CLAUDE.md on 2026-12-01 (context diet). Paths in this file are repo-root-relative. -->


## Tenant-Scope Enforcement (G1-1, 2026-11)

Cross-tenant isolation for customer KB/test-case data, implemented in two steps:

- **Step 1 (KB containment)** — `core/knowledge_base.py` entries and `kb_tc_index` rows
  carry `project_id`/`scope_level`/`knowledge_tier`/`provenance_status`; read-time gates
  (`_entry_in_scope`/`_row_in_scope`) exclude quarantined/cross-project content. All 1372
  legacy KB files migrated to `provenance_status="quarantined"`
  (`scripts/migrate_kb_legacy_quarantine.py`, one-time, already run).
- **Step 2 (`core/scope_context.py`)** — `ScopeContext`/`resolve_scope(current_user,
  requested_project_id)` is the one place a request's project claim (body field, stored
  job.project_id, mesh payload key, workflow context key) gets verified against DB-recorded
  visibility (`core.database.get_project_for_user`'s owner/org/super_admin rule — the same
  one `_kg_for_user` already used) rather than trusted as-is. `ScopeDeniedError` on failure;
  callers never fall back to unscoped. `visible_project_ids(current_user)` generalizes
  `_kg_visible_project_ids`. Wired in at: chat-session creation (`POST
  /api/test-chat/message`), `GET /api/audit` (now filters by the caller's visible projects —
  `core.audit.get_audit_log`'s new `project_ids` IN-filter), `POST
  /api/agents/mesh/dispatch` (every capability's payload `project_id`, not just
  `PREDICT_REGRESSION`), `POST /api/v1/workflows/run` (context `project_id`), and
  background-job mid-run revalidation (`app.py::_revalidate_job_scope`, called before each
  job's main KB read/write phase in `run_generation_job`/`run_impact_job` — catches
  membership revoked after job creation, not just at creation time). The KG test-case
  semantic index (`core/tc_semantic_index.py`, ChromaDB `COLLECTION_KG_TC`) now carries
  `project_id` metadata and `semantic_tc_search`'s `caller_project_id` filter (closes a Step 1
  known gap).
- **`core/repository_scope.py::require_scope()`** remains the separate "a query forgot to
  pass any scope at all" guard (not yet called from any `core/database.py` site) — use
  `resolve_scope()` to produce a legitimate scope value, `require_scope()` to guard a
  repository-layer call with it.
- **Step 3 (`project_members`, 2026-11-04) — Project-Level Membership Enforcement.**
  `_project_visibility_where()` (`core/database.py`) no longer grants same-org `org_admin`
  visibility: it now reads **owner OR explicit `project_members` row**, for every non-`super_admin`
  role. This reverses ADR-034's org-level-grouping choice (`docs/DECISIONS.md`) after a reviewer's
  regression test showed same-org `org_admin` access let anyone with that role read another
  project's private KB/chat/job/embedding data — broader than the approved v3 access model allows.
  `super_admin` is unchanged (sees everything); mutating routes stay on the separate, untouched
  owner-only `get_project()`. Because `get_project_for_user`/`get_visible_projects`/`resolve_scope`/
  `visible_project_ids`/`_kg_for_user` all share this one function, the fix applies automatically
  across KB, chat, audit, workflows, agent mesh, jobs, embeddings, and Knowledge Graph — no other
  call site changed. New data-access functions: `add_project_member`/`remove_project_member`/
  `is_project_member`/`list_project_members` (`core/database.py`), each membership grant/revoke
  logged via `core.audit.AuditEvent.PROJECT_MEMBER_ADDED`/`PROJECT_MEMBER_REMOVED`. Membership is
  binary (exists = access) — `project_members.role` is stored but not yet interpreted for
  graduated permissions. No membership-management UI/routes exist yet (`list_project_members` is
  for testability only) — a deliberate, separate follow-up, not part of this step.
- **VAPT-006 (2026-11-10)** — `core/database.py`'s `search_test_cases_sync`/`get_full_tc_by_name_sync`/
  `find_tests_by_feature_tags_sync` are UNSCOPED internals; production code must use the
  `core/kb_scoped_queries.py` siblings (new: `find_tests_by_feature_tags(..., project_ids=)`), enforced by
  `tests/test_vapt_batch2_isolation.py`. `generate_flow_steps_from_kb(query, module, project_id)` and
  `chat_test_generator._hydrate_kb_hits(hits, project_id)` return nothing without a project;
  `OracleReleaseIntelligence(visible_project_ids=...)` (None = privileged) reads impact KB entries via
  `KnowledgeBase.iter_entries`, default = shared content only — `/api/intelligence/*` pass `visible_project_ids(user)`.
- **Closed (SEC-070, 2026-11-08; re-verified 2026-11-22)**: `agent/memory.py`/`agent/redis_memory.py`
  now namespace every `AgentMemory` by `MemoryScope` (`project:<id>` or `global`) — both the JSON
  file path and the Redis key are per-namespace, a state document stamped for one namespace is
  refused by another, and `AgentMemory.for_scope_context()`/`memory_for_user()` are the only
  request-path constructors, both routing through `core.scope_context.resolve_scope`. The only
  direct `AgentMemory(...)` call left in the app is `agent/agent.py`'s CLI entry point
  (`run_agent.py --project <id>` / `--platform-global`), confirmed via
  `grep -rn "AgentMemory("`. Any future mesh capability reading it must still gate with
  `core.scope_context` first — the gate itself already exists, nothing new to build.
- Tests: `tests/test_scope_context.py`, `tests/test_scope_context_routes.py`,
  `tests/test_job_scope_revalidation.py`, `tests/test_tc_semantic_index_scoping.py`,
  `tests/test_kb_tenant_scoping.py`, `tests/test_project_membership.py`.
