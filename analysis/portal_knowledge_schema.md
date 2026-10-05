# Portal knowledge schema — conceptual data model

Entities below are retained only where justified by evidence already inspected (the register's 92 fields, the relationships file's 11 sub-keys, the existing KG's 11 entity types). Several entities listed in the task template's example (`Capability`, `Report`, `AnalyticsObject`, `Role`, `Privilege` as first-class types) are deliberately **not** created as separate KG entity types — the evidence shows these are better represented as fields/flags on existing entities (see notes per row). Creating them as new types would be new-type proliferation without a concrete query that needs them today.

## Entities to add or extend

| Entity | Purpose | Key fields | Source | Relationships | Structured/RAG/Graph | Release scope | Confidence |
|---|---|---|---|---|---|---|---|
| `CHANGE` *(exists, extend)* | One Oracle feature change, one row per `change_id` | `change_id, oracle_feature_id, release, feature_name, pillar, module, oracle_impact_classification, oracle_enablement_classification, our_customer_impact, testing_priority, testing_coverage, security_kind, integration_change, redwood_ui_change_kind, confidence` | `change_register.json` (Tier 2) | `AFFECTED_BY` (existing, from TEST_CASE/MODULE), `INTRODUCED_IN` (existing, → RELEASE), new: `USES` (→ INTEGRATION), new: `REQUIRES` (→ a to-be-added `Configuration` field, see below) | **Structured DB primary**, graph edges secondary | Release-specific | Tier 2, per-row `confidence` field already present |
| `RELEASE` *(exists, extend)* | One Oracle quarterly release | `release_code, test_pod_date, production_date, catalogue_ingested bool` | `release_calendar.py` (already real) + new catalogue-ingested flag | `INTRODUCED_IN` (existing, ← CHANGE) | Structured DB | Release | N/A (fact, not a judgment) |
| `MODULE` *(exists, GOVERNED_GLOBAL, extend)* | Oracle Fusion module/product area | `module_name, pillar, oracle_canonical bool` | `entity_registry.json` (already real) | `BELONGS_TO` (existing, ← PROCESS/TEST_CASE/CHANGE) | Structured DB / Graph | Cross-release, durable | Tier 2 |
| `INTEGRATION` *(exists, extend)* | A named integration touchpoint/mechanism | `kind (rest_api / fbdi / data_import_export / external_system / bicc_extract / webhook), change_kind (new/changed/deprecated)` | `change_register.json`'s `integration_touches`/`integration_change` | `USES` (existing, ← CHANGE/PROCESS/TEST_CASE) | Graph | Release-instance, durable taxonomy | Tier 2 |
| `AI_AGENT` *(exists, extend)* | A named Oracle AI agent/assistant | `name, oracle_provided bool, customer_setup_required (yes/no/unclear), changes_existing_workflow (yes/no/unclear), agentic bool, generative bool` | `change_register.json`'s `ai_*` fields | `USES` (existing, ← PROCESS/TEST_CASE), `INTRODUCED_IN` (existing, → RELEASE) | Graph, with structured flags | Release-instance; the agent concept itself durable | Tier 2 |
| `BusinessProcess` *(new field, not a new KG entity type)* | A cross-module business-process label | Represented as a string value on `CHANGE.impacted_business_process` and surfaced via a new relation (below), **not** promoted to its own entity type — the register's own disclosure is that these clusters are found by shared-terminology inference, not a stable Oracle-defined id; minting a first-class entity for an inferred label risks treating inference as fact | n/a (field, not entity) | new relation `RELATES_TO_PROCESS` (CHANGE → PROCESS, weight = inference confidence) | Graph edge, not a new entity table | Release-instance | Tier 4 (explicitly disclosed as inference) |
| `Configuration` *(new field, not a new entity type)* | Setup/enablement requirement | Represented as fields on `CHANGE` (`oracle_enablement_classification`, `configuration_setup_required`) — not a separate entity, since the register shows no stable configuration-object identity independent of the feature it belongs to | n/a | n/a (field) | Structured DB | Release-instance | Tier 2 |
| `NavigationPath` *(genuinely new entity)* | A verified Oracle Redwood navigation path | `work_area, task, page, action, redwood_equivalent, source_url, confidence, release_introduced` | New — populated only from genuine Navigation-Resolver-extracted evidence (`nav_resolver.py`'s `_extract_candidates`), never invented | `BELONGS_TO` (→ MODULE), optional `INTRODUCED_IN` (→ RELEASE) if a path is release-new | Structured DB (exact lookup is the whole point) | Cross-release, durable once verified | Tier 1 only (Oracle's own navigator labels) |
| `ImageEvidence` *(genuinely new entity)* | One inspected screenshot's structured finding | `feature_id (FK → CHANGE), image_path, inspected bool, legible bool, adds_detail (full/partial/none), contradiction_found bool, finding_text` | `work/image_evidence_26D.json` | `BELONGS_TO` (→ CHANGE) | Structured DB (linked table, not vectorized — see assessment §10) | Release-instance | Tier 2 |
| `TestScenario`/`TestCase` *(TEST_CASE exists, extend)* | unchanged from current KG definition | adds `redwood_automation_risk`, `test_type_category` (functional/UI/integration/security/ai_agent_validation) as explicit fields rather than free text | `change_register.json`'s `test_types`/`redwood_ui_automation_risk` | `TESTS` (existing), `AFFECTED_BY` (existing) | Graph + structured fields | Mixed | Tier 2/3 |
| `DurablePattern` *(genuinely new, small table)* | One named durable Oracle Fusion pattern | `pattern_name, category (structural/implementation/testing/relationship), description, evidence_example, derived_from (list of source docs)` | `permanent_oracle_fusion_knowledge.json`, verbatim | none required (standalone reference) | Structured DB (exact lookup by name/category) | Cross-release, durable | Tier 2 |
| `SourceDocument` *(implicit today via `source_files`, not yet first-class)* | One Oracle readiness-doc page | `url, title, release, module, ingested_at, content_hash` | `release_ingester.py`'s existing per-chunk metadata, promoted to a document-level record | Linked from `CHANGE.source_files` and from RAG chunk metadata | Structured DB (document registry) feeding both the vector store's metadata and the register's FK | Release-specific | Tier 1 |

## Entities explicitly NOT created

- **`Capability`** — the register has no stable capability-identity separate from the feature it's described on; `oracle_impact_classification`/`our_change_types` already capture this as fields.
- **`Task`, `Page` as separate entities from `NavigationPath`** — folding these into one `NavigationPath` row (work_area/task/page/action as columns) avoids a 4-entity-type join for what's really one verified path record.
- **`Role`, `Privilege`** — `security_kind` and `security_summary` on `CHANGE` already capture what the evidence supports; no corpus data names specific role/privilege identifiers precisely enough to warrant first-class entities yet. Promote this only if a future ingestion pass captures real Oracle role names structurally (flagged as a Future item, not Must-Have-Now).
- **`Report`, `AnalyticsObject`** — `reporting_kind`/`reporting_summary` fields on `CHANGE` are sufficient at current evidence depth; no distinct reporting-object identity exists in the data.
- **A second, parallel relationship-graph schema** — `oracle_fusion_26d_relationships.json`'s 11 sub-keys are reused as the producer's field-mapping source directly (see table below), not redesigned.

## Exact relationship-file → KG mapping (for the producer recommended in the assessment, §14 item 2)

| `oracle_fusion_26d_relationships.json` sub-key | KG entity/edge |
|---|---|
| `feature_to_module` | `CHANGE --BELONGS_TO--> MODULE` |
| `feature_to_business_process` | `CHANGE --RELATES_TO_PROCESS--> PROCESS` (new relation, or reuse `AFFECTED_BY` inverse if the existing relation vocabulary is preferred over adding one) |
| `feature_to_configuration` | fields on `CHANGE` (no edge) |
| `feature_to_security` | fields on `CHANGE`; optionally `CHANGE --REQUIRES--> ` a lightweight security-kind tag, if a query ever needs to traverse "all changes requiring new role grants" as a graph hop rather than a structured filter |
| `feature_to_integration` | `CHANGE --USES--> INTEGRATION` |
| `feature_to_workflow` | field on `CHANGE` (`workflow_approval` bool) — no edge needed, no stable workflow identity in the data |
| `feature_to_reporting` | field on `CHANGE` |
| `feature_to_testing` | `CHANGE --TESTS(inverse, i.e. TESTED_BY)--> TEST_CASE` once a test case is actually generated against it; until then, fields only |
| `feature_to_redwood` | fields on `CHANGE` |
| `feature_to_ai_agent` | `CHANGE --USES--> AI_AGENT` |
| `feature_to_related_feature` | `CHANGE --PRECEDES/RELATED (reuse PRECEDES or add a symmetric reference)--> CHANGE`, scoped to same-pillar cross-listings only (don't invent a new relation type for what's really a documentation artifact, not a business relationship) |

This mapping requires **zero new entity types** and **at most one new relation** (`RELATES_TO_PROCESS`, to keep the inferred-business-process edge visibly distinct in provenance from Oracle-stated relationships) — consistent with the assessment's "don't overengineer" guidance.
