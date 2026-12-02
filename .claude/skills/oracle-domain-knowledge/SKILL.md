---
name: oracle-domain-knowledge
description: Use when adding, using or reviewing Oracle Fusion functional knowledge (Core HR first; also Financials, SCM, EPM, OIC, FDI, Redwood, security): packs under data/oracle_knowledge, provenance and SME-review status, approved sources, what may be written and what must stay unverified.
---

# Oracle domain knowledge

Non-negotiable: Oracle knowledge never comes from model memory. Sources only from `docs/KNOWLEDGE_SOURCES.md`; names resolve against `data/oracle_taxonomy.json` / `data/oracle_module_registry.json`; static catalogs carry `_meta.extension_policy`. Unreviewed content is `sme_review: pending` and is never described as approved.

## What exists (verified 2026-12-01)
| Pack | Built by | Holds | Status |
|---|---|---|---|
| `data/oracle_knowledge/core_hr.json` | `scripts/build_oracle_knowledge_pack.py core_hr` | 26D quarterly release changes in Oracle's Global Human Resources area (6 modules, 44 changes) | Release knowledge only; SME pending |
| `data/oracle_knowledge/core_hr_functional.json` | `scripts/build_core_hr_functional_pack.py` | Core HR topics -> official chapters of guides `fawhr` and `faigh` (URL, excerpt); empty process templates | Index only; templates not extracted; SME pending |
| `data/oracle_knowledge/domain_sources.json` | `scripts/build_oracle_domain_sources.py` | Approved ingested guides per pillar; candidate official URLs not yet ingested | Provenance index |
| `data/oracle_knowledge/modules/*.json` (54 packs + `index.json`) | `scripts/build_module_intelligence.py` | Per module: verbatim guide sentences by facet (prerequisites, configuration, navigation, security, integrations, business rules, exceptions), privilege/role codes, process links, 26D register impact, gaps | `machine_verified_quote`; SME pending; excerpts of ~1,150 ingested chapters only |
| `data/oracle_knowledge/domain_coverage.json` | `scripts/build_domain_coverage.py` | Per technology and domain (REST, FBDI, HDL, OTBI, Redwood, EPM, OTM, GTM, BFSI, Healthcare, Manufacturing, Retail): local evidence or `no_local_source` | Counts and quotes only |

Keep functional knowledge (how Core HR works) separate from quarterly release knowledge (what changed in 26D).

## Filling a process template
For one topic at a time: read the cited chapters, then fill a field of `process_template` (business objective, prerequisites, configuration dependencies, roles, required data, sequence, rules, outcomes, negative/exception/security scenarios, downstream dependencies, release info, integration mechanisms) **only with text traceable to a chapter**, record the quote or section, and leave `null` where the source is silent. Never add navigation paths, role or privilege names, API payloads or configuration values that the chapter does not state. Set `extraction_status` and keep `sme_review: pending`.

## Coverage rules
- Core HR gets depth first; Financials, SCM, EPM, OIC, FDI, Redwood, security are foundational: source index first, content only after an approved source is ingested. EPM, OIC and FDI roots are not ingestion-approved yet; ingestion needs a `docs/DECISIONS.md` entry.
- Redwood design guidance and Oracle Modern Best Practices have no official source identified yet: do not write about them from memory.
- Ingestion caps (`MAX_CHAPTERS`) mean KB entries are excerpts; the full-chapter index is the functional pack.
- Check any change with the `oracle-accuracy-reviewer` agent; run `tests/test_oracle_knowledge_pack.py` after pack changes.

## Using the module packs
Runtime: `core/oracle_module_intelligence.py::get_module_intelligence(module)` (also attached to `GroundedContext.module_intelligence` by `knowledge_service.get_context`; it does not set `grounded`). Development: read the pack for the module, then the cited chapter. Facet text is matched by wording cues, so it can include a sentence that is on topic but not a rule; treat as a lead to the source chapter. The `process_links` entries marked "title tokens" are weaker than "verbatim" ones. Technical interfaces: skill `oracle-technical-integration`.

## References (load only the one you need)
Generated from the runtime data by `scripts/build_skill_references.py` (counts, gaps and where to look; no quotes): `references/core-hr.md` (17 process models, gaps, relationship support), `references/hcm.md`, `references/financials.md`, `references/scm.md`, `references/procurement.md`, `references/projects.md`, `references/cx.md`. Process models: `data/oracle_knowledge/process_models/` (`core_hr.json`, `cross_module.json`, `module_relationships.json`); each element says its basis: `verified_quote`, `verified_cooccurrence`, `inferred` or `modelling_vocabulary`. Do not hand-edit references; rerun the script. EPM, OTM/GTM and industry processes have no or thin local text: see `data/oracle_knowledge/domain_coverage.json`, and add nothing to them from memory. New Oracle text may only be collected for a source whose row in `source_authorization.json` allows it (skill `oracle-source-authorization`).

## Development knowledge vs runtime knowledge
This skill helps development. QAVA runtime answers use the ingested KB, ChromaDB and the knowledge service; do not assume editing a skill changes runtime output.
