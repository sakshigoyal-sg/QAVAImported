---
name: oracle-fusion-setup-tasks
description: Use when planning or reviewing Oracle Fusion functional setup for Financials, Procurement, Order Management, Supply Chain, Projects, CX or HCM at task level — which setup tasks exist under an offering and functional area, which load mode Oracle declares for a task (FSM, REST, HDL, FBDI, ESS), and the order of Oracle's implementation-guide chapters. Not for Core HR dependency order (see oracle-domain-knowledge) and not a source of configuration values.
---

# Oracle Fusion setup tasks (task level)

Data: `data/oracle_knowledge/upl_intelligence/setup_task_hierarchy.json` and `implementation_guide_order.json`, derived by `scripts/build_upl_intelligence.py` from Oracle's UPL-1.0 Fusion Setup Configuration Registry (pinned commit, attribution in `_meta`). Evidence class `machine_extracted_from_vendor_file`; SME review pending. Not legal advice.

## What it answers
- **What tasks sit under an area.** pillar > offering > functional area > task (825 task skills; Financials 78, Procurement 51, Order Management 14, Manufacturing and Supply Chain Materials Management 111, Product Management 41, Project Financial Management 14). The registry's setup-task catalog lists 2,556 tasks; only the 825 have a task skill, so absence here is not absence in Oracle.
- **How Oracle says a task is loaded.** `dataloader_import_mode`: FSM (Functional Setup Manager export/import) 452, REST 248, HDL 41, FBDI 10, ESS 12, CXIMPORT 5, none 57. Use it to choose a configuration-load test approach, not to promise that a load works in a given pod.
- **Order of implementation chapters.** Only Procurement has a numbered chapter sequence (35 entries); other offerings list references without an order. Chapters are documentation pointers, never fetched.

## Rules
1. **No ordering claim for ERP/SCM tasks.** Oracle publishes task dependencies for HCM only (`hcm_setup_dependencies.json`). Say "Oracle does not publish task order here" and defer to the implementation guide or an SME; never infer order from alphabetical or catalogue position.
2. **Release.** Chapter URLs carry a release (`release_in_url`). Compare with the customer's release before quoting; a different release is a flagged mismatch, not a fact.
3. **Do not invent task names or codes.** Use `task_code` and `task_name` verbatim; if a requested task is not found, report not found.
4. **Tests.** A task's load mode suggests a verification route: FSM or REST setup can be read back via the export/REST of the same object; FBDI/HDL loads need a load-and-reconcile test. Mark them as design suggestions.
5. **Cite** repo, commit and path from the record; keep the UPL notice with any redistribution.

## Related
`oracle-upl-library` (what was acquired), `oracle-domain-knowledge` (packs, provenance), `oracle-source-authorization` (what may be ingested).

## How QAVA consumes it
`core/oracle_setup_intelligence.py` looks tasks up for a question (pillar-scoped, at least two matching terms) and `get_context` in `core/knowledge_service.py` carries them as `GroundedContext.setup_intelligence`, rendered in `to_prompt_context` with the no-ordering and not-SME-reviewed labels. It is gated by `oracle_github_upl / runtime_retrieval` in the source registry and returns nothing when the gate blocks or the registry is unreadable. It never makes a context `grounded`. Tests: `tests/test_oracle_setup_intelligence.py`.
`module_setup_map.json` (from `scripts/build_module_setup_map.py`) joins each of the 54 module packs to registry areas: 32 have task files, 22 are explicit gaps (for example Cash Management, Tax, Revenue Management, Succession Planning, Order Promising). Read a gap as "no task files in the pinned registry commit", never as "no setup in Oracle". `setup_areas_for_module()` returns it; the join is a hand-written name table (`inferred_name_match`, SME pending).
