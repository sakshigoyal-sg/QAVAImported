# Architecture: Knowledge Graph (`core/knowledge_graph/`)

Not covered by CLAUDE.md's existing Data Flows section — this fills that one
confirmed gap (see `docs/ENGINEERING_BASELINE.md`). Everything else about
this repo (impact analysis, debate engine, autonomous agent cycle, RAG
copilot) stays documented in CLAUDE.md itself; don't fork that content here.

## What it's for

A project-scoped graph of business entities (modules, processes, test cases,
requirements, releases, changes, executions) and the relationships between
them, built incrementally as every feature runs. It's the thing that answers
"has this test case ever actually passed" or "which processes have no
requirements-derived coverage" without re-deriving it from raw job outputs
each time.

## Entity types (`entity_types.py`)

`EntityType`: `MODULE`, `PROCESS`, `TEST_CASE`, `REQUIREMENT`, `RELEASE`,
`CHANGE`, `AI_AGENT`, `INTEGRATION`, `KB_ENTRY`, `E2E_SCENARIO`,
`EXECUTION_RUN` (added Phase 4 — one automated test-execution run).
Configuration platform (2026-11-01, always project-scoped): `DOCUMENT` (one customer
design document version), `CONFIG_ITEM` (one Fusion object/field/scope a requirement
specifies), `CONFIG_CHANGE`, `CONFIG_SNAPSHOT`, `ENVIRONMENT`, `VERIFICATION_CHECK`.

## Relation types (`relations.py`)

`Relation`: `BELONGS_TO` (test_case/process → module), `TESTS` (test_case →
process/requirement), `AFFECTED_BY` (test_case/module → change), `REQUIRES`,
`TRIGGERS`, `DEPRECATED_BY`, `REPLACED_BY`, `PART_OF` (process/test_case →
e2e_scenario), `INTRODUCED_IN` (change/ai_agent → release), `USES`
(process/test_case → integration/ai_agent), `TRAINED_FROM` (kb_entry →
test_case, few-shot source), `PRECEDES` (process → process, document order),
`EXECUTED` (execution_run → test_case, Phase 4), `RELATES_TO_PROCESS` (change →
process, added 2026-10-04 — kept distinct from `AFFECTED_BY` because this edge
is Tier-4 shared-terminology *inference* from `producers/release_
relationships.py`, not an Oracle-stated fact; never conflate the two when
reading edge weight/confidence).
Configuration platform (2026-11-01): `DERIVED_FROM` (requirement → document),
`SPECIFIES` (requirement → config_item), `MODIFIES` (config_change → config_item),
`VERIFIED_BY` (config_change → verification_check), `DEPENDS_ON` (config_item →
integration, written only when the integration's documented name or mapping names the
object). Producer: `producers/config_platform.py`, called best-effort by
`core/config_platform/kg_sync.py`; the platform's own tables stay the source of truth
(see `docs/architecture/config-execution.md`).

## The producer pattern

The intended shape for every write into the graph: **job completion → a
producer function in `core/knowledge_graph/producers/` builds an
`ObservationBatch` → `core/knowledge_graph/ingestion.py::submit_observations()`
writes it via `graph.py`**. This is the pattern to follow for new code — see
Invariant 2 below for the current, real exceptions to it (a small number of
direct `add_entity`/`add_edge` call sites that predate or bypass this
pattern; not something to replicate).

Four producers exist today:
- `producers/test_generation.py` — wired into `run_generation_job()` and
  `run_process_map_generate_job()` in `app.py` (two call sites: the main
  test-generation job path and a second path).
- `producers/video_discovery.py` — wired into `run_video_job()` in `app.py`.
- `producers/execution_run.py` — wired into `run_execution_job()` in `app.py`
  (imported as `build_run_batch` to disambiguate from the sibling import at
  the same call site). Creates a first-class `EXECUTION_RUN` entity and an
  `EXECUTED` edge to the test case it ran, so a run is independently
  traceable — not just folded into a process-level rollup.
- `producers/execution_feedback.py` — wired into `run_execution_job()` and
  `copilot_create_execution()` in `app.py`. Merges an execution rollup onto
  an *existing* `PROCESS` entity's evidence. Callers run this **and**
  `execution_run.py` after a completed automated run, not one instead of the
  other — they serve different aggregation levels.

(Anchor these by function name, not line number, when re-locating them —
`app.py` is large and frequently edited; grep the producer import statement,
e.g. `from core.knowledge_graph.producers.execution_run import`.)

Adding a new entity type or producer: see
`.claude/skills/knowledge-graph-change/SKILL.md`.

A fifth producer exists (2026-10-04): `producers/release_relationships.py` —
writes an Oracle release's relationships file (`oracle_fusion_26d_
relationships.json`-shaped) as `GOVERNED_GLOBAL` `CHANGE`/`MODULE`/`PROCESS`/
`INTEGRATION`/`AI_AGENT`/`RELEASE` entities, not project-scoped like the other
four. This is the first producer to use the `governed_global` field added to
`Observation`/`submit_observations()` for this (see "Global vs. project-scoped
entities" below — it threads straight through to `add_entity`'s existing
`governed_global` parameter, which the ingestion boundary couldn't reach
before this addition). Invoked via `scripts/ingest_release_knowledge.py`, not
from an `app.py` job-completion route — release-relationship ingestion is a
standalone, idempotent load, not something that fires per-request.

## Identity (`identity.py`)

`resolve_identity(kg, entity_type, name, project_id)` answers "is this the
same entity I've already seen" — whitespace-collapsed, lowercased exact-match
normalization (`normalize_name()`), the same discipline already used for
scenario dedup in `core/test_generator.py`. Deliberately **not**
embeddings/semantic matching — a standing decision, not an oversight.
Read-only: callers decide whether to create new or merge an observation into
what's found; this function never writes.

## Atomic upsert (`graph.py`)

`KnowledgeGraph.add_entity()` upserts via a single SQL statement using
SQLite's `json_patch`/`json_set` — no read-modify-write race. On conflict:
`props` merge (RFC 7396 JSON merge patch), a `_meta` block
(`observation_count`, `first_observed_at`, `last_observed_at`, `confidence`)
updates atomically in the same statement, and `confidence` is the running
**max**, not the latest value, so a lower-confidence re-observation can't
erode an already-corroborated fact. `verified` is untouched unless the
observation's origin is `"manual_correction"` — JSON-patch's "absent key =
unchanged" semantics make it sticky once true. `add_edge()` follows the same
atomic-upsert pattern for edge `weight`.

**Write failures raise, they are never swallowed** (2026-08-16, ADR-047
follow-up). Both functions raise `graph.py::KGWriteError` if the underlying
SQL genuinely fails to persist — never silently log-and-return an id for
data that isn't actually in the table. `_conn()` sets an explicit 10s
`sqlite3.connect(timeout=...)` (up from Python's 5s default) — this module's
sync `sqlite3` connection shares `data/portal.db` with the rest of the
codebase's async `aiosqlite` connections, and real lock contention under
concurrent writers is confirmed by `tests/test_webhook_security.py`'s
concurrent-delivery test, not a hypothetical. Deliberately **no** additional
manual retry loop on top of that: `timeout=` already maps to SQLite's own
internal `sqlite3_busy_timeout` retry-and-block behavior at the C level, so
a second Python-level retry-with-`time.sleep()` would only add more
synchronous blocking time on top of an already-blocking wait. `add_entity`/
`add_edge`/`submit_observations()` are all still plain synchronous calls, so
any caller invoking them directly without `asyncio.to_thread` blocks the
*whole* event loop for the call's duration, not just the one request.
`app.py::execution_webhook` no longer calls `add_entity` directly (Wave 1
Packet 1.7, ADR-053) — its KG write goes through
`core/knowledge_graph/producers/execution_webhook.py` + `submit_observations()`,
invoked via `asyncio.to_thread` like every other producer call site in
`app.py`, so this blocking concern doesn't apply to that route's write path.
**`core/scenario_builder.py` is a known, unfixed exception to that pattern**:
Wave 2 Packet 2.10 (ADR-058) moved its KG write from direct `add_entity`/
`add_edge` calls to the producer/ingestion boundary (closing the "producers
own KG writes" invariant gap, see Architectural Invariant 2 below), but
`_persist_to_kg`'s `submit_observations()` call is still invoked
synchronously, inline, from `app.py`'s `POST /api/scenarios/build` route
handler (`builder.build(...)` is called directly in that `async def` route
with no `asyncio.to_thread`) — so this route still blocks the event loop for
the KG write's duration, same as before Packet 2.10, just via a different
function name. Packet 2.10's scope was closing the direct-mutation
exception, not this pre-existing, separate blocking issue — recorded here as
still-open, not silently fixed by implication.
Callers that can tolerate one entity failing
inside a larger batch (`seed_from_kb_entry()`, `core/knowledge_graph/
ingestion.py::submit_observations()`) catch `KGWriteError` per-write and
continue; `submit_observations()` never re-raises it, it collects each
failure into `IngestionResult.errors` instead (validation-never-crashes
convention) — a caller that needs the write to have happened, like
`execution_webhook`, checks `result.ok` and raises its own error from that.

## Evidence: two-layer split

- **`evidence_queries.py`** — reads the graph. Pure query functions:
  `find_requirements_without_tests`, `find_tests_never_executed`,
  `find_tests_with_only_failed_results`, `find_stale_evidence`,
  `find_conflicting_observations`, `find_release_impacted_without_evidence`,
  etc. Each returns entities matching one gap/condition — no aggregation, no
  status computation.
- **`core/evidence_engine.py`** — aggregates status. `compute_test_case_evidence_status`,
  `compute_requirement_evidence_status`, `compute_process_evidence_status`,
  and `_aggregate_child_statuses` roll evidence up the
  test_case → requirement → process hierarchy. `get_project_attention_queue`
  is the entry point the Project Dashboard's attention queue actually calls —
  it combines multiple `evidence_queries.py` functions, sorted by severity.

Query and aggregation are separate modules on purpose: `evidence_queries.py`
has no opinion about what a gap *means*; `evidence_engine.py` is the only
place that decides.

The Process Map requests graph statistics and the coverage heatmap for its selected project. The statistics endpoint validates an explicit project through `resolve_scope` and counts that project’s graph plus shared reference entities. With no project selection it uses the caller’s existing visible scope.

## Process Map integration (`project_process_map.py`)

The graph-native counterpart to `core/process_map.py` (which builds a map
from one job's in-memory requirements/test_cases). This module aggregates
`PROCESS`/`REQUIREMENT`/`TEST_CASE` entities already in the graph across
*every* job tied to one project. It reuses `process_map.py`'s coverage math
(`_node_coverage`, `_coverage_color_bucket`) directly rather than
reimplementing it — reshapes graph entities into the same shape those
functions already expect. Same output contract, so the existing frontend
renderer (`pmRender()` in `static/portal.js`) works unmodified against
either source.

## Global vs. project-scoped entities

**Updated 2026-09-01 (Wave 3 Packet 1G, ADR-085) — `traverse()` now accepts
`project_id` too; the two functions match again.** `graph.py::find_entities`
accepts `project_id` as an *optional* filter (`project_id: str = ""`
default), and the underlying query is `WHERE ... AND (project_id=? OR
project_id='')` — so an entity saved with `project_id=""` is visible from
every project's queries, always, by design. `traverse(self, start_id,
relation, direction, depth, entity_type_filter, project_id="")` now applies
the SAME contract on every hop via `_get_neighbors()`, plus a fail-closed
check that `start_id` itself belongs to `{project_id, ''}` before traversing
at all (a foreign start entity returns `[]` immediately, never partially
traverses). Passing `project_id=""` (the default) preserves the exact prior
unscoped behavior for every existing caller — this is additive, not a
behavior change for callers that don't opt in.

**Edge-level provenance (same packet, follow-up review item #2)** — the
entity-level `project_id` join above is necessary but not sufficient: two
entities that are BOTH legitimately global (`project_id=''`, e.g. two
taxonomy nodes) can still be linked by an edge that is really an artifact
of one specific project's ingestion, not a genuinely governed platform-wide
relationship. `kg_edges` gained two columns — `edge_scope` (`'PROJECT'` |
`'GOVERNED_GLOBAL'` | `'UNCLASSIFIED'`) and `edge_project_id` — populated by
`add_edge()` itself from its two endpoints' *current* `project_id`, never
accepted as a caller-supplied argument: both endpoints global →
`GOVERNED_GLOBAL`; exactly one non-blank → `PROJECT` owned by that one; both
non-blank and equal → `PROJECT` owned by that value; both non-blank and
*different* → `add_edge()` raises `KGWriteError` outright (a real
cross-tenant edge is never a legitimate write). `_get_neighbors()` applies
this at the edge level too when `project_id` is supplied: governed-global
edges always pass, project-owned edges pass only for their own project, and
`UNCLASSIFIED` edges — every edge written before this migration, or by any
path that bypasses `add_edge()` — are **excluded entirely** from
project-scoped traversal, fail-closed, never treated as governed-global.
Unscoped traversal (`project_id=""`) ignores `edge_scope` entirely, so
pre-existing unscoped callers are unaffected.

The `find_entities`/edge-scoping behavior above is deliberate for entities
and relationships meant to be shared reference data (e.g. `MODULE` entities,
which represent Oracle Fusion modules generically, not a client's
implementation of one) — not a loophole. It does mean a producer that
accidentally writes a project-scoped entity type (`TEST_CASE`,
`REQUIREMENT`, `PROCESS`, `EXECUTION_RUN`) with an empty `project_id` makes
it globally visible with no error or warning. There is currently no
type-level guard distinguishing "this EntityType is allowed to be global"
from "this one must always carry a real project_id" — that distinction lives
only in producer discipline. New producers for project-scoped entity types
must always pass a real `project_id`; treat a missing one as a bug, not a
default.

## Exact-match lookups for write paths: `find_entity_by_prop`/`find_entities_by_prop`

Added 2026-08-16 (Wave 0 / Packet 0.1 v2, ADR-047) for `app.py::execution_webhook`,
which needed a lookup that does **not** have `find_entities`'s two write-unsafe
properties above: the `OR project_id=''` global fallback, and the default
100/500-row `LIMIT` (a real bug this same packet found — a project with
>500 `TEST_CASE` entities could silently fail to find a valid one via
`find_entities(limit=500)`'s scan-then-filter pattern).

- `find_entity_by_prop(entity_type, project_id, prop_key, prop_value)` — exact
  single-row match on one `props_json` key via SQLite's JSON1 `json_extract`,
  scoped to exactly one project (no global fallback), no row cap, deterministic
  (`ORDER BY created_at DESC` breaks ties on duplicate `prop_value` by
  preferring the newest row — doesn't fix the underlying duplicate-data case,
  e.g. a regenerated test case whose old entity was never cleaned up, just
  makes the read predictable instead of dependent on SQLite's scan order).
- `find_entities_by_prop(...)` — the same query without `LIMIT 1`, for
  aggregation callers that need every matching entity in a project (e.g.
  summing pass/fail counts across every `TEST_CASE` sharing one `kb_entry_id`).

**Use these, not `find_entities`, for any new write path that needs to look
up a specific entity by a props field** — `find_entities`'s global-fallback
and capped-scan behavior are correct for its own read/traversal use cases,
not for a caller about to mutate what it finds.

## Architectural invariants

These are rules, not all-mechanically-enforced today — status noted per rule:

1. **Client/project isolation** *(structurally enforced for `traverse()` as
   of Wave 3 Packet 1G; still opt-in for `find_entities`)* — no entity or
   query result should cross project boundaries. `evidence_queries.py`'s
   functions all take `project_id` and filter by it. `graph.py`'s lower-level
   `find_entities` still does **not** enforce this itself — the `project_id`
   filter is opt-in per caller (see "Global vs. project-scoped entities"
   above); a caller that omits it gets an unscoped read, same as before.
   `traverse()` no longer has this gap: passing `project_id` makes it
   structurally impossible to visit a foreign-project entity OR edge on any
   hop (see "Global vs. project-scoped entities" for the edge-provenance
   mechanism) — but a caller that omits `project_id` still gets the fully
   unscoped legacy behavior, so this invariant still depends on every caller
   of `find_entities` (and every `traverse()` caller that hasn't opted in)
   applying its own project check on the results.
   `tests/test_project_isolation.py` (v1) covers this at the HTTP-route
   layer for 3 routes, including one KG-backed route (`process-map`);
   `tests/test_regression_predictor_project_scoping.py` (Wave 3 Packet 1G)
   covers `graph.py::traverse()`/`_get_neighbors()` directly, including the
   shared-global-node hard case and edge-provenance isolation.
2. **Producers own KG writes** *(fully enforced — zero known exceptions)* —
   new code should never call `add_entity`/`add_edge` directly outside a
   producer; always go through a producer + `graph.py`. As of 2026-08-16
   (Wave 1 Packet 1.7, ADR-053), `app.py`'s `execution_webhook()` handler was
   closed as an exception — its counter update goes through
   `core/knowledge_graph/producers/execution_webhook.py` +
   `submit_observations()`, same as every other producer. The second and
   last known exception, `core/scenario_builder.py::_persist_to_kg`, was
   closed 2026-08-18 (Wave 2 Packet 2.10, ADR-058) via a new
   `core/knowledge_graph/producers/e2e_scenario.py` — genuinely different
   shape from the execution_webhook producer since it creates a new
   `E2E_SCENARIO` entity and writes edges to already-existing `MODULE`/
   `TEST_CASE` entities (bridged by submitting those existing entities as
   observations too, with their real graph id as `identity_key`, so
   `submit_observations()`'s batch-local `ref_to_id` can resolve the edges —
   see that module's own docstring). The same packet also fixed a latent
   tenant-isolation bug found during its own review: the module lookup
   inside `_persist_to_kg` called `find_entities(EntityType.MODULE,
   name_contains=...)` with no `project_id`, which (per "Global vs.
   project-scoped entities" above) skips the project filter entirely and
   could match a same-named module belonging to a different tenant's
   project — fixed by passing `project_id` through.
   `grep -rn "\.add_entity(\|\.add_edge(" --include=*.py . | grep -v core/knowledge_graph/`
   returns nothing outside comments referencing this history — confirmed
   2026-08-18, re-run this check before trusting the claim stays true.
3. **Execution evidence is not retroactively rewritten** *(implemented, as
   scoped)* — each `execution_run` row is created once (`RUNNING`) and
   completed exactly once (`complete_execution_run()` sets its terminal
   status, page URL, failure classification, etc.) — that single
   RUNNING→terminal transition is the row's only legitimate mutation.
   Historical runs are never edited after completion; new evidence always
   arrives as a new `run_id`. (`core/database.py::complete_execution_run`'s
   own docstring states this precisely: "`execution_runs` stays append-only
   across DIFFERENT runs... but each run's own row is legitimately mutated
   exactly once here to record its outcome.")
4. **Derived status comes from evidence** *(implemented)* —
   `core/evidence_engine.py`'s aggregation functions compute status from
   stored evidence; nothing hardcodes or short-circuits a status independent
   of the evidence it's derived from. As of 2026-08-16 (ADR-047 follow-up),
   `graph.py::add_entity`/`add_edge` raise `KGWriteError` on a genuine write
   failure instead of silently logging and returning as if it succeeded (see
   "Atomic upsert" above) — a caller now always gets a signal when evidence
   didn't actually get stored. Aggregation itself still has no way to
   retroactively know about writes that failed and were silently *caught and
   dropped* by an upstream caller (e.g. a best-effort batch producer that
   deliberately continues past one failed entity) — that's a caller-level
   trade-off, not a gap in this invariant.
5. **Client-specific truth must not leak across projects** *(partially
   enforced — same status as #1)* — the same rule as #1, stated from the
   product side: one client's implementation data (FDD facts, config
   workbook findings, SME corrections) must never become another client's
   inferred truth.

## Review fixes, 2026-11 (scoped traversal, batched BFS, TC entity ids)

Found by tracing real flows, each pinned by `tests/test_knowledge_review_fixes.py`:

- **`traverse()` honours a scoped graph.** `KnowledgeGraph(visible_project_ids=[...])` used to
  scope `find_entities` / `get_stats` / `get_module_coverage` only; `traverse()` opened its own
  unscoped connection, so `impact_propagation()` (`GET /api/knowledge-graph/impact`) and the E2E
  scenario builder walked into other tenants' test cases. `traverse()` now reads through
  `_read_conn()`, and `impact_propagation()` runs every change's traversal on its one scoped
  connection (`_traverse_on`). The default (`visible_project_ids=None`) is unchanged.
- **`GLOBAL_ONLY_SCOPE`** (`graph.py`): a sentinel to pass as `project_id=` when a caller has *no*
  verified project but must still stay fail-closed — only `GOVERNED_GLOBAL` reference data and
  global edges qualify. `traverse(project_id="")` still means the legacy unscoped walk.
- **`knowledge_service._query_knowledge_graph(…, project_id)`**: with a project, structurally
  scoped traversal; with none (every caller today), only shared reference entities (blank
  `project_id` AND a type in `_REFERENCE_ENTITY_TYPES`) — it used to put every tenant's test-case
  names into generation prompts as "this project's knowledge graph".
- **Level-batched BFS.** One `IN (...)` query per frontier (chunks of 400) instead of one query per
  node. Same result *set* (asserted against the old per-node algorithm on random graphs, both
  directions, depth 1–3, scoped and unscoped); order within a level may differ.
  `_get_neighbors()` is kept for direct callers.
- **`seed_from_kb_entry` test-case ids.** The id was `tc_<kb8>_<tc_id[:8]>`; real KB test-case ids
  look like `0255cf12-001`, whose first 8 characters are the entry's own prefix, so every case of an
  entry upserted into ONE entity. Measured on the committed `knowledge_base/test_generation`: 3,219
  cases → 498 entities, which under-counted the coverage heatmap and module test-case counts.
  Ids now use the full (sanitised, hashed-when-long) `tc_id`, so ids that were already ≤ 8 safe
  characters are unchanged; a case with no `tc_id` gets a stable name-derived id instead of a
  random uuid per seeding. **Migration note:** entities seeded under the old scheme are not rewritten —
  one stale collapsed entity per old entry remains until it is re-seeded and the old rows cleaned.
- **Checked and found NOT to be a problem:** a composite `kg_entities(project_id, type)` index (the
  existing `idx_kg_project` already narrows to one project; measured ~15 % on 80k entities), and
  `_scoped_read_conn`'s TEMP-view setup (paid once per request now that traversals share the
  connection).
- **Known gaps, not fixed here:** `identity.resolve_identity` only considers the newest 500 entities
  of a type (a project with more can get duplicates for name-keyed producers); deleting a KB entry
  does not cascade into KG entities (their execution evidence is append-only by Invariant 3 — a
  product decision); `KnowledgeGraph.get_stats(project_id)` ignores its `project_id` argument.

## Self-test

Once this doc exists, a fresh session should be able to correctly answer
*"Explain exactly how automated execution updates project status, with file
references"* using only CLAUDE.md and this doc — no further explanation
needed. (Answer shape: `automation/runner.py` completes a run →
`producers/execution_run.py` + `producers/execution_feedback.py` build
observation batches → `ingestion.py::submit_observations()` writes via
`graph.py` → `core/evidence_engine.py` aggregates status on next read →
surfaced via `get_project_attention_queue()` / Project Dashboard.)


### OTM collection projection and rollback

The projection worker shares one SQLite write transaction between the
collection-owned scenario observations, their edges and the ownership ledger.
It rechecks the collection generation under that transaction before any owned
write. Collection rollback takes the same SQLite write lock and commits graph
removal, ledger cleanup and the generation status together. Shared module and
reviewed test-case projection retains its own lifecycle. Caller cancellation
can leave a worker running through commit or rollback. Retrying the same
registration checks and repairs missing projection records without rewriting
complete scenario observations.
