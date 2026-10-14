# Portal Oracle Fusion knowledge architecture — assessment

This is a recommendation document, not an implementation sprint. It builds on `portal_knowledge_architecture_inventory.md` (what's real in the codebase today) and `portal_knowledge_asset_matrix.md` (what each knowledge asset is actually good for). Nothing here modifies production code, reclassifies the 643/472 feature registers, repeats the 707 image inspections, or invents a relationship not already derivable from existing data.

## 1. Do not assume everything goes into RAG

The asset matrix already shows most release-specific knowledge is exact, enumerable, and structured (92-field register, 11-key relationship records). Pushing that through embeddings would discard precision the data already has and replace deterministic filtering with probabilistic retrieval for facts that don't need it. The recommended split:

- **Structured database** — feature identifiers, module/pillar, classifications (Oracle's and InfoBeans'), impact/testing priority, setup/enablement, security/integration/redwood flags, source references, confidence, dates. This is what `change_register.json` already is; the gap is that the portal has no table shaped to receive it.
- **Knowledge graph** — every one of the 11 relationship edges already present in `oracle_fusion_26d_relationships.json` (feature → module, → business process, → configuration, → security, → integration, → workflow, → reporting, → testing, → redwood, → AI/agent, → related feature) maps directly onto `core/knowledge_graph/`'s existing `entity_types.py`/`relations.py` vocabulary (see §6 for the exact mapping). This is a producer-writing exercise, not new infrastructure.
- **Vector/RAG** — Oracle's own release-note prose, implementation guidance, test-objective narrative, the `analyst_notes`/`what_changed` free-text fields, and anything genuinely explanatory rather than enumerable. This is the one place the existing RAG pipeline (`core/copilot/`) is the right tool, once it actually ingests this content (it doesn't yet).
- **Keyword/exact retrieval** — feature ids, Oracle navigation labels (once they exist, see §10), role/API/business-process names. ChromaDB cosine similarity is the wrong tool for "does feature 26D-F51289 exist" or "what is this role called" — those need an exact index, not nearest-neighbor.
- **Rules/deterministic logic** — navigation validation, confidence thresholds, evidence-requirement gates, source-authority precedence. The Navigation Resolver's own no-evidence rule (`nav_resolver.py:36-55`) is the right pattern; it should be the template, not the exception.
- **LLM reasoning** — impact synthesis, test-case drafting, cross-source summarization, implementation recommendations — everywhere the task is genuinely interpretive, after the above layers have supplied exact grounding.

## 2. Target architecture

```
Oracle Sources (readiness docs, release-note pages, screenshots)
     ↓
Source / Document Layer (release_ingester.py — already exists, extend to register-shaped content)
     ↓
Canonical Oracle Knowledge
  ┌─────────────────────────┬───────────────────────────┐
  │ change_register.json    │ permanent_oracle_fusion_   │
  │ (release-specific,      │ knowledge.* (durable,      │
  │ re-derived each release)│ cross-release)             │
  └─────────────────────────┴───────────────────────────┘
          ↓ ingested via a thin adapter (field mapping + schema validation,
            not a reclassification pass) into:
 ┌───────────────────┬─────────────────────┬──────────────────────┐
 │ Structured DB      │ Knowledge Graph      │ Vector/RAG           │
 │ (new: release       │ (existing:           │ (existing: ChromaDB  │
 │ feature table,      │ core/knowledge_graph,│ global_oracle_*      │
 │ keyed by feature_id,│ new entity types +   │ collections, extend  │
 │ queryable/filterable)│ producer for the     │ with release-note    │
 │                     │ relationship file)   │ prose + evidence     │
 │                     │                      │ quotes)              │
 └───────────────────┴─────────────────────┴──────────────────────┘
          ↓
     Retrieval / Fusion Layer (knowledge_service.py — already the
     single facade; extend its priority order, don't replace it)
          ↓
    Oracle Reasoning Layer (existing LLM calls in test_generator.py,
    impact_analyzer.py, nav_resolver.py — unchanged shape, richer inputs)
          ↓
 ┌──────────────┬───────────────┬───────────────┐
 │ Test Gen     │ Implementation │ Release       │
 │              │ Copilot        │ Assurance     │
 │              │ (FDD/config/   │ (release_cycle│
 │              │ impact)        │ .py, existing)│
 └──────────────┴───────────────┴───────────────┘
```

Deviation from the generic example given in the task's own template: the portal already has exactly one retrieval/fusion facade (`knowledge_service.py`) — this architecture **reuses it** rather than introducing a second fusion layer, and the new structured-DB/graph/vector stores are additional inputs into that one facade, not parallel new facades.

## 3. Knowledge domains

The evidence (register schema, KG entity types, taxonomy file) already implies these as the natural separations — not invented for this document:

- **Oracle Fusion Functional Knowledge** — modules, features, business processes, navigation, configuration, roles/security. Durable shape (§4), release-specific instances.
- **Oracle Fusion Technical Knowledge** — APIs, integrations, reports/analytics, data structures. Already present as register fields (`integration_touches`, `reporting_kind`); no portal home yet.
- **Oracle Fusion Testing Knowledge** — test types, regression/new-coverage split, Redwood automation risk, AI-agent validation as its own type (`permanent_oracle_fusion_knowledge.md` §3 already names these as durable patterns).
- **Oracle Fusion Release Knowledge** — 26C (thin, live), 26D (rich, external, not ingested), future releases. This is the one domain the portal structurally supports (`release_features/`, `release_calendar.py`, `release_cycle.py`) but has not yet received real content for the current release.
- **Oracle Implementation Knowledge** — setup-path taxonomy, configuration-dependency-is-the-majority-case, role/privilege clustering — already written up in `permanent_oracle_fusion_knowledge.md` §2 as durable patterns; these belong in the same durable-knowledge store as functional concepts, not mixed into release data.
- **Customer Knowledge** — a project's actual configuration, enabled features, test assets. Already structurally isolated by the KG's `PROJECT` scope and `client_{id}` ChromaDB collections — this isolation already exists and must be preserved, not rebuilt, when the new release-knowledge path is added.

These should be **separate but connected entities**, exactly as the matrix shows: functional/technical/testing/release/implementation knowledge connects to customer knowledge only through relationship edges (e.g. a customer's `TEST_CASE` entity `TESTS` a `PROCESS` entity that is itself `AFFECTED_BY` a `CHANGE` entity) — never by copying release content into a customer's own record.

## 4. Release vs. permanent vs. customer knowledge

The prior audit phase already built exactly this separation for 26D (`permanent_oracle_fusion_knowledge.md` explicitly states "26D-specific facts stay in the release artifacts... not promoted here"). The target architecture generalizes it as a standing rule, not a one-time document split:

```
Permanent:   Payables supports invoice-processing agents.      (durable pattern table)
Release:     26D introduced a Payables Agent for compliance.   (change_register-shaped table, keyed by release)
Customer:    Customer ABC has the Payables Agent opted in,     (KG PROJECT-scoped entity,
             configured with role X.                            linked to the release CHANGE entity)
```

**Enforcement mechanism, not just a convention:** the KG's existing scope model already distinguishes `GOVERNED_GLOBAL` (durable/reference), release data (would be `GOVERNED_GLOBAL`, scoped by a `RELEASE` entity rather than a project), and `PROJECT` (customer). A write path that tried to promote release-specific content into a `GOVERNED_GLOBAL` durable-knowledge entity without going through the same re-verification discipline the prior audit used (independent recomputation, not self-reported counts) would be a structural violation worth a lint-style check, not just a style guideline.

## 5. Source authority model

Reusing the five-tier model already implicit in the prior audit's own sourcing discipline (every `permanent_oracle_fusion_knowledge.md` claim traces to Tier 1/2 sources, never backfilled from training knowledge):

- **Tier 1** — Oracle's own readiness docs/release-note pages (the raw corpus).
- **Tier 2** — InfoBeans classification derived from Tier 1 with evidence quotes (`change_register.json`, `permanent_oracle_fusion_knowledge.*`, `oracle_fusion_26d_relationships.json`).
- **Tier 3** — customer implementation artifacts (FDDs, config workbooks, KG `PROJECT`-scoped entities).
- **Tier 4** — analytical inference (e.g. the cross-pillar business-process clustering method, explicitly disclosed as inference in `cross_pillar_themes.md`).
- **Tier 5** — general LLM knowledge — never authoritative for navigation, feature availability, configuration, roles, or APIs.

**How the portal should prevent lower tiers overriding higher ones, concretely:** this is already the Navigation Resolver's own pattern and should be the template for every Oracle-fact-bearing feature — zero qualifying Tier-1/2 evidence chunks retrieved → return an explicit unverified/low-confidence result **without calling an LLM**, never let the LLM fill the gap from Tier 5 knowledge. `knowledge_service.get_context`'s priority order (taxonomy/entity_registry → ChromaDB → static catalogs → KB few-shot) should be extended, not replaced, to put the new structured release-feature table and KG relationship edges ahead of free-text retrieval for any query that's actually asking about a specific feature id, module, or classification — those are Tier 2 structured facts and a keyword/structured lookup will always beat RAG's precision for them.

## 6. Navigation knowledge

**Confirmed absence (inventory §3, schema inspection §change_register.json):** no work-area → task → page → action data exists anywhere in the current corpus or the portal. `module`/`submodule`/`section` encode Oracle's *documentation* taxonomy, not the Fusion Redwood navigator path. `redwood_navigation_changed` is a bare yes/no/unclear flag.

**Recommended design:** a new structured table, `NavigationPath` (work_area, task, page, action, redwood_equivalent, source_url, confidence, release_introduced), populated only from genuine Oracle navigation-labeled evidence (Redwood JSON chunks with a `navigation_path` field, or explicit text), never inferred. This is exactly what the Navigation Resolver's `_extract_candidates` function is already halfway doing at query time — the recommendation is to **persist** what it finds as structured facts instead of re-deriving them from scratch on every call, so repeated queries about the same page get an exact-match hit instead of a fresh retrieval-plus-LLM-synthesis round trip. Validation should stay what it already correctly is: deterministic bucketing on retrieval signal (`_bucket_confidence`), never semantic similarity alone, with the no-evidence-means-no-LLM-call rule preserved exactly as implemented today.

## 7. Test-case generation

Today: KB few-shot matching (keyword/structural) + one `knowledge_service.get_context` RAG call + optional nav-resolver RAG call (inventory §4). The KG and taxonomy are reached only transitively.

Recommended split, consistent with §1:
- **Structured** (new release-feature table): prerequisite classification (setup/enablement), testing priority/coverage, security kind, integration touches — feed these as structured fields into the prompt, not retrieved prose.
- **Graph relationships**: feature → business process → workflow chain, once the relationships producer (§below) exists — lets test-gen ask "what else is affected" deterministically instead of relying on the LLM to infer it from retrieved text.
- **RAG**: realistic data, explanatory implementation guidance, example scenarios — unchanged.
- **Deterministic rules**: navigation validation (§6), Redwood-automation-risk-tier-driven test-type selection (the `redwood_ui_change_kind` → automation-risk mapping is already a stable enum, not something an LLM should re-derive per call).
- **LLM reasoning**: drafting the actual test steps, negative/boundary scenario invention, AI-agent-behavior validation scenarios (per `permanent_oracle_fusion_knowledge.md` §3, this is its own durable test-type category and deserves its own prompt treatment, not folding into generic functional tests).

## 8. Implementation copilot

FDD analysis, config guidance, and impact analysis should draw on the same structured-DB + graph + RAG split: setup-path/configuration-dependency facts (structured, from the register), security/role implications (graph edge: feature → security), integration implications (graph edge: feature → integration), and only the prose synthesis (requirement → Oracle capability mapping narrative) through LLM reasoning grounded in the above. `core/configuration_review.py` and `core/feature_adoption.py` already do a deterministic BU-vs-reference comparison for configuration — the same deterministic-first pattern should extend to whichever release-feature data eventually gets ingested.

## 9. Quarterly release assurance

This is the architecture's highest-value consumer. The relationship chain needed (`Feature → Module → Business Process → Configuration → Integration → Security → Existing Customer Tests → Regression Recommendation`) is **already the exact shape of `oracle_fusion_26d_relationships.json`**, and the portal's `core/release_cycle.py`/`regression_suite_lineage.py` already implement the human-approved-suite half of this chain for whatever impact-job output they're given. The missing link is structural, not conceptual: there is no producer that takes a `change_register.json`-shaped release and (a) writes it into a structured release-feature table the way `get_release_catalog()` expects, and (b) writes its relationship edges into the KG as `CHANGE`/`INTEGRATION`/`AI_AGENT` entities linked to a project's existing `MODULE`/`PROCESS`/`TEST_CASE` entities. Building that producer is the single highest-leverage piece of net-new work this assessment identifies (see priority list, §16/§23).

## 10. Image knowledge

Per the asset matrix: do **not** vectorize screenshots wholesale. The existing 707-image inspection layer is already structured (per-image finding keyed to a feature id, legibility, detail-added, contradiction flag) — that structure should be preserved as a linked table (`ImageEvidence`: feature_id, image_path, inspected bool, finding text, contradiction bool, source), not flattened into prose chunks for embedding. Images should be:
- stored separately from the register (as today, as files)
- linked to feature ids via a structured foreign key (as `image_evidence` already is in `change_register.json`)
- retrieved only when visual evidence is specifically needed (e.g. a Redwood UI-automation-risk review), not as a blanket retrieval step
- indexed for multimodal retrieval only if a concrete future feature needs "find me a screenshot of X" search — nothing in the current four portal features needs that, so it is explicitly **not** recommended now (§Must have now / §Future split, §16).

## 11. AI / agentic knowledge

Recommend structural representation, not prose chunks, following the chain the task template proposes, adjusted to what the register actually supports: `AI Capability → Oracle Module → Business Process → Agent/Assistant → Trigger(unclear in corpus today) → Inputs/Context → Actions → Permissions(security_kind) → Integration → Expected Outcome → Test Strategy`. The register already carries `ai_oracle_provided`, `ai_customer_setup_required`, `ai_changes_existing_workflow`, `agentic_ai`/`generative_ai` as independent booleans (confirmed durable pattern, `permanent_oracle_fusion_knowledge.md` §1) and `security_kind: ai_agent_access` as a distinct security category — these should become KG entity/edge fields on `AI_AGENT`, not retrieved text. **Caveat grounded in inventory §7: there is no real Agent Studio or Oracle Agent API integration in this codebase today.** Any "Agent/Assistant" entity modeled here is a knowledge-representation of what Oracle's docs describe, not a live integration with Oracle's own agent platform — don't let the architecture imply an integration that doesn't exist.

## 12. Image/AI/navigation knowledge: what NOT to do

Explicitly rejecting three plausible-sounding approaches, each ruled out by the evidence above:
- Treating all AI knowledge as ordinary RAG text chunks — rejected because the structured fields already distinguishing agentic/generative/oracle-provided/customer-setup would be flattened into less precise retrieved prose.
- Relying on semantic similarity alone for navigation validation — rejected; it's exactly the failure mode the Navigation Resolver's own confidence bucketing and no-evidence rule were built to avoid, and the register has no path data to be similar to in the first place.
- Vectorizing all 2,262 images regardless of relevance — rejected on cost and on the asset matrix's own finding that the existing 707-image selection rule (evidence-value-driven, not random) is already the right selection discipline; blanket embedding would dilute it.

## 13. Current architectural gaps

See `portal_knowledge_gaps.md` for the full ranked list with severity. Summary here: the two highest-severity gaps are (a) 26D has no real structured content in the portal at all, and (b) the register/relationships/permanent-knowledge artifacts that **do** exist have no ingestion path into the portal's structured DB, KG, or RAG stores — they are reference material sitting outside the running system. Both are closeable with additive, scoped work; neither requires touching the existing KG schema, the register's 92 fields, or the 707 image inspections.

## 14. Do not overengineer

**Must have now** (closes the current gap, nothing more):
1. A structured release-feature table shaped to receive `change_register.json`'s fields (or an adapter that maps its fields into the existing `release_features/{release}.json` shape plus the fields that shape is missing) — this alone unblocks real 26D data reaching `release_whats_new.get_release_catalog()` and therefore `should_auto_analyze`.
2. A KG producer for `oracle_fusion_26d_relationships.json` — writes `CHANGE` entities and the 11 relationship edges onto existing `MODULE`/`INTEGRATION`/`AI_AGENT` entity types, using the exact mapping in §6 below.

**Should have next** (high value, not blocking):
3. Ingest `permanent_oracle_fusion_knowledge.*` and `oracle_taxonomy.json`/`entity_registry.json`-style durable patterns into one small structured "durable pattern" table, queryable by concept/pattern name, so implementation copilot can cite durable Oracle knowledge exactly rather than re-deriving it per call.
4. A `NavigationPath` table seeded from whatever Redwood navigation-path evidence the Navigation Resolver has already extracted at query time historically (a persistence layer on top of existing extraction logic, not new extraction logic).
5. Fix the RAG-pipeline documentation/reality gap (query rewriting and reranking are dead code; either wire them in for Copilot chat or correct `knowledge_service.py`'s docstring claim).

**Future** (useful once the above is proven):
- Multimodal image retrieval.
- A dedicated structured "AI agent" entity type distinct from the generic `AI_AGENT` KG type, if/when a real Oracle Agent Studio integration is ever built.
- Extending the opt-in ingester schema (`product_area`/`source_urls`/`opt_in_expiration_release`) — already flagged in the release-cycle plan as needing a separate re-ingestion pass, not duplicated here.

Explicitly **not** recommended: rebuilding `core/knowledge_graph/`'s entity/relation vocabulary, replacing `knowledge_service.py` with a new fusion layer, building a second vector store, or re-running any part of the already-QC'd 26D classification.

## 15. Model/LLM responsibility

`core/model_router/`'s existing per-`TaskType` static policy table already encodes most of what's needed: deterministic code and structured/graph lookups should resolve everything exact (feature existence, classification values, navigation paths once built); RAG supplies explanatory grounding; the LLM is reserved for genuinely interpretive synthesis (impact narrative, test-step drafting, FDD section drafting) — each already routed through `model_router`'s task-type policies rather than a single default model. **No SLM training is recommended by this assessment.** The existing knowledge architecture, once the Must-Have-Now gaps above are closed, gives the LLM calls in test-gen/impact-analysis/nav-resolution substantially more precise, Tier-1/2-grounded context than they have today — that is the correct lever to pull before considering any model-training investment, consistent with the task's own instruction not to recommend SLM training without evidence.

## 16. Final recommendation answers

1. **What should the knowledge architecture look like?** As diagrammed in §2 — one retrieval/fusion facade (`knowledge_service.py`, extended) sitting in front of three stores (structured DB, KG, vector/RAG), each holding what it's actually good at holding, feeding the same four portal features that exist today.
2. **What stays structured data?** Feature-level facts: identifiers, classifications, setup/enablement, testing priority, security/integration/redwood flags, confidence, source references, navigation paths once built.
3. **What belongs in a graph?** Every relationship already present in `oracle_fusion_26d_relationships.json`'s 11 sub-keys, mapped onto `core/knowledge_graph/`'s existing entity/relation types (see mapping in `portal_knowledge_schema.md`).
4. **What belongs in RAG/vector search?** Oracle's own prose (release notes, implementation guidance), free-text evidence quotes/analyst notes, explanatory material — never the enumerable classification fields.
5. **What should be deterministic?** Navigation validation, confidence thresholds, evidence-requirement gates, source-authority precedence, Redwood-risk-to-test-type mapping.
6. **What should the LLM handle?** Impact-analysis narrative, test-case step drafting, FDD section drafting, summarization, cross-source reasoning — always after, never instead of, the above layers.
7. **How do permanent/release/customer knowledge interact?** Via relationship edges only, never by copying content across tiers (§4) — enforced by the KG's existing scope model, extended rather than replaced.
8. **How should Navigation Resolver use the knowledge layer?** Exactly as it does today (retrieve → no-evidence-means-no-LLM-call → constrained synthesis → deterministic confidence bucket), plus a persistence step so confirmed paths become exact-lookup structured data over time (§6).
9. **How should Test Generator use it?** Structured fields for classification/prerequisites, graph traversal for cross-feature impact, RAG for explanatory/example content, LLM for drafting — per §7.
10. **How should quarterly release assurance use it?** The relationship-chain producer (§9, §14 item 2) is the one piece of net-new infrastructure that makes the full "new release → impacted processes → impacted tests → regression recommendation" chain real instead of partially simulated.
11. **Five highest-priority changes?** (1) structured release-feature table/adapter for `change_register.json`-shaped data; (2) KG producer for the relationships file; (3) real 26D ingestion once Oracle publishes it (currently correctly blocked, not a code gap); (4) durable-pattern table for `permanent_oracle_fusion_knowledge.*`; (5) fix or honestly document the query-rewriting/reranking dead-code gap in the RAG pipeline.
12. **Can the current architecture realistically reach >80% on a meaningful Oracle Fusion benchmark without SLM training?** **Not claimable now, and not evaluated here** — no benchmark has been run. The architectural lever that would most plausibly move a real benchmark score is closing the Must-Have-Now gaps (structured grounding reaching the LLM calls that currently only get it transitively through one facade call), which should be measured against `portal_evaluation_framework.md`'s proposed categories before any claim is made either way.
13. **Now vs. later?** Per §14's three-tier list — nothing here requires a redesign of any existing, working system.
