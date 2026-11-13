# QAVA agent claims → evidence register

Purpose: every agent named in print or on the marketing site, mapped to the code that
backs it, the tests that cover it, and the honest limit. Built 2026-10-30 from file
names, docstrings and a few greps. It is **not** a verified audit: the `Status` column
says what still needs a human check. Re-check each release and before every reprint.

Status key: **Backed** (code + tests, claim holds) · **Partly** (exists, claim is wider
than what is built or run live) · **Unverified** (no evidence found yet) · **Reword**
(copy should change to match reality).

Source of the claims: `PRODUCT_SOLUTIONS` in `static/marketing/oracle-ai-site/pages.py`.

| # | Print claim | Backing code | Tests / evidence | Limit | Status | Action |
|---|---|---|---|---|---|---|
| 1 | Requirements agent | FDD source analysis, `generators/fdd_generator.py` (prompt forbids inventing rules) | `evaluation/fixtures/fdd_section12_*` before/after | No line-to-source trace verified; fixtures are one section (procurement) | Partly | Check the "each line linked to its source" claim in the UI; name the agent "FDD drafting" if it is the same code |
| 2 | Configuration review agent | `core/configuration_review.py` (deterministic, no LLM), `agent/config_workbook_reviewer.py` | `test_configuration_review*.py`, `test_config_workbook_review_latest.py` | Datasets exist for some projects only | Backed | Say "rules based" not "AI" for the deterministic part |
| 3 | Estimation agent | `core/estimation_engine.py` (`calculate_estimation`, taxonomy driven) | No dedicated test found | A calculator, not an agent | Reword | Call it "estimation engine"; add a test |
| 4 | Test design agent | `core/test_generator.py`, KB reuse | `evaluation/fixtures/testgen_*`, `tests/sample_run.py` | Quality depends on the LLM provider and date; no general accuracy number | Partly | Publish only fixture based numbers with date and model |
| 5 | Execution agent, "overnight end to end runs" | `core/flow_execution_engine.py`, capability gate, `automation/` | `test_flow_execution_engine.py`, `test_flow_execution_gate.py`, `test_run_execution_job_capability_gate.py` | **Mock adapter unless `ENABLE_FUSION_EXECUTION` and an approved environment profile.** No scheduler found, so "overnight" is unverified | Partly | Do one real pod run; confirm or drop "overnight" |
| 6 | Triage agent | `core/database.py::get_suite_failure_triage` groups real `failure_classification` | `test_execution_evidence_derivation.py` | Groups by classifier, no LLM. Does not diagnose or fix | Partly | Say "groups failures by cause" |
| 7 | "A proposed fix whenever a screen changes" | `fusion_test_studio/healing.py` (`propose_healing`, human review required, never overwrites history) | `fusion_test_studio/tests/` | Lives in the **separate** Fusion Test Studio (port 8090), not wired into the portal's Fusion Testing | Partly | Either say "in Fusion Test Studio" or wire it in before claiming it for the portal |
| 8 | Release reading agent | `core/release_whats_new.py`, `core/copilot/ingestion/release_ingester.py` | `test_release_ingester_structured_features.py`, `test_release_diff.py`, grounding benchmark 96.4% / 100% on 56 features | 26D catalogue built from a QC'd register, not parsed live by an LLM | Backed | Say "register backed" |
| 9 | Impact agent | `core/impact_analyzer.py`, severity rules, citation tiers | `test_impact_citation_tiers.py`, `test_impact_evidence_classification.py`, `test_impact_scope_provenance.py`, `test_impact_job_authorization.py` | LLM output; 26C verified on demo1, 26D not run for a project | Backed | State the release and model |
| 10 | Regression planning agent | `core/regression_predictor.py`, `core/regression_suite_lineage.py` | `test_regression_predictor_*`, `test_regression_suite_lineage.py` | Human approval gate before any run | Backed | None |
| 11 | Drafting agent / Source check agent | `generators/fdd_generator.py` | See row 1 | No separate "source check" component found | Unverified | Find or drop the name "Source check agent" |
| 12 | "Agents hand work to each other" | `agent/mesh/` (`release_intelligence_agent.py`, `quality_mesh_agent.py`, `knowledge_mesh_agent.py`), `ManagerAgent` | none checked | Mesh covers 3 agents; manager loop is for monitoring and QA of the portal, not the 11 above | Partly | Reword to "one shared Oracle context", or show the mesh |
| 13 | "Nothing changes until your team approves" | DRAFT→READY approval, suite approval, `assurance_engine` sign-off | `test_assurance_engine.py`, `test_regression_suite_lineage.py` | Holds where gates exist; not every feature has one | Partly | List which actions are gated |
| 14 | 30% / 70% / 70% / 85% stats | n/a | None in repo | Described as typical client outcomes; no measurement basis stored | Unverified | Keep source (client, dates, method) beside each number |

## What this register should be, ideally

1. **One row per claim, not per agent.** Customers challenge sentences ("overnight",
   "proposes a fix"), not nouns. Every sentence in print gets an ID.
2. **Single source of truth.** Generate the site copy and the brochure agent list from
   this file (or at least check them against it in CI), so print cannot drift ahead of
   the product.
3. **Four fields per row, always:** claim, code path, last evidence (test run, benchmark
   or live run with a date, model and release), and limit. A row with no evidence is
   visibly red.
4. **Evidence levels, not yes/no:** *documented → unit tested → benchmarked on fixtures
   → run on a real pod → run for a client.* Wording follows the level reached
   ("designed to", "tested on", "has run on").
5. **Per-agent eval card:** inputs, the gate that checks the output (rules, citations,
   human approval), a fixed test set, last result, known failure modes. `evaluation/`
   already has the runner; most agents lack fixtures.
6. **Live-run log:** dated real pod runs with screenshots, evidence packs and the
   operator. This is what turns "we simulate" into "we ran it".
7. **Release cadence:** re-run the register each Oracle quarter and before each reprint;
   an owner and a sign-off date on the page.
8. **A customer-facing one-pager derived from it:** "How we validate", with the evidence
   level of each agent stated plainly.

## Gaps to close before the next brochure run

- Decide row 5 and row 7 wording, or complete a live pod run and the portal wiring.
- Rename or remove "Source check agent" unless a component exists.
- Add a test for the estimation engine; rename it from "agent".
- Store the basis for the four headline percentages.
- Add fixtures for FDD drafting beyond one procurement section.
