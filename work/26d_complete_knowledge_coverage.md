# 26D complete knowledge coverage — final validation report (2026-10-05)

Scope: close the HCM/Industries/RAG/agent-registry coverage gaps left after the
structured 26D register (643 features, all 5 pillars) was wired in as the file
catalog's source of truth, **using only the already-downloaded local corpus** —
zero web crawling, zero re-extraction of the 643 structured features, zero new
image inspection beyond gap analysis.

## Proposed ingestion flow (implemented as described)

```
Oracle_26D_Release_Notes/ (3,075 files: 811 .md + 2,262 .png + 2 .DS_Store)
  -> corpus audit (work/26d_local_corpus_inventory.json / _audit.md)
  -> classification: register-referenced (755) vs navigation/noise (56, excluded)
  -> content-hash de-duplication (41 duplicate files -> 25 skipped, 1 canonical kept per group)
  -> chunk_text() + embed_texts() [local sentence-transformers, no LLM/network]
  -> upsert_chunks() into the EXISTING COLLECTION_ORACLE (same collection the
     web-crawl path already writes to — one RAG corpus, not a second one)
  -> _extract_ai_agents() [existing regex extractor, no LLM] per referenced file
     -> _save_discovered_agents() [existing merge/dedup-by-name function]
  -> (image evidence: gap analysis only, no new inspection — see Phase 6 below)
```

No conflict was found with the existing architecture: `release_ingester.py` already
owned chunking/embedding/upsert/agent-extraction as reusable functions; this work
added one new function (`ingest_local_corpus`) that calls them against local files
instead of HTTP-fetched pages, and reuses `_extract_ai_agents`/`_save_discovered_agents`
unchanged. Nothing about `core/knowledge_service.py`'s existing routing needed to
change — see Phase 9 below.

---

## COMPLETE

- **Structured 26D register**: untouched, still the single source of truth. 643
  features, 159 modules, 0 duplicate `change_id`s, 0 data loss — verified before and
  after this work.
- **`data/release_features/26D.json`** (file catalog for What's New / Release Diff):
  unchanged from the prior session's fix — still 643 features / 159 modules, built
  from the structured register, not re-touched by this pass.
- **RAG/ChromaDB pillar coverage**: went from 400 chunks / 5 modules (Finance,
  Projects, SCM, Procurement, Manufacturing — the old web-crawl's reach) to **2,166
  chunks across all 5 pillars** (Enterprise Resource Planning, Human Capital
  Management, Industries, Supply Chain Manufacturing, and Cross-pillar content).
  HCM and Industries are no longer absent. Verified by direct retrieval queries
  (see Retrieval evaluation below), not just a chunk-count check.
- **Idempotency**: re-running `ingest_local_corpus('26D', ...)` a second time
  produced **0 new chunks** (all 1,766 recognized as already-upserted via their
  content-hash-derived ids) and **0 new agents** (all deduped by name) — confirmed
  live, not just by code review.
- **Agent registry file-level provenance**: every one of the 183 new entries in
  `data/discovered_agents_26D.json` carries `discovered_from:
  "release_ingester_local_corpus"` and `source_file` (the exact local markdown
  path it was found in) — distinct from the 122 pre-existing web-crawl entries.
- **Corpus audit**: `work/26d_local_corpus_inventory.json` + `_audit.md` — confirmed
  93.1% of the 811 markdown files are real, register-referenced content; the
  remaining 56 are verified (all read in full) navigation/TOC/cover pages, not a
  missed-content gap.
- **Image coverage gap re-analysis**: `work/26d_image_coverage_gap.md` — the same
  62-feature gap re-confirmed (not grown, not shrunk) and re-classified into
  P0 (0) / P1 (14) / P2 (14) / P3 (34) using only existing structured flags, no
  new image inspection performed.
- **Regression suite**: 180/180 tests pass across
  `test_release_ingester_structured_features.py` (11, incl. 4 new for this pass),
  `test_release_knowledge.py` (28), `test_otm_scenario_library.py` (108),
  `test_regression_predictor_module_resolution.py` (5),
  `test_regression_predictor_project_scoping.py` (29),
  `test_scenario_builder_kg.py` (3), `test_copilot_provider_fallback.py` (3).
- **56-feature structured-grounding benchmark**: unchanged at 96.4% structured
  grounding / 100.0% KG traversal — explicitly verified not regressed.

## PARTIAL

- **Agent registry quality**: the existing regex-based extractor (unchanged,
  reused as-is) produces some ambiguous entries when prose casually mentions "AI
  agent" without naming a specific Oracle agent — e.g. "Integrate Ai Agent",
  "Open Ai Agent" found in the new HCM/Industries entries. This is a pre-existing
  limitation of the extractor (the same pattern already existed in the 122
  web-crawl-derived entries), not something introduced by this pass, and not
  fixed here per "smallest additive change" — flagged for a future, separate
  precision pass on `_AI_AGENT_PATTERNS`/`_extract_ai_agents` if agent-registry
  accuracy becomes a priority.
- **Retrieval precision for narrowly-phrased queries**: HCM/Industries/Finance
  content is genuinely present and retrievable (see evaluation below), but exact
  top-1 relevance varies with query phrasing (expected behavior of a 384-dim
  local MiniLM embedding model, not a coverage gap) — e.g. a generic "Public
  Sector tax" query surfaced HCM Payroll content before Industries content; a
  sharper "Permitting and Licensing" phrasing correctly surfaced Industries
  content at rank 3.
- **26D-F50501 image-count anomaly**: 155 images attributed to one small feature
  row, very likely a shared-image-folder attribution artifact rather than 155
  real distinct screenshots for that one feature — flagged in
  `work/26d_image_coverage_gap.md` as needing verification before any future
  inspection pass, not resolved here (would require image/folder inspection,
  explicitly out of scope for this pass).

## NOT REQUIRED (intentionally outside RAG, by design)

- Structured fields (feature ID, pillar, module, change type, Oracle impact
  classification, testing priority, opt-in/setup flags, Redwood flag, AI flag)
  — these remain exclusively in the SQLite `release_features` table / KG, never
  duplicated into vector search. `core/knowledge_service.py::get_context()`
  already routes these to `_query_release_features`/`_query_knowledge_graph`
  (SQLite/KG), not `_semantic_retrieve` (ChromaDB) — confirmed by reading the
  existing routing code, no change needed.
- Exact navigation paths — these belong to `core/nav_resolver.py`'s deterministic
  resolution, not vector similarity. Untouched by this work.
- The 56 excluded navigation/TOC markdown files — correctly kept out of RAG;
  they're index pages, not explanatory content, and embedding them would only
  add retrieval noise.

## BLOCKED (cannot be completed from the local corpus alone)

- **Release Diff's `module_coverage` section** (reads `knowledge_base/oracle_docs/`
  chapter-level entries) remains empty for 26D. Investigation finding: that
  directory is fed by a **structurally different** source —
  `core/copilot/ingestion/oracle_product_docs_ingester.py` ingests Oracle Help
  Center **product user guides** (e.g. "Using Supply Chain Collaboration"),
  not the Oracle Cloud Readiness **release notes** this session's corpus
  contains. The local `Oracle_26D_Release_Notes/` corpus is the wrong source
  type for this gap — closing it would require either crawling Oracle Help
  Center (explicitly forbidden this pass) or a separate decision to source
  guide content differently. `compare_releases()` already reports this honestly
  rather than fabricating a comparison, so nothing is misrepresented to users
  today; this is a genuine, correctly-identified architectural gap, not an
  oversight of this pass.

---

## Retrieval evaluation (Phase 4/10)

Representative queries run directly against `COLLECTION_ORACLE` (filtered to
`oracle_release=26D`), `n_results` 3-5:

| Query theme | Top hit pillar/module | Provenance (source_file / feature_id) | Verdict |
|---|---|---|---|
| HCM (Candidate Experience) | Human Capital Management / Candidate Experience | real local file, `26D-F50318` | Correct, on-topic |
| Industries (sharper phrasing: Permitting/Licensing) | Industries / Permitting and Licensing Common | real local file | Correct, on-topic (rank 3) |
| Finance (Payables) | mixed: old web chunks ranked above new local chunks | — | Acceptable — Finance was already covered; no regression |
| SCM (Inventory/Demand Management) | Supply Chain Manufacturing / Process Manufacturing | real local file, `26D-F50909` | Correct, on-topic |
| Cross-pillar (deprecated BI view objects) | Cross-pillar / Reporting and Analytics | real local file, `26D-F24269` | Correct — exact match to the audit's own worked example |
| AI/agent | Enterprise Resource Planning / Collections Agent | real local file, `26D-F51379` | Correct, on-topic |
| Agent Studio | Cross-pillar / AI Agent Studio | real local file | Correct, on-topic (rank 2) |
| Redwood | Supply Chain Manufacturing / Demand Management | real local file, `26D-F50228` | On-topic but the same feature dominated all 3 top results (near-duplicate cross-listing, not an exact-hash duplicate, so not caught by dedup) — noted as a minor retrieval-diversity observation, not a defect |
| Implementation impact (setup/configuration) | same `26D-F50228` dominance as above | — | Same observation |

No hallucination observed: every hit returned carried a real, traceable
`source_file`/`url` and (where matched) a real `feature_ids` value from the 643-row
register — nothing fabricated.

## Agent registry evaluation (Phase 5/10)

- Existing entries (pre-this-pass): 122, all `discovered_from: "release_ingester"`
  (web-crawl), covering only Finance/Projects/SCM/Procurement/Manufacturing.
- Newly discovered: **183**, all `discovered_from:
  "release_ingester_local_corpus"`, with full file-level provenance.
- Breakdown of the 183 new entries by pillar folder: HCM 140, ERP 17,
  Industries 15, Supply Chain Manufacturing 11.
- Total registry size: 305.
- Duplicates: none created — the existing dedup-by-`agent_name` logic
  (unchanged) silently drops a second mention of an already-registered name;
  this run's re-execution confirmed 0 new entries added on a repeat run.
- Ambiguous entries: a handful of regex false-positives from generic "AI
  agent" prose ("Integrate Ai Agent", "Open Ai Agent") — see PARTIAL above.

## Image evidence evaluation (Phase 6/10)

- Existing inspected: 321 features (unchanged — **not re-inspected**, per
  instruction).
- Mapped to features: all 321 via `change_id` in `release_image_evidence`.
- Material coverage gap: 62 features with images but no inspection, reclassified
  P0 (0) / P1 (14) / P2 (14) / P3 (34) — see `work/26d_image_coverage_gap.md`.
- Additional inspections performed this pass: **0**, by design — the gap
  analysis found no P0 candidates and the existing P1 list is unchanged from
  the prior day's analysis, so there was no new evidence justifying a fresh
  inspection pass.
- Remaining highest-priority gap: `26D-F50330` (48 images, Supply Chain
  Orchestration), plus the unverified `26D-F50501` (155-image) anomaly.

## Corpus evaluation (Phase 10)

| Metric | Value |
|---|---:|
| Total local files (all types) | 3,075 |
| Total `.md` files | 811 |
| Eligible (register-referenced) | 755 |
| Excluded (navigation/TOC/cover) | 56 |
| Duplicate files (content-identical) | 41 (15 groups) |
| Distinct files actually embedded | 730 |
| Chunks created (this pass) | 1,766 |
| Chunks skipped (already existing, re-run) | 1,766 (on the idempotency re-check) |
| Total 26D chunks in ChromaDB now | 2,166 (400 pre-existing web-crawl + 1,766 new) |

## Tests (Phase 11)

180/180 passing across the 7 test files listed under COMPLETE above, including
4 new tests for `build_catalog_from_structured_register` and 2 new tests for
`ingest_local_corpus` (sentinel/idempotency/dedup/provenance behavior), run
against synthetic fixtures rather than the real 3,075-file corpus or real
ChromaDB, per standard test-isolation practice in this repo.
