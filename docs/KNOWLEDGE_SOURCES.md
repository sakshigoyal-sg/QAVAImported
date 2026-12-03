# Knowledge Sources — Frozen List

This is the single source-of-truth list of where the platform is allowed to pull Oracle
knowledge from. No feature, agent, or ingestion job may add a new root source outside this
table without logging the decision in [`docs/DECISIONS.md`](DECISIONS.md) first.

See [`knowledge-layer-plan`](../.claude/plans/crystalline-drifting-sloth.md) for why this file
exists and how it's used by `core/knowledge_service.py`.

## Source tiers

| Tier | What | Rule |
|---|---|---|
| Tier 1 | Official Oracle documentation (`docs.oracle.com`) | Always preferred; authoritative |
| Tier 2 | Official Oracle GitHub (`github.com/oracle`, `github.com/oracle-samples`) | Only Oracle-owned repos, never forks or community repos. **Reopened 2026-07-08 (ADR-021, supersedes ADR-005)** — restricted to the 13 pre-vetted repos in `data/oracle_github_discovery.json` with `should_ingest: true`. Discovery used `github.com/topics/oraclefusionapps` once, offline, to build the original fixed list of 12; ingestion itself only ever re-fetches those named repos, never re-runs a live GitHub search. **2026-08-15 (ADR-037):** one additional named repo, `github.com/oracle/fusion-ai-studio` (Oracle's own Fusion AI Agent Studio + ATLAS testing framework), added the same way — a single verified, named addition, not a reopening of general search. |
| Tier 3 | Project data — `data/oracle_taxonomy.json`, `data/fdd_role_report_catalog.json`, `data/entity_registry.json` (future), real client uploads (FDDs, config workbooks, transcripts) | Validation + structural backbone. Never the origin of a new entity or catalog entry — see each file's own `_meta.extension_policy` |
| Tier 4 | MOS, Customer Connect, Oracle blogs, GitHub search (as a live/general discovery mechanism), community repos, forks | Excluded. Not approved for any feature today. Tier 2's fixed 12-repo list is not an exception to this — it was discovery-once, ingest-fixed, never a live search at ingestion time. |

**Oracle Help Center search is not a source** — it's navigation only. Nothing may scrape or
ingest search-result pages; only pages reached by following links that originate *from within*
an already-approved `docs.oracle.com` page.

## All active ingestion pipelines (corrected 2026-07-08 — this file previously only documented
## pipeline #1 below; 4 real, scheduled pipelines were undocumented until this pass)

There are **5 real ingestion pipelines**, all wired into `core/copilot/ingestion/scheduler.py`
(real APScheduler, running inside the FastAPI app lifespan — verified via `app.py`'s `lifespan()`
function, not a standalone script) on 5 cron jobs:

| # | Pipeline | Hits | Cron | What it's for |
|---|---|---|---|---|
| 1 | `release_ingester.py` | `docs.oracle.com/en/cloud/saas/readiness/<pillar>/<release>/<module-slug>/index.html` — narrow, curated list (~15 modules/release) | `CRON_RELEASE_CHECK` (weekly) | Per-release "What's New" for the current + prior release, auto-detects new Oracle releases |
| 2 | `oracle_readiness_ingester.py` | Same base pattern, broad crawl — 193 module/release combos already ingested (25C–26C) | `CRON_FULL` (weekly, via `run_full_ingestion`) | Comprehensive readiness coverage across pillars this session found and fixed the wiring for (ADR-017) |
| 3 | `oracle_product_docs_ingester.py` | `docs.oracle.com/en/cloud/saas/<product-family>/` — general (non-release-specific) product documentation, 1,241 KB entries | `CRON_PRODUCT_DOCS` (weekly) | Structural/setup documentation, not "what's new" |
| 4 | `oracle_doc_scraper.py` | `docs.oracle.com/en/cloud/saas/{financials,human-resources,procurement,supply-chain-management,project-management,sales,service,applications-common}/` — 8 approved-pillar doc roots (ADR-022, expanded from 4; sourced from `data/oracle_module_source_catalog.json` via `core/source_catalog.py`, not hardcoded) | `CRON_FULL` (weekly, via `run_full_ingestion`) | Broader doc-chapter scraping, feeds `knowledge_base/oracle_docs/`. Also fixed in ADR-022: a dead `normalize_text` import had been silently crashing every scheduled run before this change |
| 5 | `youtube_ingester.py` | `youtube.com` — searches for videos from priority channels (`oracle`, `oracle university`, `oracle cloud`, `oracle learning`, `oracle cxo`) | `CRON_FULL` (weekly) + `CRON_INCREMENTAL` (daily, 5 queries max) | Transcript-based knowledge from Oracle's own video content — the only non-`docs.oracle.com` source in active use |
| 6 | `github_ingester.py` | `github.com/oracle/*`, `github.com/oracle-samples/*` — fixed list of 13 repos in `data/oracle_github_discovery.json` (`should_ingest: true` only) | manual trigger today (not yet on a cron; add one only once Phase 2/3 test generation actually consumes this content) | README + top-level source files from Oracle A-Team sample repos (HCM/ERP data-loading, OIC integration error-handling, VBCS extensibility, ODA chatbot samples) plus `oracle/fusion-ai-studio` (Oracle's native Fusion AI Agent Studio + ATLAS testing framework, added 2026-08-15) — Tier 2, `authority_level: secondary`, never overrides Tier 1 `docs.oracle.com` content |

There is also a **7th, non-content job**: `run_source_verification_job()` (ADR-023) — a weekly
sweep (Monday 7am UTC) that re-checks every `approved`/`active` source in
`data/oracle_source_catalog.json` is still live, auto-demoting anything that starts 404ing to
`deprecated`. This governs the catalog itself, not a content pipeline — it doesn't ingest
anything, it just keeps the "verified live" claim in `_meta` honest over time.

**All 6 content pipelines respect the Tier boundaries above** — pipelines 1-5 target `docs.oracle.com` or Oracle's own
YouTube presence; pipeline 6 (new, ADR-021) targets only the 12 named, pre-vetted Oracle-owned
GitHub repos — nothing hits MOS, Customer Connect, blogs, community repos, or a live GitHub search
at ingestion time.

## Verified root sources — currently ingested

Source: `core/copilot/ingestion/release_ingester.py::_RELEASE_SOURCES`

### 26C / 26B — live, verified 2026-07-08

Pattern: `docs.oracle.com/en/cloud/saas/readiness/<pillar>/<release>/<module-slug>/index.html`
— the only URL pattern that still serves real per-release feature text (the older
`/release-guide/` pattern silently 302-redirects to release-less landing pages).

| Module | Pillar | 26C | 26B |
|---|---|---|---|
| Financials | erp | ✅ `fins26c` | ✅ `fins26b` |
| Self-Service Fin | erp | ✅ `ssfin26c` | — |
| Projects | erp | ✅ `ppm26c` | ✅ `ppm26b` |
| Risk Mgmt | erp | ✅ `risk26c` | — |
| Inventory | scm | ✅ `inv26c` | ✅ `inv26b` |
| Procurement | scm | ✅ `proc26c` | ✅ `proc26b` |
| Maintenance | scm | ✅ `maint26c` | ✅ `maint26b` |
| Demand Mgmt | scm | ✅ `demand26c` | — |
| Order Mgmt | scm | ✅ `om26c` | ✅ `om26b` |
| Manufacturing | scm | ✅ `mfg26c` | ✅ `mfg26b` |
| Payroll | hcm | ✅ `payr-26c` | ✅ `payr-26b` |
| Absence | hcm | ✅ `amg-26c` | ✅ `amg-26b` |
| Time & Labor | hcm | ✅ `tila-26c` | ✅ `tila-26b` |
| Recruiting | hcm | ✅ `recr-26c` | ✅ `recr-26b` |
| Global HR | hcm | ✅ `ghr-26c` | ✅ `ghr-26b` |

Some of the above (mainly SCM/HCM sibling slugs on 26B) are **unverified sibling-slug guesses**
— pattern-matched from confirmed siblings, not individually curl-checked. This is safe: the
ingester's release-mismatch guard skips (never ingests) anything whose final URL doesn't
contain the requested release slug, so a wrong guess just yields zero pages, not silently wrong
content.

### 26A / 25D / 25C — dead pattern, deprioritized

`_RELEASE_SOURCES["26A"|"25D"|"25C"]` still use the old `/<product>/<release>/release-guide/`
pattern, confirmed dead (redirects to release-less landing pages). **Do not treat these as
verified sources.** Fix only when a phase of the knowledge-layer plan actually needs an older
release — do not proactively fix as part of general cleanup, per the plan's "smallest pipeline
needed" rule.

## Sources needed by later phases (not yet added — verify before adding)

| Priority | Source | Needed by | Status |
|---|---|---|---|
| P0 | Oracle SaaS Setup & Maintenance / Applications Common docs — `docs.oracle.com/en/cloud/saas/applications-common/` | Phase 2 — Config Workbook Reviewer (field-requirement grounding) | **Done (ADR-022).** Now the `Platform` pillar's `doc_root` in `data/oracle_module_source_catalog.json`, actively crawled by `oracle_doc_scraper.py`. Live-verified 2026-07-08. |
| P1 | Oracle REST API docs, per module/release — e.g. `.../financials/25d/farfa/`, `.../supply-chain-and-manufacturing/26b/fasrp/` | Phase 3 — Test Case Generator (schema-level test detail) | Not added. No single stable root — needs a small resolver: given module + release, look up current path under `docs.oracle.com/en/cloud/saas/<module>/<release>/`. Do not build the resolver until Phase 3 actually needs it. |
| P2 | `github.com/oracle-samples/vbcs-samples` (Redwood UI patterns) | Phase 2/3 — UI-aware test generation | **Correction (ADR-021):** this exact repo name is dead (404) — no such repo exists. The real VBCS extensibility sample is `oracle-samples/cloud-asset-fusion-serverless-vbcs-sample`, now Tier 2-approved and in the 12-repo ingest list. |

**Not yet verified, lower priority — confirm exact URL only when a feature actually needs it:**
Oracle Architecture Center, Oracle Learn, Oracle University, Oracle LiveLabs.

## Authorised for evaluation and permitted acquisition (ADR-095, 2026-12-01) — none ingested yet

Authorised as Tier 1 (official Oracle documentation), **not yet verified or ingested**. Each row moves to the verified table above only after the URL, release, content availability and permitted use are confirmed. HTTP 403 pages stay "inaccessible, unverified"; access restrictions are never bypassed, and Oracle licence and redistribution terms still apply.

| Area | Starting point (to verify) | Status |
|---|---|---|
| EPM: FCCS, Planning, ARCS, EDM | `docs.oracle.com/en/cloud/saas/enterprise-performance-management-common/` (incl. `/ebest/index.html`) | Unverified |
| Oracle Integration Cloud | `docs.oracle.com/en/cloud/paas/application-integration/` | Unverified (HCM adapter URL from research, access 403) |
| Fusion Data Intelligence | `docs.oracle.com/en/cloud/saas/analytics/` | Unverified (access 403) |
| Oracle Fusion security | pillar security guides under `docs.oracle.com/en/cloud/saas/` | Unverified; no URL confirmed |
| Oracle Redwood | official Redwood design guidance | No official URL identified |
| Oracle Modern Best Practices | `oracle.com/applications/modern-best-practice/` | Unverified |
| AI Agent Studio, Fusion Agentic Applications | `docs.oracle.com/en/cloud/saas/fusion-ai/` | Unverified (26D guide URL from research, access 403) |
| Oracle-authored GitHub (Tier 2 additions) | `oracle-samples/fusion-ai-skills` (UPL-1.0), `oracle/fusion-ai-studio` branch `release-26D` (UPL-1.0), `oracle/Fusion-Setup-Configuration-Registry` | Inspected 2026-12-01, text read only; adoption recorded in the skill acquisition register |

## Licensing status of stored Oracle documentation (reviewed 2026-12-01) — UNRESOLVED

- Fact: the guides on `docs.oracle.com` carry "Copyright (c) 2011, 2026, Oracle and/or its affiliates" (read on the `faigh` index page) and link a "Terms of Use and Privacy" page. The Oracle legal pages (`oracle.com/legal/terms/`, `/copyright/`) returned **HTTP 403** to automated access and were **not read**; access was not bypassed. Whether storing or redistributing documentation excerpts is permitted is therefore **unverified**.
- What is stored: `knowledge_base/oracle_docs/` (about 6,100 tracked entries, a few KB each, excerpt-sized text with `chapter_url`/`guide_code` provenance, committed in `b332b082` and earlier) and chapter excerpts in `data/oracle_knowledge/*.json` (600 characters per chapter). It is in a private repository used internally; internal use is not the same as redistribution, and neither has been confirmed against Oracle's terms.
- Required before any push or external distribution: someone with authority reads the Oracle Terms of Use in a browser and records the conclusion here (owner or Legal; not decided by tooling).
- Compliant options if restrictions apply, none applied yet: (a) keep full text out of git and store only `chapter_url`, title, hash and our own derived summaries; (b) hold the corpus in approved private storage fetched by the ingestion pipeline on demand; (c) limit stored excerpts further and keep attribution; (d) obtain Oracle's written permission. Do not delete files or rewrite history on this basis alone.
- Oracle-authored GitHub repositories carry UPL-1.0 (verified from their LICENSE files): their licence is permissive, unlike the documentation portal.

## Source priority when two sources disagree

1. Oracle SaaS documentation (Tier 1)
2. Oracle REST API documentation, matching release (Tier 1, once added)
3. Oracle Readiness / What's New (Tier 1)
4. Official Oracle GitHub (Tier 2, once added)
5. Project data — `oracle_taxonomy.json`, verified catalogs, client uploads (Tier 3)

A GitHub sample or a client upload never overrides official Oracle documentation.

## Adding a new source

1. Confirm the exact live URL — do not add from memory or pattern-guessing beyond the
   sibling-slug tolerance already noted above (which is safe only because of the
   release-mismatch guard).
2. Log the addition in `docs/DECISIONS.md` before merging.
3. Add the row to this file in the same change.

### Update 2026-12-01 (ADR-096): restriction confirmed, expansion paused
Oracle's Legal Notices page (`https://docs.oracle.com/en/dcommon/html/cpyr.htm`) states that, except as expressly permitted by a licence agreement or allowed by law, documentation may not be copied, reproduced, distributed or published. Consequence: no new ingestion of docs.oracle.com text, no remote push or external distribution of `knowledge_base/oracle_docs/` or verbatim excerpts, until permission is confirmed. Existing content stays in place (no deletion, no history rewrite). Oracle GitHub assets under UPL-1.0 are a separate, permissive category (see the skill acquisition register).

### Duplicate analysis of `knowledge_base/oracle_docs/` (read-only, 2026-12-01)
`scripts/analyze_kb_duplicates.py` -> `data/oracle_knowledge/kb_duplicate_analysis.json` and a dry-run `kb_dedup_manifest.json` (nothing deleted or moved). Corrects the earlier "4,967 duplicates" (that counted 406 guide summaries).
- 6,118 entries = 5,712 chapter entries + 406 guide summaries; 1,151 unique chapter URLs; 81 guides; all release 26B.
- Chapter duplicates: **4,561** = 4,467 exact (identical apart from id and timestamps), 12 overlapping (Jaccard >= 0.8), 82 same URL with different content (review: possible drift; needs a diff). 0 identical-across-releases (only 26B exists), 0 module-specific variants found.
- Guide summaries: 80 guides have 5 identical copies, 1 has 6 (2 distinct contents).
- Cause (proven from git and created_at): `oracle_product_docs_ingester` is not idempotent; it regenerated the same ~1,217 entries with new ids on five runs (2026-06-30, 08-02, 10-11, 11-22, 11-29) and each was committed. Commit `b332b082` added the fifth copy. The earlier "no duplicates" statement was a within-batch check and was wrong for the corpus.
- Impact: 8.8 MB of 11.2 MB chapter characters (79%) are exact duplicates (storage and repo size). Retrieval: ChromaDB `global_oracle_knowledge` holds 7,212 embeddings, of which 1,859 come from these entries; 233 document texts occur more than once (488 extra embeddings), so the retrieval and prompt-token effect is bounded to those, not 4,561. A representative retrieval and accuracy comparison was not run (needs the embedding model and a benchmark); not measured.
- Proposed reversible approach (not executed): (1) make the ingester idempotent (key on chapter_url + content hash); (2) apply the manifest by moving the 4,467 exact duplicates to `knowledge_base/_quarantine/<date>/` (not deleting), keeping the earliest entry; (3) re-point or re-embed only the 488 duplicated embeddings; (4) compare top-5 retrieval for a fixed query set before/after; (5) restore by moving files back. The 94 non-exact rows stay for review. Requires owner approval; deduplication is moot for distribution while ADR-096 holds.


## Controlled local datasets (not published to git)

Derived datasets that quote docs.oracle.com text (ADR-096) or originate from the internal OMBP workbooks (ADR-100, reuse on hold) are
produced and used locally but are not in the shared repository. They are listed in `data/oracle_knowledge/controlled_datasets.json`
(module packs, process models, domain coverage, Core HR functional pack, OMBP intelligence, the Oracle benchmark pilot, the dedup
quarantine). Where one is absent the runtime returns its explicit unavailable/ungrounded result (no substitute is invented), tests that need
it skip with the reason stated (`tests/_controlled_data.py`), and `dev/check_skills.py` reports cited-but-absent controlled paths as a note.
A dataset leaves the list only through a recorded authorization decision (`source_authorization.json`) and an ADR note.

How the gate stays honest: a test may skip only for a path registered in `controlled_datasets.json`, only when the whole registered
dataset is absent, and never on a partial or damaged install (it then runs and fails); `tests/_controlled_data.py` enforces this and
`tests/test_controlled_data_gating.py` tests it. Assertions about shipped data (for example `upl_intelligence/module_setup_map.json`) are never
gated. The OMBP processing code (`scripts/build_ombp_intelligence.py`, `core/oracle_ombp.py`) is generic and tested on synthetic fixtures;
its workbook-derived tables live in the controlled local `ombp_intelligence/builder_config.json`, and the assertions about the actual
workbook content in the git-ignored `tests/controlled/test_ombp_workbook_facts.py`.

