# Oracle Delivery Intelligence Platform — Acceptance Checklist

**Purpose:** an external ("ChatGPT") vision document proposed a 15-section Definition of Done
for this platform. This document checks that vision against what's actually verified true in
this codebase — not what should be true, not what a prior session's commit message claimed, but
what was directly confirmed working this session via file reads and live test runs.

**How to use this document:** every ✅ and 🟡 below cites either a file path you can open, or a
command you can ask Claude to re-run live. If a claim here isn't backed by one of those two
things, treat it as unverified and ask for it to be checked. See the
[Demo Script](#demo-script) at the end for runnable end-to-end scenarios.

**Legend:** ✅ Built & verified · 🟡 Partial (real, but incomplete) · ❌ Not built (labeled as
*decided against* or *not attempted* — these are different)

---

## 1. Knowledge Acquisition Engine

| Capability | Status | Evidence |
|---|---|---|
| Crawl approved Oracle sources | ✅ | `core/copilot/ingestion/release_ingester.py`, `oracle_readiness_ingester.py`, `oracle_product_docs_ingester.py` |
| Crawl recursively within domains | ✅ | `release_ingester.py::_discover_content_links()` — bounded BFS, `_MAX_PAGES_PER_SOURCE=15` |
| Incremental updates | ✅ | `url_hashes` dedup in `data/release_ingestion_state.json`; scheduler's daily incremental job |
| Change detection | 🟡 | URL-hash based only (new/seen), not content-diff based — a page that changes content at the same URL won't be detected as changed |
| Version tracking | 🟡 | Release tagged per entry (`meta.oracle_release`); no historical diff across versions of the same page |
| Source metadata | ✅ | `module`, `release`, `url` on every chunk metadata dict |
| Source provenance | ✅ | `core/knowledge_service.py`'s `ProvenanceRecord` — this session's core deliverable |
| Scheduled refresh | ✅ | `core/copilot/ingestion/scheduler.py` — real APScheduler, 4 cron jobs (weekly full, daily incremental, weekly release-check, weekly product docs) |
| Manual refresh | ✅ | `ingest_release(force=True)` and equivalents, callable directly |
| Failed crawl recovery | 🟡 | `httpx` client retries; no persistent retry queue for pages that fail repeatedly |
| Duplicate detection | ✅ | `url_hashes` set per release in ingestion state |
| Content hashing | 🟡 | URL-based, not content-hash based |
| Content quality scoring | ❌ *not attempted* | `confidence` field exists on KB entries but is a static default (e.g. 0.85/0.95), not computed from content quality |

**Approved root sources:**

| Source | Status | Evidence |
|---|---|---|
| Oracle SaaS Documentation | ✅ | `oracle_product_docs_ingester.py`, 1,241 KB entries |
| Oracle Readiness | ✅ | `oracle_readiness_ingester.py`, 193 module/release entries (25C–26C), embedded into ChromaDB this session (ADR-017) |
| Oracle Applications Common | 🟡 | Not a dedicated named source; some "common" pillar entries exist in the readiness ingestion (e.g. `common/26c/common26c`) |
| Oracle REST APIs | ❌ *not attempted* | Documented as P1 in `docs/KNOWLEDGE_SOURCES.md`, needs a per-module/release resolver, not built |
| Oracle SOAP APIs | ❌ *not attempted* | No WSDL parsing exists anywhere (verified: zero matches for "wsdl" in the repo) |
| Oracle Fusion AI Documentation | 🟡 | Not separately verified as an ingested source this session |
| Architecture Center / Learn / University / LiveLabs | ❌ *not attempted* | Flagged in `docs/KNOWLEDGE_SOURCES.md` as "verify only when a feature needs it" |
| Oracle GitHub (oracle-samples etc.) | ❌ **decided against** | Investigated live this session — `oracle/skills`'s Fusion dir is an empty placeholder, `oracle/extend-scm-workflows-sample` is a 3-file sample, `api-evangelist/oracle` is wrong product line. See `docs/DECISIONS.md` ADR-005 |
| Project sources (taxonomy, verified catalogs, client uploads) | ✅ | `data/oracle_taxonomy.json` (14 pillars, 31 L1 processes), `data/fdd_role_report_catalog.json`, `data/config_field_catalog.json`, `data/entity_registry.json` |

---

## 2. Parsing Engine

| Format | Status | Evidence |
|---|---|---|
| HTML | ✅ | BeautifulSoup, ingestion pipelines |
| PDF | ✅ | `core/document_parser.py::_parse_pdf` via `pdfplumber` |
| DOCX/DOC | ✅ | `core/document_parser.py::_parse_docx` via `python-docx` |
| TXT/MD | ✅ | Read directly as plain text (`generators/fdd_generator.py`) |
| XLSX/XLS | ✅ | `core/document_parser.py::_parse_excel` via `openpyxl`; also `agent/config_workbook_reviewer.py::parse_workbook` |
| CSV | ❌ *not attempted* | No CSV parser in any entry point |
| JSON | 🟡 | Used for internal config/data files only, not as an uploadable "document" input |
| YAML | ❌ *not attempted* | No YAML parsing anywhere |
| OpenAPI / Swagger | ❌ *not attempted* | Zero matches for "swagger"/"openapi" in the entire repo |
| SOAP / WSDL | ❌ *not attempted* | Zero matches for "wsdl" |

---

## 3. Canonical Oracle Ontology

🟡 **Real, but far short of the proposed scope.** `core/knowledge_graph/entity_types.py` defines
exactly **10 entity types**: Module, Process, TestCase, Requirement, Release, Change, AIAgent,
Integration, KBEntry, E2EScenario. The proposed checklist wants ~24, including Business Objects,
FSM Tasks, Security/Duty Roles, Privileges, Redwood Pages, Legal Entities, Business Units,
Ledgers, Suppliers, Customers, Items, Employees, Assets — **none of these are graph entity
types**. Some exist as flat (non-graph) data instead: `data/entity_registry.json` has 51 modules
mapped to 8 pillars; `data/fdd_role_report_catalog.json` has roles/reports for exactly one
verified module (Inventory Management).

**Correction to this session's own earlier work:** `docs/DECISIONS.md` ADR-006 concluded "no
knowledge graph exists" and built `core/knowledge_service.py` as a from-scratch facade instead.
That premise was wrong — the graph already existed (commit `e3fc680`, predates this session).
**Fixed same day, ADR-019**: `knowledge_service.py::get_context()` now queries
`core/knowledge_graph/graph.py` via a new `_query_knowledge_graph()` function (finds the
module's KG node, traverses `BELONGS_TO`/`AFFECTED_BY` for related test cases/changes/processes),
surfaced as `GroundedContext.kg_related` with provenance. Also found and fixed live while
implementing: this worktree's DB was missing the `kg_entities`/`kg_edges` tables entirely
(`init_db()` had never run here) — the graph was real code but non-operational until that ran.
Verified end-to-end with a real seeded entity, then removed the test data immediately after.
The entity-type gap (10 KG types vs. ~24 proposed) is unchanged — connecting the systems doesn't
widen the ontology, it just means the two real systems now cooperate.

---

## 4–5. Relationship Engine / Knowledge Graph

🟡 **Real and wired, narrower than proposed.** `core/knowledge_graph/graph.py` (507 lines):
SQLite-backed `kg_entities`/`kg_edges` tables, `add_entity()`, `add_edge()`, BFS `traverse()`,
`impact_propagation()`, `get_module_coverage()`. Called from `core/knowledge_base.py` on every
KB save (best-effort — exceptions swallowed). Imported by `core/impact_analyzer.py`,
`core/regression_predictor.py`, `core/readiness_engine.py`, `core/scenario_builder.py`,
`agent/mesh/*`, and 8 routes in `app.py`. 11 relation types in `relations.py` (BELONGS_TO, TESTS,
AFFECTED_BY, REQUIRES, TRIGGERS, DEPRECATED_BY, REPLACED_BY, PART_OF, INTRODUCED_IN, USES,
TRAINED_FROM).

**A real duplication exists**: this session's `core/cross_feature_signals.py` (built for Phase
4b, "Config Reviewer sees Impact Analyzer's findings") reinvented a narrow slice of what
`AFFECTED_BY` + `traverse()` on the existing KG could already do — built without knowing the KG
existed. Not consolidated in this pass; flagged as a Phase 4a follow-up.

---

## 6. Vector Knowledge

✅ **Real and solid.** ChromaDB (`core/copilot/vector_store.py`), embeddings
(`core/copilot/embeddings.py`, local sentence-transformers by default), hybrid retrieval (BM25 +
vector, RRF fusion — `core/copilot/rag/hybrid_retriever.py`), metadata filtering
(module/release/content-type). **2,289 chunks** in `COLLECTION_ORACLE` as of this session (was
2,096 before the readiness-KB migration — ADR-017).

---

## 7. Prompt Intelligence

🟡 **Real backend, disconnected from actual usage.** `core/prompt_store/store.py` (266 lines):
DB-backed `prompt_versions` table, `create_version()`, `activate()`, `rollback()`. Used by
`core/scenario_builder.py`, `agent/mesh/base_agent.py`, 5 admin routes. **But** the four core
generators still use hardcoded module-level prompt strings — `generators/fdd_generator.py`'s
`_SYNTHESIS_SYSTEM`, `core/impact_analyzer.py`'s `IMPACT_SYSTEM_PROMPT`, `core/test_generator.py`'s
system prompt builder — none of them call `PromptStore.get_prompt()`. The store's own
`_FALLBACKS` dict duplicates similar prompts under different names rather than being the single
source of truth. No A/B testing exists — only version activate/rollback.

---

## 8. AI Reasoning Layer

🟡 Multi-pass reasoning exists: two-pass FDD synthesis (`generators/fdd_generator.py`,
`_SYNTHESIS_SCHEMA_PASS1`/`PASS2`), a debate engine for cross-provider critique
(`core/debate_engine.py`). **Graph reasoning now connected (ADR-019, same day fix)** —
`knowledge_service.get_context()` queries the knowledge graph as one more source alongside
ChromaDB + flat catalogs. Still 🟡, not ✅: it's single-hop (module → directly-linked entities),
not the multi-hop/`impact_propagation()`-style reasoning the KG module itself supports — that's
available but not yet called from this facade.

---

## 9. Feature Intelligence

Grounded in this session's live-tested work (`docs/DECISIONS.md` ADR-008 through ADR-016) rather
than re-described from scratch here.

**Release Impact Analyzer** — ✅ grounding wired and measured (0/24 → 20/26 real-URL citations
on one test batch, ADR-008); citations render in the UI (`static/portal.js` `citation()` helper,
8 call sites). 🟡 citation rate is variable, not guaranteed (re-tested at 1/8 on a later run —
grounding retrieval fires reliably, whether the LLM uses it in output is not enforced). ❌
`executive_summary`/`document_summary` schema key mismatch still open, causes a validator
failure on every run.

**Config Workbook Reviewer** — ✅ `field_check_coverage` honesty flag (verified/partial/unverified,
ADR-010), cross-feature signal to Impact Analyzer findings (ADR-013, live end-to-end verified).
🟡 zero LLM calls exist in this feature at all (corrected a wrong earlier assumption, ADR-009) —
it's a deterministic rules engine, and the `_MAP` config→process-area table has real, pre-existing
scope gaps (e.g. "approval" keyword not scoped to Inventory Management, found live this session).

**Test Case Generator** — ✅ grounding wired (`knowledge_service` call in `generate_test_cases()`).
🟡 a real crash was found and fixed live (`_parse_json_with_recovery` list-vs-dict, ADR-015) —
fixed at the root for all 4 features, but the underlying truncation-under-load issue that
triggers it is not fixed; one FR came back undercovered in the same test run.

**FDD Generator** — ✅ full pipeline tested live end-to-end on a real synthetic transcript: 6 FRs,
3 business processes, 2 integrations correctly extracted, 100% FR/BP coverage, Section 7/12
correctly populated from the verified catalog, Section 1.5 correctly separated stakeholders from
system roles. A real data-quality bug was found and flagged (not silently fixed) in the
"verified" catalog itself — ADR-016. Grounded citation notes in Section 12 do render in the final
DOCX/PDF output (`generators/fdd_docx_export.py:387`, `fdd_pdf_export.py:356`).

**Implementation Copilot** — 🟡 narrow, additive cross-feature-signal integration added (ADR-014),
verified live with a real chat call, no regression. The mature `core/copilot/rag/` pipeline
(hybrid retrieval, reranking, query rewriting, role prompts) was NOT rebuilt or rerouted through
`knowledge_service` — by design, to avoid destabilizing the most mature, production, user-facing
pipeline in the repo.

---

## 10. Learning Engine

🟡 Ingestion state tracking (✅) + scheduler (✅) exist. No embedding-refresh-on-content-change
pipeline (❌), no prompt refresh (blocked on §7's disconnection), no dataset refresh automation
beyond what the scheduler already re-runs.

---

## 11. Validation

🟡 **Real harness, not wired to any live pipeline.** `evaluation/runner.py` +
`evaluation/metrics/correctness.py` compute exactly 3 metrics: `bertscore()` (BERTScore F1, falls
back to token-F1), `hallucination_score()` (wraps `validation/hallucination_detector.py`),
`token_cost()` (static per-provider rate table, not real billing data). **12 fixture files**
exist in `evaluation/fixtures/` (up from 1 at session start). The **only** consumer of
`EvaluationRunner` in the entire repo is `scripts/run_benchmark.py`, a standalone CLI — no app
route, job pipeline, or feature module calls it. This session's before/after comparisons
(ADR-008, ADR-010, ADR-011) were all manual ad hoc scripts reading the fixture JSON directly, not
the harness's own runner class end-to-end.

---

## 12. Governance

✅ **Closed — updated 2026-07-08, ADR-020.** Was 🟡 (backend-complete, frontend-invisible for 2
of 4 features) when this document was first published; fixed the same day.

| Feature | Citation/confidence reaches the UI? |
|---|---|
| Release Impact Analyzer | ✅ — `citation()` helper renders `source_citation`, 8 places in `portal.js` |
| KB Review Queue (admin) | ✅ — numeric confidence bar, `portal.js` ~line 6784 |
| FDD Generator | 🟡 — grounded note text renders in the final document (DOCX/PDF), no dedicated UI widget in the web portal |
| Test Case Generator | ✅ — `tg-grounding-badge` (`static/index.html`/`portal.js`), renders `stats.knowledge_grounded`. **Fixed a real latent bug while wiring this**: `generate_test_cases()` computed grounding but never exposed it as a stat, and the `_grounded` variable had no pre-`try` init (would `NameError` on any failure path) — both fixed. Live-verified: real call returns `knowledge_grounded=True, chunks_used=5` |
| Config Workbook Reviewer | ✅ — `cr-coverage-badge` (verified/partial/unverified, three states) + cross-feature-signal banner, both wired to real `validate_completeness()`/`analyze_release_impact()` output. Live-verified: `field_check_coverage=partial` renders correctly for a mixed catalogued/uncatalogued workbook |

Not verified visually in a browser this pass — per this project's `feedback_server_stability`
guidance, no preview server was started; verification was via syntax checks (`node --check`) and
1:1 DOM-id cross-referencing between `index.html` and `portal.js`, consistent with how every
other claim in this document was checked. If you want visual confirmation, ask for it explicitly
before trusting the ✅ above at face value.

---

## 13. Explainability

❌ **Does not exist.** No endpoint, button, or function that takes a prior AI output and explains
what sources/reasoning produced it. Verified: no matches for "explain"/"why_" as functional
identifiers outside of LLM system-prompt instructions (which tell the model how to reason
internally, not expose that reasoning to a user) and Copilot's intent classifier (routes chat
questions containing "explain," doesn't explain prior outputs).

---

## 14. Architecture

Mixed. Named layers mostly exist in some form — acquisition (§1), parser (§2), graph (§4-5),
vector (§6), prompt (§7), feature engines (§9) — but not as a documented, unified architecture
diagram anywhere in the repo. This document is the closest thing to that unification that
currently exists.

---

## 15. Enterprise Features

| Capability | Status | Evidence |
|---|---|---|
| Role-based access | 🟡 | Real 5-role model (`core/rbac.py`: viewer→analyst→project_admin→org_admin→super_admin), genuinely enforced at 8 route guards via inline `has_permission(current_user, Permission.X)` checks (verified: `grep -c "has_permission("` = 8, all real if-guards, not dead imports). But `core/rbac.py`'s own docstring recommends `Depends(require_permission(...))` as a FastAPI dependency and that pattern is used **zero** times (`grep -c "require_permission("` = 0) — the recommended pattern isn't the one actually used. Separately, 4 older routes still use the pre-RBAC `if user_role not in ("admin", "super_admin")` check, unconverted |
| Versioning | 🟡 | Prompt store only (§7); no KB entry versioning, no config versioning |
| Logging | ✅ | Standard Python logging throughout |
| Audit trail | ✅ | `core/audit.py`, 19 event types, 20 real call sites (verified live via grep, excluding the function definition itself), real append-only `audit_log` table, queryable via a permission-gated route |
| Metrics/Monitoring | 🟡 | Cost tracking exists (`core/cost_tracker.py`); no latency/error-rate dashboard verified this session |
| API layer | ✅ | FastAPI routes throughout `app.py` |
| Plugin architecture | 🟡 | Real framework (`plugins/base.py`, `plugins/registry.py`, `Capability` enum) but only 2 thin implementations (Jira — wraps rather than replaces the older one-off exporter, both paths coexist; Slack). No Zephyr/ALM/Confluence |

---

## Demo Script

Concrete, runnable scenarios. Ask Claude to re-run any of these live at any time — they don't
depend on trusting this document.

1. **FDD generation end-to-end** — upload a discovery-conversation transcript for a module with
   a verified catalog entry (Inventory Management). Confirm: FRs/BPs/integrations extracted,
   Section 7 roles + Section 12 reports populated from the real catalog (not LLM-guessed),
   Section 1.5 separates stakeholders from system roles correctly. *(Run this session — 6 FRs,
   3 BPs, 2 integrations, 100% coverage, real catalog match.)*
2. **Release Impact Analysis grounding** — run impact analysis for a real module/release with no
   pasted release notes (worst case). Confirm `stats.knowledge_grounded=true` and check whether
   `source_citation` fields contain real `docs.oracle.com` URLs vs. "Inferred." *(Run this
   session — variable result, 20/26 in one batch, 1/8 in another; this variability is real,
   not a bug to paper over.)*
3. **Config Workbook completeness with an uncatalogued module** — submit a workbook mixing a
   catalogued module (e.g. Procurement) with an uncatalogued one (e.g. Cost Accounting). Confirm
   `field_check_coverage="partial"` and an explicit issue naming the uncatalogued module, not a
   silently-clean report. *(Run this session — confirmed correct.)*
4. **Cross-feature signal** — save a real high-severity Impact Analysis finding for a module,
   then run Config Workbook Reviewer's `analyze_release_impact()` for the same module. Confirm
   `cross_feature_banner` surfaces the finding. *(Run this session, then the test entry was
   deleted from the KB immediately after — re-run to re-verify if needed.)*
5. **Test Case Generator multi-FR batch** — generate test cases for 3+ FRs including one with an
   external integration. Confirm no crash (the `_parse_json_with_recovery` fix), and separately
   confirm whether every FR gets its expected test-case count (this is the one area with a known,
   still-open gap — expect it to sometimes fail).
6. **Citation UI gap, Test Case Generator / Config Reviewer** — generate a test case set or a
   config review, then open the portal UI. Confirm there is currently **no** citation/confidence
   badge shown, despite the backend producing `knowledge_grounded`/`field_check_coverage` data.
   This should show a gap, not a working feature — that's the correct, honest result.
7. **Knowledge graph vs. knowledge_service disconnect** — ask Claude to show that
   `core/knowledge_service.py` never imports from `core/knowledge_graph/`, confirming the two
   systems are real but unconnected (§3, §4-5, §8).
8. **Prompt store vs. hardcoded prompts** — ask Claude to grep `generators/fdd_generator.py` for
   any call to `PromptStore` (there won't be one) alongside the hardcoded `_SYNTHESIS_SYSTEM`
   string, confirming §7's disconnection.
9. **Scheduled ingestion is real** — ask Claude to show `core/copilot/ingestion/scheduler.py`'s
   cron trigger definitions and confirm it's wired into the FastAPI app lifespan, not just a
   standalone script.
10. **RBAC adoption gap** — ask Claude to grep `app.py` for `has_permission(` (8, real, enforced),
    `require_permission(` (0 — the pattern `core/rbac.py`'s own docstring recommends is unused),
    and the pre-RBAC `if user_role not in ("admin", "super_admin")` pattern (4, unconverted).
    *(Run this session — exact counts confirmed live.)*
