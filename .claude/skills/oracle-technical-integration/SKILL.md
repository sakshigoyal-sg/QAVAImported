---
name: oracle-technical-integration
description: Use when work touches Oracle Fusion technical interfaces (REST, SOAP, FBDI, HDL, HSDL, BICC, OIC, FDI, OTBI, BI Publisher, ESS, FSM, Redwood, OMBP, Oracle security) or QAVA features that call or describe them. Tells you what evidence QAVA actually holds per interface, what is missing, and the rules for writing about the rest.
---

# Oracle technical integration intelligence

Oracle technical facts never come from model memory (CLAUDE.md, ADR-096). This skill is a map of **evidence**, not a tutorial.

## Step 1: check what evidence exists
`data/oracle_knowledge/domain_coverage.json` (built by `scripts/build_domain_coverage.py`) lists, for each technology, the local chapters that name it, up to 12 verbatim sentences with their docs.oracle.com URL, the 26D release-register features that mention it, and a `status`:
`local_text_and_release_register`, `local_text_only`, `release_register_only`, `thin_local_text`, `no_local_source`.
- Quote only from `sample` items, with the URL. A count is not depth: `local_chapters` says the term appears, not that the interface is explained.
- `no_local_source` (today OIC, FDI, OMBP, Fusion Claw; OTM and GTM among the domains) means: say it is not covered and what source would be needed. Do not describe it. ADR-096 pauses new docs.oracle.com ingestion; candidate URLs are recorded in `data/oracle_knowledge/domain_sources.json` and are not approved sources yet.
- Module-level statements (privileges and role codes, prerequisites, navigation, integrations, exceptions) are in `data/oracle_knowledge/modules/<pillar>__<module>.json` via `core/oracle_module_intelligence.py::get_module_intelligence`. Level is `machine_verified_quote`: the sentence exists at the URL; not SME-reviewed, not a completeness claim.

## Step 2: what QAVA itself does with these interfaces (verified in code)
- Fusion REST: Automation Studio's Oracle Fusion adapter polls scheduled processes through the REST API (`core/automation_studio/adapters.py`, action `wait_for_scheduled_process`, connection address ends at the REST version) and an Oracle Integration monitoring call (`wait_for_integration`). Both capabilities are labelled `AWAITING_LIVE_VALIDATION`.
- Configuration execution goes only through the pinned FSCR scripts (`core/fscr/`, skill `fscr-config-execution`); `EXECUTABLE_OPERATIONS` is the allow-list; pod behaviour is not verified.
- Release notes mention interface changes (for example BICC view-object deprecations): read them from `data/release_features/<release>.json`, never infer applicability to a release not in the register.
- Redwood: the register carries many Redwood changes per release; official Redwood design guidance has no identified source (`domain_sources.json`), so QAVA's Redwood automation behaviour is adapter-level and unvalidated against a live pod.

## Step 3: writing or generating technical content
1. Resolve names with `core/knowledge_service.py::resolve_module` and `data/oracle_taxonomy.json` first.
2. Attach a release/edition to every claim (docs are the ingested 26B edition; the register is 26D). Do not carry a 26B statement to 26D without saying so.
3. Mark each statement `machine_verified_quote`, `sme_verified` (only with a recorded reviewer) or `unverified`. Never upgrade by wording.
4. Endpoints, payload fields, file layouts, loader parameters and security role names must come from a cited chapter or be left out. If a test or FDD needs one that is not sourced, emit "needs source" rather than a plausible value.
5. For a new technology or module pack: add the term to `TECH`/`DOMAINS` in the build script, rebuild, run `tests/test_oracle_module_intelligence.py` and the `oracle-accuracy-reviewer` agent.

## Not for
Executing anything against Fusion (use `fscr-config-execution` and its approvals) or product features for OIC/FDI/OTM (no approved source).
