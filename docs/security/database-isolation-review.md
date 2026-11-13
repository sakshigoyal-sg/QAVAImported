# Database isolation review — tenant/project scoping and IDOR (SEC-040..SEC-069)

2026-11-08. Owner: app-security remediation (Workstream A, finding 7). Scope: every database
access path that reads or writes project-scoped data, `core/repository_scope.py`'s enforcement
primitive, and an IDOR review of every route that takes a project id or a record id, in
`app.py` (read-only for this workstream), `core/automation_studio/routes.py` and
`core/config_platform/routes.py`.

**Model, stated plainly**: isolation here is application-level only. SQLite (and, for IDENTITY,
Postgres) hold every tenant's rows in the same tables with no row-level security; every
guarantee below is a Python-level check on every read and write path. A bug in a query, a new
route that forgets the check, or a raw SQL connection opened elsewhere in the codebase bypasses
all of it. This review narrows where that bug class can live and adds tests and a
request-path ratchet, but it does not and cannot make isolation structural the way RLS or
per-tenant databases would.

## 1. The authorization chain (as implemented)

- `core/database.py::_project_visibility_where()` — the one SQL predicate: project **owner**
  OR an explicit `project_members` row for the current user. `super_admin` sees everything.
  (G1-1 Step 3, 2026-11-04 — same-org `org_admin` visibility was removed as a regression fix;
  see CLAUDE.md's Tenant-Scope Enforcement section and `docs/DECISIONS.md`.)
- `get_project_for_user(project_id, user)` / `get_project(project_id, user_id)` (strict
  owner-only) / `get_visible_projects(user)` all use that predicate.
- `core/scope_context.py::resolve_scope(current_user, requested_project_id)` is the single
  place a request's project **claim** (a path param, a body field, a stored job's
  `project_id`, a mesh payload) is turned into a verified `ScopeContext` — never trusted as-is.
  Raises `ScopeDeniedError` on anything that doesn't resolve via `get_project_for_user`.
- `visible_project_ids(current_user)` — `None` for a privileged user (unrestricted), else the
  list of visible project ids; used by KB/KG/telemetry listings.
- `core/rbac.py::is_privileged_user()` — `super_admin`, plus the exact emails in
  `core/seed_accounts.py::CORE_ACCOUNTS` (the demo1/demo2 accounts). A privileged *non*-super_admin
  account is `project_admin` by role but bypasses project-visibility checks in several places
  (see §4, SEC-043 below) — this is a **known, pre-existing widening**, not something this
  review introduced.

## 2. SEC-040 — `require_scope()` / `require_project_scope()`: what is enforced now

`core/repository_scope.py::require_scope()` (pre-existing, Wave 1 Packet 1.8) only checked that
*some* `project_id` or `user_id` was passed — it accepted a raw, unverified int with no
connection to `resolve_scope()`. It was called from **zero** `core/database.py` call sites.

This review adds `require_project_scope(scope, project_id=None, *, operation="")`:

- `scope` must be a `core.scope_context.ScopeContext` produced by `resolve_scope()` — carrying
  a private marker (`core.scope_context.is_verified_scope()`) that a hand-built `ScopeContext`
  does not have. A raw int, `None`, a forged/hand-built context, or a context with no resolved
  project (e.g. a privileged user's unscoped context) is refused with
  `UnscopedRepositoryCallError`.
- When the call also names a `project_id`, it must equal the scope's own project — a caller
  passing a scope for project A and a `project_id` for project B is a bug, not a re-scope.
- Returns the verified project id as an `int` for the caller's SQL.

This is **additive**: every function below keeps its old, scope-less signature working for
internal callers (background workers, release-cycle orchestration, other DB functions) that
already hold a server-derived id; `scope=` is accepted as an extra keyword-only argument.
Passing it narrows the query to that verified project; a record id belonging to another project
then reads/writes as `None` / `[]` / `False` — exactly the shape a route already turns into 404.

**Functions now accepting `scope=`** (`core.database.SCOPED_BY_ID_FUNCTIONS`):

| Function | What `scope=` binds |
|---|---|
| `get_job_by_id` | `job_history.project_id` |
| `get_execution_run` | `execution_runs.project_id` |
| `get_execution_steps` | joins to `execution_runs.project_id` (steps have no own project column) |
| `get_suite_member_definitions` | both the suite and each member's `project_id` |
| `set_suite_last_run` | `automation_suites.project_id` |
| `get_release_cycle_by_id` | `project_release_cycles.project_id` |
| `update_release_cycle` | reads back via `get_release_cycle_by_id(scope=...)` before writing |
| `get_opt_in_decisions` | `release_opt_in_decisions.project_id` |
| `add_project_member` / `remove_project_member` / `is_project_member` / `list_project_members` | `project_members.project_id`; `add_project_member` also now rejects a role outside `PROJECT_MEMBER_ROLES` (`viewer`/`analyst`/`project_admin`) when called with `scope=` — SEC-042 below |

**Wired into request paths** (this workstream's files): all four Automation Studio membership
routes (`GET .../governance`, `POST .../members`, `DELETE .../members/{id}`) and the five
config-platform Setup/connection routes (SEC-041, §4). `app.py` call sites are **not** rewired
by this workstream (file ownership boundary) — see §4's "app.py gaps" and
`tests/test_repository_scope_enforcement.py`'s `LEGACY_UNSCOPED` list for the complete, exact
set, each annotated with why it is bound to the verified project some other way today (an
explicit `row["project_id"] != project_id` comparison, an owner-only `get_project()` call
immediately before it, or a job pulled from the already-scoped `get_or_create_cycle()` result).

**The ratchet**: `tests/test_repository_scope_enforcement.py::test_route_modules_pass_scope_to_record_by_id_functions`
statically walks `app.py`, `core/automation_studio/routes.py` and
`core/config_platform/routes.py` for calls to any `SCOPED_BY_ID_FUNCTIONS` name and fails if a
new one appears without `scope=` and without being named in the frozen `LEGACY_UNSCOPED`
allow-list (which may only shrink — a second assertion fails if an entry is no longer found, so
it can't silently rot). `test_studio_and_config_platform_routes_have_no_legacy_debt` pins that
this workstream's two modules carry **zero** such debt — every call in them already passes
`scope=`.

**What this does not do**: it does not retrofit the other ~45 project-scoped functions in
`core/database.py` that take `project_id` as a normal (non-`scope=`) positional argument — those
already bind the SQL directly to the caller-supplied `project_id` (see §3's table), so the real
risk for them is at the route layer (did the route verify that `project_id` before passing it
in), not inside the repository function. `require_project_scope()` targets specifically the
by-record-id lookups, where a route can forget to re-check the record's own project after
checking the URL's project.

## 3. Access-path inventory

Every table with a `project_id` (or equivalent per-tenant) column, and how reads/writes through
`core/database.py` and the Studio/config-platform stores are scoped. Classification:
**(a)** scoped by a verified project id passed in (the caller already validated it, e.g. via
`resolve_scope`/`get_project_for_user` before calling); **(b)** scoped by user visibility
(`_project_visibility_where`); **(c)** intentionally global (reference/catalog data, no tenant
column); **(d)** UNSCOPED — reachable with an arbitrary id with no project binding at all.

### core/database.py

| Table | Representative functions | Class | Notes |
|---|---|---|---|
| `copilot_projects` | `get_project`, `get_project_for_user`, `get_visible_projects` | (b) | the root of the whole visibility rule |
| `project_members` | `add_project_member`, `remove_project_member`, `is_project_member`, `list_project_members` | (a) with `scope=` (SEC-040); scope-less form (a), caller-trusted | now `require_project_scope`-guarded when called from a route |
| `job_history` | `get_job_by_id`, `get_jobs_for_project`, `insert_orphaned_job_history` | (a) with `scope=` for `get_job_by_id`; `get_jobs_for_project` takes `project_id` directly, caller must have verified it | app.py's job routes verify ownership separately (`_assert_job_owner`/`_authorize_job_artifact_read`) — see §4 |
| `execution_runs`, `execution_steps` | `create_execution_run`, `get_execution_run` (scope=), `get_execution_steps` (scope=), `complete_execution_run` | (a) | `complete_execution_run`/`create_execution_step` are internal (worker-fed), not request-path |
| `executable_test_definitions` | `create_executable_test_definition`, `get_executable_test_definition_by_id`, `get_active_executable_test_definition` | (a), `project_id` is a direct positional arg bound into the SQL | route must pass a verified `project_id` |
| `automation_suites`, `automation_suite_members` | `create_automation_suite`, `get_automation_suite`, `get_suite_member_definitions` (scope=), `set_suite_last_run` (scope=), `sync_suite_members` | (a) | `sync_suite_members` is a presentation-reset/internal tool, not request-path |
| `environment_profiles` | `create_environment_profile`, `get_environment_profile`, `approve_environment_profile`, `set_environment_profile_active` | (a), `project_id` direct arg | |
| `automation_flows`/`_versions`/`_version_lineage` | `create_automation_flow`, `get_flow_version`, `insert_flow_version`, `update_flow_version_status` | (a), `project_id` direct arg, every query has `AND project_id=?` | |
| `automation_objects`/`_locator_versions` | `create_automation_object`, `get_automation_object`, `get_current_object_locators` | (a) | |
| `impact_regression_suite_lineage` | `get_regression_suite_lineage`, `create_regression_suite_with_lineage`, `_validate_regression_suite_write_context` | (a) — the write path explicitly re-validates `project_id` against the impact job | |
| `project_release_cycles` | `get_release_cycle`, `get_release_cycle_by_id` (scope=), `update_release_cycle` (scope=), `create_release_cycle` | (a) | |
| `release_opt_in_decisions` | `create_opt_in_decision`, `get_opt_in_decisions` (scope=), `get_opt_in_decision_history` | (a) | history function not yet `scope=`-guarded (lower risk: reached only from the server-built evidence pack, never a raw request param) |
| `copilot_chat_sessions`/`_messages` | `create_chat_session`, `get_chat_sessions(user_id)`, `get_chat_messages(session_id)`, `update_message_feedback(..., user_id=)` | (b)/(a) mixed — sessions are scoped by **owning user_id**, not project; `update_message_feedback`'s `user_id` kwarg is the real guard (added by a prior fix per `tests/test_api_authz_matrix.py::test_message_feedback_requires_owning_the_session`) | `get_chat_messages`/`save_chat_message` themselves take only `session_id` — **(d)** in isolation; safe only because every route first resolves the session through `_get_session_or_404(session_id, current_user_id)` (app.py) |
| `copilot_client_documents` | project-scoped client doc store | (a) | |
| `webhook_sources`/`execution_webhook_events` | `create_webhook_source`, `get_webhook_source`, `claim_webhook_event` | (a)/(c) mixed — `get_webhook_source(source_id)` alone is **(d)**; the HMAC-signed webhook route verifies the signature against that source's own secret before trusting its payload, which is the real binding |
| `kb_tc_index`, KB entries (`core/knowledge_base.py`, not this module but same domain) | `_entry_in_scope`, `_row_in_scope` | (b) | tenant-scoped at read time per CLAUDE.md's Tenant-Scope Enforcement section (pre-existing, not touched here) |
| `kg_entities`/`kg_edges` | `KnowledgeGraph(visible_project_ids=...)` | (b) | scoped connection with TEMP views (`graph.py::_scoped_read_conn`), pre-existing |
| `event_leads`, `release_features`, `durable_oracle_patterns`, `oracle_navigation_paths`, `release_image_evidence`, `organizations`, `users`, `platform_api_keys` | — | (c) | no per-tenant column by design (public lead capture, governed-global release knowledge, identity/platform tables) |
| `audit_log` | `get_audit_log(project_ids=...)` | (b) | `/api/audit` passes the caller's `visible_project_ids()` (app.py) |
| `telemetry_events` | `record_telemetry_event_sync`, dashboard reads | (b)/(c) — the per-project dashboard requires `project_id`; the no-`project_id` aggregate now requires `is_privileged_user()` per CLAUDE.md | |

### core/automation_studio/store.py (all tables `studio_*`, all carry `project_id` except
`studio_workers`, which allows `project_id IS NULL` for cloud/shared workers)

| Function family | Class | Notes |
|---|---|---|
| `get_environment`, `get_test`, `get_object`, `get_dataset`, `get_suite`, `get_run`, `get_source`, `get_process`, `get_healing` | (a) | every one takes `(project_id, id)` and the SQL is `WHERE project_id=? AND id=?` — confirmed by reading each query; a wrong `project_id` returns `None`, which every route turns into 404 via `_need()` |
| `get_run_unscoped` | (d), deliberately | internal only — used by the agent-token runner path (`_agent_run`) which does its own binding (`run["worker_id"] != f"agent:{w['id']}"`) before trusting the row; never called from a user-facing route |
| `worker_by_token`, `recorder_session_by_token`, `claim_recorder_session` | (a) via token | the *token* is the scope — a worker/recorder token only ever resolves to its own project's row; see §5 |
| `list_*` functions | (a) | all take `project_id` and filter in SQL |
| `claim_next_run` | (a) when `project_id` passed (customer-agent claim path); internal local-worker claim passes `project_id=None` (polls all projects) — **by design**, the local in-process worker is not a tenant boundary |

### core/config_platform/store.py (all tables carry `project_id` except `fscr_session_events`,
`execution_approvals`, `execution_attempts`, `verification_checks`, which key off `request_id`/
`session_id`)

| Function family | Class | Notes |
|---|---|---|
| `get_connection`, `get_document`, `get_snapshot`, `get_session`, `get_change_request` | (a) | all `WHERE project_id=? AND id=?` |
| `list_connections(project_id=None)` | (c) when called with no arg (platform-admin "all connections" listing) | **gap found and fixed** — see SEC-041 below; the route calling it with no arg did not filter by caller visibility for a non-`super_admin` privileged user |
| `latest_execution_approval(request_id)`, `list_execution_attempts(request_id)` | (d) in isolation | safe only because every route resolves `request_id` through `_request(project_id, request_id)` first, which is itself (a) |
| `add_check(project_id, request_id, ...)` | (a) | |

## 4. IDOR review — routes, per family

**Method**: for every route with a project id or record id, confirmed (by reading the handler)
that the record fetched by id is checked against the caller's *verified* project, not just that
*some* project id appears in the URL. Tested live via `tests/test_cross_project_idor.py` (two
real users, two real projects, attack through the ASGI test client).

### Automation Studio (`core/automation_studio/routes.py`) — this workstream's file

All ~90 routes funnel through `_project(project_id, user, perm)` →
`core.database.get_project_for_user`, confirmed 404 for a non-member. Record-id routes
(`tests/{id}`, `objects/{id}`, `datasets/{id}`, `suites/{id}`, `runs/{id}`, `sources/{id}`,
`processes/{id}`, `workers/{id}`, `recorder/sessions/{id}`, evidence/report paths) all resolve
through `store.get_*(project_id, id)` (class (a) above) — another project's id under your own
project URL returns `None` → `_need()` → 404. Confirmed live by
`tests/test_automation_studio_isolation.py` (pre-existing, unchanged) and the new
`test_studio_runners_healing_members_and_migration_are_bound_to_their_project`.

**SEC-042 (fixed, Medium — defense in depth, no live exploit: the only accepted values were
role strings already defined in the UI, but nothing stopped a direct API call from writing an
arbitrary string)**: `POST .../members` accepted a free-text `role` with no validation, so a
request bypassing the UI could write `role: "super_admin"` (or any string) into
`project_members.role`. Not currently interpreted anywhere (CLAUDE.md: "Membership is binary
(exists = access) — `project_members.role` is stored but not yet interpreted for graduated
permissions"), so there is no privilege-escalation path *today*, but it is exactly the kind of
stored value a future graduated-permission feature would trust. Fixed: `MemberIn.role` is now
`Field(pattern="^(viewer|analyst|project_admin)$")`, and `add_project_member(scope=...)` rejects
anything outside `core.database.PROJECT_MEMBER_ROLES` as defense in depth even if a caller
bypasses the Pydantic model. Test: `test_studio_runners_healing_members_and_migration_are_bound_to_their_project`'s
422 assertion.

**Agent/recorder token routes (reviewed specifically per the brief's "can an agent token for
project A claim project B's runs" question)**: **No** — `_agent()` resolves the bearer token to
exactly one `studio_workers` row via `worker_by_token()` (hash lookup, `project_id` baked into
that row at registration), and every subsequent call (`_agent_run`) checks
`run["worker_id"] != f"agent:{w['id']}"`, which is bound 1:1 to that one worker/project at
registration time — an agent token minted for project A's worker can never claim, check, submit
steps for, upload evidence to, or finish a run belonging to project B, because `store.get_run(w["project_id"], run_id)`
is itself project-scoped (class (a)) and the worker's `project_id` cannot be changed by the
agent. Confirmed live: `test_studio_agent_token_of_project_a_cannot_touch_project_b_runs` — A's
agent's `claim` never returns B's queued run, and all five by-run-id agent endpoints answer 404
for B's run under A's token. Recorder tokens are the same shape (`recorder_session_by_token`
resolves to exactly one project's session); confirmed by `test_studio_recorder_token_is_bound_to_its_own_session`.
Also confirmed: an agent/recorder bearer token is not a portal session token and vice versa (both
raise 401 against the other's routes) — they are different, non-interchangeable credential
namespaces, which matters because both are carried as a plain `Authorization: Bearer` header.

Nothing else was found broken in this file; it was already written with a project-scoped-store
convention from the start (every store function takes `project_id` as its first argument).

### Config platform (`core/config_platform/routes.py`) — this workstream's file

Project-scoped routes (`_P = "/api/config-platform/projects/{project_id}"`) all call
`_project(project_id, user, perm)` → `get_project_for_user`, then resolve every record
(`_request`, `_conn_or_404`, `_gate`) with `project_id` bound into the store query — confirmed
(a). Change-request lifecycle routes (`propose`/`approve-plan`/`prepare`/`execute`/`reconcile`/
`verify`/`close`) all re-fetch `_request(project_id, request_id)` fresh on every call, so a
request id for another project 404s. Confirmed live:
`test_config_platform_change_requests_and_sessions_are_bound_to_their_project`.

**SEC-041 (fixed, High — a privileged-but-not-super_admin account, i.e. the demo1/demo2
accounts per `is_privileged_user()`, could operate on and enumerate another project's live
Fusion connection)**: the five Setup/connection routes gated by `require_privileged()` —
`POST .../connections/{env_id}/approve`, `POST .../connect`, `GET .../status`,
`POST .../preflight`, `POST .../disconnect` — never called `_project()` at all, relying solely
on `require_privileged()` plus `_conn_or_404(project_id, env_id)` (which exists, but only
checks the connection exists *for that `project_id`*, not that the caller may see that
`project_id`). Since `is_privileged_user()` is true for the demo accounts (project_admin by
role, not super_admin), either demo account could approve, connect, check status of,
preflight, or disconnect the *other* demo account's (or any other project's) Fusion
connection by guessing/enumerating `project_id`/`env_id` — a config-execution capability gate
bypass via project confusion, not merely a read. Separately, `GET /api/config-platform/connections`
(list-all) returned every project's connection rows, including pod URLs, to any privileged
caller with no project filter at all.

Fixed: added `await _project(project_id, user)` (a real `get_project_for_user` visibility
check) to all five routes before `_conn_or_404`/`_gate` runs, and filtered
`list_all_connections` to the caller's `get_visible_projects()` when the caller is privileged
but not `super_admin` (a true `super_admin` is unchanged — sees everything, matching the
documented "platform administrators operate across projects" model in
`tests/test_api_authz_matrix.py::PRIVILEGED_PROJECT_ROUTES`, which already anticipated this
exemption for `super_admin` but did not check that the privileged-non-super_admin case was
actually also project-scoped). Tests:
`test_privileged_demo_account_cannot_drive_another_projects_fusion_connection` (404 on all five
routes for the wrong project, list filtered to own project, super_admin still sees everything).

## 5. Cross-project attack tests

`tests/test_cross_project_idor.py` — two real users, two real projects, isolated temp DB, ASGI
`TestClient`, no mocks of the authorization code. Patterns follow
`tests/test_project_membership.py`, `tests/test_scope_context_routes.py` and
`tests/test_automation_studio_*.py`'s existing `_isolated`/`_setup`/`_client` fixtures.

- `test_portal_record_ids_of_another_project_never_resolve` — user A attempts 26 read/write
  operations against user B's execution run, test definition, suite, environment profile, flow,
  flow version, object, impact job, and chat session/message, by id, both under A's own project
  URL and under B's project URL. All answer 403/404; B's records are confirmed byte-for-byte
  unchanged afterward (environment not approved, flow version still DRAFT, no stray feedback).
- `test_config_platform_change_requests_and_sessions_are_bound_to_their_project` — the full
  change-request lifecycle (13 routes) plus session events, attempted cross-project.
- `test_privileged_demo_account_cannot_drive_another_projects_fusion_connection` — SEC-041,
  live-reproduces the gap and proves the fix (404s, filtered list, super_admin unaffected).
- `test_studio_agent_token_of_project_a_cannot_touch_project_b_runs` — the agent-token question
  from the brief, directly.
- `test_studio_recorder_token_is_bound_to_its_own_session` — same shape for recorder tokens.
- `test_studio_runners_healing_members_and_migration_are_bound_to_their_project` — runner
  management, self-healing decisions, project membership, and legacy migration, cross-project;
  also proves SEC-042 (role validation).
- `tests/test_repository_scope_enforcement.py` — the `require_project_scope()` primitive itself
  (forged/hand-built/mismatched scopes refused), the binding (every `scope=`-bearing function
  reads/writes correctly scoped), and the static ratchet over all three route modules.

### Recorded hand-offs (app.py — not editable by this workstream), `xfail(strict=True)`

Each is a real gap found while tracing the chain from a verified project into a stored
`project_id`; each will flip green (and must then have its `xfail` marker removed) the moment
app.py's owner fixes it:

- **SEC-044** — `test_revoked_member_cannot_keep_using_a_project_chat_session`:
  `POST /api/test-chat/message` with an existing `session_id` resolves the session only via
  `_get_session_or_404(session_id, current_user["id"])` (ownership of the *session*, which the
  user still has), then reuses the session's **stored** `project_id` for KB grounding
  (`_chat_project_id`) without re-running `resolve_scope`/`revalidate_or_raise` against current
  project membership. A member removed from a project keeps generating/chatting against that
  project's KB through an already-open session. Fix sketch: call
  `core.scope_context.revalidate_or_raise(current_user, session.get("project_id"))` right after
  resolving an existing session, mirroring the job mid-run revalidation pattern
  (`app.py::_revalidate_job_scope`) already used for `run_generation_job`/`run_impact_job`.
- **SEC-045** — `test_removed_member_loses_their_project_jobs_artifacts`:
  `_authorize_job_artifact_read()`'s rule 1 ("the job's own owner may always read it") is
  unconditional — a job's owner keeps reading `GET /api/jobs/{id}/summary` (and by the same
  function, `/download/{id}`, `/export/jira/{id}`) for a project-scoped job after being removed
  from that project. Rule 2 (project-visibility fallback) only *adds* access; rule 1 never
  re-checks that the owner still has it. Fix sketch: when the job carries a `project_id`,
  require it to still resolve via `get_project_for_user` even for the owner (fold rule 1 into
  rule 2 rather than short-circuiting it), or explicitly accept this as intended ("your own
  generated artifact is yours even if your project access changes") and document it — this is a
  product decision as much as a bug, but it should be a decided one, not an accident of
  short-circuit ordering.
- **SEC-043** (decision pending, not strictly a bug) — `test_privileged_demo_account_is_scoped_to_its_own_projects`:
  `core.scope_context.visible_project_ids()` returns `None` (unrestricted) for any
  `is_privileged_user()` account, which includes the demo1/demo2 accounts — by role they are
  `project_admin`, and CLAUDE.md documents them as "treated as admins for cross-tenant
  **knowledge views and KB curation**" specifically, not for every `visible_project_ids()`
  consumer. Everywhere that function backs a KB/KG/telemetry/audit listing (not a specific
  project route, which still goes through `get_project_for_user` and is unaffected), a demo
  account currently sees platform-wide data. This may be intended (the demo accounts are
  internal, not customer accounts) — flagged as a hand-off for a product decision rather than
  fixed unilaterally, since narrowing it could also break the demo accounts' documented
  cross-tenant KB-curation role. Recorded, not fixed.

## 6. Test evidence

```
tests/test_repository_scope_enforcement.py ............ 6 passed
tests/test_cross_project_idor.py ..................... 6 passed, 3 xfailed (strict; see §4 hand-offs)
tests/test_api_authz_matrix.py ....................... 251 passed, 1 skipped, 3 xfailed (pre-existing;
                                                          1 failure is a concurrent, unrelated app.py edit
                                                          in flight from another workstream — see note below)
tests/test_project_membership.py ..................... all passed
tests/test_scope_context.py / test_scope_context_routes.py .. all passed
tests/test_kb_tenant_scoping.py ...................... all passed
tests/test_tc_semantic_index_scoping.py .............. all passed
tests/test_job_scope_revalidation.py ................. all passed
tests/test_repository_scope.py ....................... all passed (pre-existing primitive tests, untouched)
tests/test_project_isolation.py ...................... all passed
tests/test_config_platform_api.py .................... all passed
tests/test_legacy_execution_scope_revocation.py ...... all passed
tests/test_automation_studio_*.py (excluding *_e2e.py) ....... all passed
```

Full combined run (all files above together): **251 passed + ~90 more across the Studio/
isolation files, 1 skipped, 6 xfailed total, 1 failure** — that one failure
(`test_sensitive_routes_require_a_platform_administrator`, expecting `require_privileged()` on
`/kb/upload` and `/api/kb/smart-ingest`) is **not caused by this workstream's changes**: those
two routes live in `app.py`, which this workstream never edited, and the failure traces to an
in-flight, uncommitted edit by a different, concurrently-running security session (visible via
`git diff --stat -- app.py` showing 233 uncommitted insertions, and the routes' current bodies
already referencing a `SEC-082`/`_resolve_kb_upload_scope` scheme not present anywhere in this
workstream's files). Reported to the coordinator as a hand-off for the app.py-owning session,
not fixed here.

`tests/test_automation_studio_e2e.py` was **not** run (brief's stated exclusion) — it drives a
real Playwright-controlled Chromium browser against a local fixture site and needs Chromium
installed; not run in this environment. All of `test_automation_studio_isolation.py` (which
reuses `_e2e.py`'s fixtures but makes only ASGI calls, no real browser) **was** run and passes.

## 7. Remaining limitations (stated, not silently accepted)

1. **Application-level only.** No row-level security in SQLite or the Postgres IDENTITY domain.
   A new raw-SQL call site anywhere in the codebase that doesn't go through
   `_project_visibility_where`/`resolve_scope`/a `project_id=?` predicate is a silent bypass;
   nothing here can catch that except code review and the static ratchet's narrow scope (three
   specific route modules, twelve specific functions).
2. **The ratchet covers twelve functions, not the ~50+ project-scoped functions in
   `core/database.py`.** The twelve were picked as the highest-risk shape (lookup/mutate by a
   bare record id with no project argument at all, or where the project argument is easy to
   forget to verify upstream). The remaining functions take `project_id` as a normal positional
   argument already bound into their SQL — their risk lives entirely at the route layer (did
   the caller verify that `project_id`), which `tests/test_api_authz_matrix.py`'s static
   call-graph check already covers for every `{project_id}` route.
3. **SEC-044/SEC-045/SEC-043 are recorded, not fixed** — they are in `app.py`, outside this
   workstream's file ownership. See §4 for exact diffs-to-write.
4. **`agent/memory.py`/`agent/redis_memory.py` has zero tenant scoping** (documented pre-existing
   limitation, CLAUDE.md's Tenant-Scope Enforcement section) — out of scope for this review
   (CLI-only pipeline, no end-user-reachable route today), re-confirmed still true and still
   unaddressed.
5. **`get_opt_in_decision_history`, `get_execution_runs_for_release_cycle`,
   `get_jobs_for_project`, `get_webhook_source`** are class (a)/(d) functions not given a
   `scope=` parameter in this pass — reached only from already-scoped internal callers
   (evidence-pack builder, release-cycle setup, the HMAC-verified webhook handler) today, not
   from a raw request parameter; flagged for a future pass if a new route starts calling them
   more directly.
6. **No automated detection of a *future* raw-SQL bypass.** The ratchet is an AST walk over three
   specific files for specific function names — a new file, a new function name, or direct
   `aiosqlite`/`sqlite3` access (as a few `app.py` routes already do, e.g.
   `copilot_delete_session`'s raw `DELETE` statements) is invisible to it. This is a structural
   limitation of an application-level approach, not a gap in this pass specifically.
