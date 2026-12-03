<!-- Moved verbatim from CLAUDE.md on 2026-12-01 (context diet). Paths in this file are repo-root-relative. -->


## Release Knowledge Layer (implemented 2026-10-04)

Closes the Critical/High gaps from `analysis/portal_knowledge_gaps.md` (an architecture
assessment of how the portal's existing knowledge assets — `core/knowledge_graph/`,
`core/copilot/` RAG, the Navigation Resolver, `data/oracle_taxonomy.json` — should connect
to the already-QC'd external Oracle 26D release audit). Full design docs: `analysis/portal_
knowledge_architecture_assessment.md`, `analysis/portal_knowledge_schema.md`.

- **`core/release_knowledge.py`** — structured access to four new tables (schema in
  `core/database.py`'s `init_db()`): `release_features` (change_register.json-shaped,
  upsert on `release, change_id`), `durable_oracle_patterns` (permanent_oracle_fusion_
  knowledge.json-shaped, upsert on `category, name`), `oracle_navigation_paths` (verified
  Redwood nav paths, merge semantics mirroring `graph.py::add_entity`'s atomic upsert —
  confidence is a running max, never downgraded), `release_image_evidence` (linked by
  `release, change_id`, never vectorized — see the assessment doc §10). All four are
  additive; nothing existing was altered.
- **`core/knowledge_graph/producers/release_relationships.py`** — writes a release's
  relationships file (`oracle_fusion_26d_relationships.json`-shaped) into the graph as
  **`GOVERNED_GLOBAL`** `CHANGE`/`MODULE`/`PROCESS`/`INTEGRATION`/`AI_AGENT`/`RELEASE`
  entities — release knowledge is shared reference data, never one project's state. Required
  two small additive extensions: `Observation`/`submit_observations()` in `core/knowledge_
  graph/ingestion.py` gained a `governed_global: bool = False` field (default preserves every
  existing producer's behavior); `relations.py` gained one new relation, `RELATES_TO_PROCESS`
  (`CHANGE → PROCESS`), kept deliberately distinct from `AFFECTED_BY` because the edge is
  Tier-4 shared-terminology *inference*, not an Oracle-stated fact — see the producer's own
  docstring for the full mapping from the relationships file's 11 sub-keys onto this
  vocabulary. `feature_to_related_feature` (same-pillar cross-listing) is kept as a `CHANGE`
  prop, not an edge — it's a documentation artifact, not a business relationship.
- **`core/nav_resolver.py`** — a HIGH/MEDIUM-confidence resolution is now persisted into
  `oracle_navigation_paths` (`_persist_verified_path`, best-effort, never blocks resolution).
  Repeat queries for the same work_area/task/page accumulate `observation_count` instead of
  re-deriving from scratch every time.
- **`core/knowledge_service.py`** — `get_context()` gained two new `GroundedContext` fields,
  `release_features` and `durable_patterns`, queried concurrently alongside the existing
  ChromaDB/KG calls. Lookup order for `release_features` (`_query_release_features`) was
  tuned against a real benchmark (see below): **raw module name first** (what `change_
  register.json` actually stores, e.g. "Payables Agent"), **then** `entity_registry.json`'s
  resolved canonical name (e.g. "Accounts Payable" — a confirmed, real vocabulary mismatch
  between the two), **then** a keyword fallback. This single reordering moved the benchmark's
  structured-grounding rate from 58.9% to 96.4% on the same sample — see `scripts/run_
  release_knowledge_benchmark.py`.
- **`scripts/ingest_release_knowledge.py`** — idempotent loader for the external,
  already-QC'd `change_register.json`, `oracle_fusion_26d_relationships.json`, `permanent_
  oracle_fusion_knowledge.json`, and `work/image_evidence_26D.json` (paths are external —
  see the script's own `_EXTERNAL_*` constants; this is intentional, per the Knowledge
  Layer operating rules below, not an oversight). `--dry-run` reports counts without writing.
  **Not yet run against the real `data/portal.db`** — every verification in this session ran
  against an isolated temp DB (same pattern as `tests/test_regression_suite_lineage.py`'s
  `_isolated_env` fixture); running it for real is a separate, explicit decision.
- **`scripts/run_release_knowledge_benchmark.py`** — a narrow, real benchmark (NOT the full
  `analysis/portal_evaluation_framework.md` suite — no live LLM calls, so it cannot score
  generation quality) measuring whether `get_context()` surfaces the exact, correct Oracle
  feature for a stratified 56-feature sample. Result: 96.4% structured-grounding rate, 89.3%
  KG-traversal rate (see `evaluation/results/release_knowledge_grounding_benchmark.json`).
  This is evidence toward closing the knowledge-layer gap — **not** a claim about the
  separate ">80% Oracle Fusion benchmark" question, which needs a full generation-quality run.

**Resolved 2026-11-04:** `list_release_features_sync`'s exact-match path used to cap at 10 rows,
so a module with more than 10 real feature rows could miss a specific `change_id`. The lookup is now
ranked by the query (feature-name aware) before the cap, so the right row surfaces. (Not re-run
against the 56-feature benchmark in that pass — re-run `scripts/run_release_knowledge_benchmark.py`
before quoting the 96.4% / 100.0% figures again.)

### Follow-on correctness fix (2026-10-04, same day): `_query_knowledge_graph`'s module resolution

Running the ingestion above against the real `data/portal.db` (not just an isolated test DB)
surfaced a real production-scale bug the clean-DB verification couldn't: the live graph
already holds **254 real `MODULE` entities** from genuine project/test-case activity, and
`_query_knowledge_graph`'s old `name_contains` + `limit=1` lookup could silently return an
unrelated module sharing a substring (e.g. "Payables" matching "Touchless Payables" instead
of the feature's own "Payables Agent"). Live KG-traversal rate on the same 56-feature
benchmark: **39.3%**, versus 89.3% on the clean test DB.

Fixed with a new `_resolve_module_entity_ids()` helper — deterministic, four-step resolution
(exact canonical match → exact raw-module match → `data/oracle_module_registry.json`'s
`alias_index` → a bounded, ambiguity-guarded `name_contains` fallback that returns nothing
rather than guessing when multiple distinct names collide), reusing `identity.py`'s existing
`resolve_identity`/`normalize_name` rather than inventing new matching logic. Deliberately
**unions** every exact match rather than picking one — the graph can legitimately hold the
same real module under two spellings (a release producer's raw register name and a
pre-existing job's canonical name), and both sets of related entities are real. A second,
subtler issue found during live diagnosis: even with correct resolution, a busy real module
can have more entities than the pre-existing `[:15]` result cap (confirmed: "Applications
Security" had 18 incoming `BELONGS_TO` entities, with the one `CHANGE` entity landing at
position 17) — fixed by sorting `CHANGE` entities first before the (unchanged, still 15) cap
is applied, so the cap trims the least release-relevant tail instead of arbitrarily dropping
the entity this facade's release-knowledge callers actually need.

**Result, same live DB, same 56-feature benchmark: KG-traversal rate 39.3% → 100.0%,
structured `release_features` grounding unchanged at 96.4%.** 6 new regression tests in
`tests/test_release_knowledge.py` reproduce the exact collision/ambiguity/truncation
scenarios rather than depending on the live DB's real 254 rows. `core/nav_resolver.py`,
entity/relation types, project scoping, and `GOVERNED_GLOBAL` behavior are untouched.

### `data/release_features/{release}.json` now built from the structured register, not a web crawl (2026-10-05)

The What's New/Release Diff file catalog (`core/copilot/ingestion/release_ingester.py`) was
originally built by crawling 9 configured Oracle Cloud Readiness source URLs and running LLM
extraction per page. Two real problems, found live for 26D: (1) those 9 sources only ever
covered 2 of Oracle's 5 pillars (ERP + SCM) — HCM and Industries were never in scope for the
crawl at all, no matter how many times it ran; (2) once the LLM provider cascade
(Anthropic capped, then Groq/OpenRouter/Together/Cerebras as fallback) started rate-limiting
mid-crawl, `_extract_structured_features()` silently returned `[]` for a provider failure —
indistinguishable from a page genuinely having zero features (fixed separately, see
`_EXTRACTION_FAILED` sentinel + `retry_failed_extractions()`, still useful for any future
release without a structured register).

The real fix: the external `change_register.json` — already fully ingested into
`core/release_knowledge.py`'s `release_features` SQLite table via
`scripts/ingest_release_knowledge.py` — covers all 643 real 26D features across all 5
pillars, QC'd and complete, with zero further network or LLM calls needed.
`build_catalog_from_structured_register(release)` (same file) now builds the file catalog
directly from that table. Field mapping (every value traced to a real register column, never
invented): `feature_id` ← `change_id` (the same durable key already used by the KG producer's
`CHANGE` identity and the SQLite table — not re-derived via `FeatureTaxonomy`, which exists for
fuzzy-deduping chained web pages, not needed against an already-deduped register);
`change_type` ← `our_change_nature` mapped onto the catalog's existing `new`/`enhanced`/`removed`
vocabulary; `description` ← `summary`; `opt_in_required` ← `"Opt In" in
oracle_enablement_classification`; `is_ai_related` ← `ai_related`. `effort` /
`how_to_enable` / `how_to_use` / `benefits` stay `null` — the register has no field in that
vocabulary, and guessing one from `oracle_impact_classification` (which classifies *scale*,
not implementation effort) would be exactly the fabrication the extension policy forbids.
Grouping uses the register's own (finer-grained, 159-value) `module` field rather than the
crawl path's 5 coarse buckets — a disclosed, deliberate change.

**Result: 26D's file catalog went from 141 features (3 of 5 modules populated, 2 pillars'
worth of source URLs) to 643 features across 159 real modules and all 5 pillars — built from
data the portal already had locally, zero new web requests or LLM calls.** The structured
56-feature grounding benchmark (a different, SQLite-backed code path) was unaffected: 96.4%
structured grounding / 100.0% KG traversal, unchanged. 2 new regression tests in
`tests/test_release_ingester_structured_features.py`.

**Known gaps confirmed, not fixed in that pass, closed in the follow-up below**: ChromaDB's
`COLLECTION_ORACLE` had only 400 26D chunks (5 web-crawled modules); `data/discovered_agents_
26D.json` had only 122 entries from those same modules. Release Diff's `module_coverage` gap
(chapter-level `knowledge_base/oracle_docs/` entries) was investigated and found to need a
genuinely different source (see below) — still open, honestly reported by `compare_releases()`.

### Local-corpus RAG + agent-registry ingestion (2026-10-05, same day): closing the HCM/Industries gap

The already-downloaded `Oracle_26D_Release_Notes/` markdown corpus (811 real feature files,
audited in `work/26d_local_corpus_audit.md`: 93.1% directly referenced by the 643-row register,
the rest confirmed-by-reading navigation/TOC pages) is now ingested via **`ingest_local_corpus()`**
(same file as above) — reusing the existing `chunk_text()`/`embed_texts()`/`upsert_chunks()`
machinery (local sentence-transformers embeddings, zero network, zero LLM call) into the same
`COLLECTION_ORACLE` collection the web crawl already writes to (no second RAG corpus). Files are
filtered to register-referenced content only (41 "Feature Summary.md" TOC pages + 15 thin cover
pages excluded) and content-hash-deduplicated (41 cross-pillar-listed duplicate files → 25
skipped). Chunk ids are derived from content hash, so re-running is a true no-op (verified live:
second run → 0 new chunks, all recognized as already-upserted). The existing regex-based
`_extract_ai_agents()`/`_save_discovered_agents()` (unchanged, no LLM) also ran against this
corpus, adding 183 new `discovered_agents_26D.json` entries (tagged
`discovered_from: "release_ingester_local_corpus"` with per-entry `source_file` provenance) —
122 → 305 total, now covering HCM (140 new) and Industries (15 new), not just the 5 web-crawled
modules.

**Result: 400 → 2,166 ChromaDB chunks for 26D, all 5 pillars represented** (was 2 of 5).
Retrieval verified with representative queries across HCM/Industries/Finance/SCM/cross-pillar/
AI-agent/Redwood themes — every hit carried real, traceable provenance (`source_file`/`url`/
`feature_ids`), no hallucination observed. Structured register (643/159, untouched), the
56-feature benchmark (96.4%/100.0%, unchanged), and all 180 existing + new regression tests
remain green. Full before/after, retrieval evaluation, agent-registry breakdown, and an
extended image-coverage-gap re-analysis (still 0 new images inspected, per instruction) are in
`work/26d_complete_knowledge_coverage.md`.

**Confirmed still BLOCKED, not closeable from local data**: Release Diff's `module_coverage`
needs Oracle Help Center *product guide* chapters (`oracle_product_docs_ingester.py`'s source
type), not Oracle Cloud Readiness *release notes* (what this corpus and the web crawl both are)
— a structurally different source that would require either crawling Oracle Help Center or a
separate sourcing decision. Left open and honestly reported, not fabricated.

### Verified release vs. upcoming preview — projects never get analyzed against an unreleased quarter (2026-10-05)

Once `data/release_features/26D.json` existed (previous section), `core/release_calendar.py`'s
`active_release()` — which picks the *next* release whose standard production date is still
ahead of today, used as the default release for `core/release_cycle.py`'s project cycle — started
returning `26D` well before Oracle has actually shipped it. Combined with
`should_auto_analyze()`'s catalogue-file check (also previous section), this caused a real,
observed regression on demo1 (project 685): the Release Window card auto-triggered a genuine
Impact Analysis job against the full 643-feature/159-module 26D catalogue, which is **far larger**
than the 9-source-URL web crawl it replaced. Every pillar-group LLM call hit Groq's 8,000 TPM
limit (`413 Request too large`) and failed, producing a *real, completed* job with
**0 impacted modules / 0 findings of any severity** — and that job's id got written over the
presentation-config pointer (`project_presentation/{id}.json`'s `latest_release_assessment_job_id`)
that the Release Assurance dashboard reads, replacing demo1's real 26C findings (18 modules
impacted, 14 critical) with this blank 26D result. The data itself wasn't wrong or fabricated —
it was a real but premature live-fire against a release Oracle hasn't actually released,
surfaced as if it were the project's current verified state.

Fixed by separating two concepts that were previously conflated under `active_release()`:
- **`core/release_calendar.py::current_verified_release()`** (new) — the most recent release
  whose production date has already passed, i.e. the last one Oracle has actually shipped.
  `active_release()` is unchanged and still answers "what's the next release coming" (used for
  calendar/countdown purposes); `current_verified_release()` answers "what's safe to treat as
  this project's current, analyzed state" — a release's readiness content can be real and
  already ingested ahead of its own General Availability without that release having gone live.
- **`core/release_cycle.py::get_or_create_cycle()`** — now defaults to
  `current_verified_release()` (falling back to `active_release()` only in the bootstrap edge
  case where nothing has shipped yet), so a project's cycle, auto-analysis, Release Assurance
  card, and the full Release Cycle page all operate on the last *verified* release (26C today),
  never silently fast-forwarding to an upcoming one just because its catalogue file exists.
- **`core/release_cycle.py::get_upcoming_release_preview()`** (new) — read-only: window dates
  plus `get_release_catalog()`'s real counts/AI-summary for the next, not-yet-live release.
  Never touches `project_release_cycles`, never triggers a job. Backs the new
  `GET /api/copilot/projects/{id}/release-cycles/upcoming` route.
- **Frontend** (`static/pages/release-cycle.js`, `static/index.html`): the Command Center's
  compact Release Window card and the full Release Cycle page both now show the verified
  release's real status plus a distinctly-styled, separate "What's Upcoming — Oracle {release}"
  section (amber "Preview · not yet verified against your environment" label) with its feature/
  opt-in/module/AI counts and a button straight into the existing What's New modal
  (`whatsNewOpen()`, unchanged) for the full detailed breakdown — reusing, not duplicating, that
  already-built view.
- demo1's corrupted state was repaired, not just prevented going forward:
  `project_presentation/685.json`'s `latest_release_assessment_job_id` was restored to the real
  26C job; the stray auto-fired 26D `project_release_cycles` row (id 1, the broken 0-finding
  job) is left in place as inert history — nothing reads it by default any more, since
  `get_or_create_cycle()`'s default is now 26C.
- **Resolved 2026-11-04**: the payload-size problem (`analyze_release_impact`'s per-pillar-group
  prompt exceeding Groq's 8,000 TPM limit against the 643-feature catalogue) is fixed by
  `core/impact_chunking.py` — see "Multi-agent review pass" below. A failed analysis can no longer
  finish as a "completed" job with 0 findings.
- 3 new tests in `tests/test_release_calendar.py` for `current_verified_release()`; one stale
  test in `tests/test_release_cycle_setup.py` (which had used 26D as its "no catalogue" example)
  updated to use a placeholder release code instead, since 26D now legitimately has one; 2
  existing tests in `tests/test_release_cycle_status.py` updated for `get_or_create_cycle()`'s
  new no-arg default-release signature. 90/90 relevant tests passing; live-verified against the
  real running server as demo1 — Release Assurance now shows real 26C findings, the Release
  Cycle page shows the verified 26C cycle plus the separate 26D preview card, and both preview
  entry points open the existing What's New modal correctly.
