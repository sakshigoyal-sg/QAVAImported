---
name: oracle-agentic-research
description: Use when discussing or planning around Oracle Fusion Claw, AI Agent Studio, ATLAS testing, Fusion Agentic Applications, Companion, Agentic Home, Enterprise Operating Envelope, Outcome Trust Harness or Outcome Receipt: evidence class of each concept (inspected Oracle artifact vs announcement vs unverified), and how QAVA could eventually validate agent outcomes. Research only, no product work.
---

# Oracle agentic capabilities: evidence ledger

Updated 2026-12-01 after directly inspecting Oracle-authored files. Evidence classes: **A** inspected Oracle-authored artifact (repository text I read); **B** official announcement/blog seen only via search summary (Oracle pages returned HTTP 403, not read); **C** research hypothesis; **D** possible QAVA opportunity. A sample is sample evidence, never proof of customer-environment behaviour or of Fusion Claw interfaces.

## Inspected: `oracle/fusion-ai-studio`, branch `release-26D` @d80de9655e6d (2026-11-25, UPL-1.0)
`release-26D` is the default and current branch (also `release-26C`, `main-legacy`, `aistudio-catalog`). Class A findings:
- **ATLAS exists by name**, "Agentic Testing and Lifecycle Automation Suite": `README.md` (lines 24, 139-145, 259-267) and prompts under `.agents/skills/aistudio/references/prompts/` (`workflow-test-authoring.md`, `app-test-authoring.md`, `workflow-conversation-test-authoring.md`). It ships inside the aistudio skill and CLI; no ATLAS version number, no separate licence, no committed sample test JSON or reports. The runtime (`aistudio.js` (upstream repository, scripts folder; not a file in this repo), 4 MB; `extensions/aistudio-extension.zip`) was **not read**, so everything below is from authoring prompts only.
- Concepts present in those prompts: replay data (`--data-source file|live`) that holds external calls fixed while routing and LLM nodes still run; deterministic assertions, node and execution-count assertions, `pathAssertions.mustExecute`/`mustNotExecute`; a semantic judge with rubric and minimum score; tags (`smoke`, `regression`, `release-upgrade`) and scoped runs; an Economic Profile with accepted baselines and AI-unit budgets; `--run-label` and a compare command for same-data model comparison; scripted multi-turn conversation tests; token, latency and output capture. CI/CD is only claimed in the README: no pipeline, exit-code or threshold was read.
- **Fusion Claw** appears only as a configuration surface (`references/prompts/fusionclaw-configuration.md`: goals, skills, capabilities and autonomous-agent settings of an Agent Studio app) and a README docs link. Nothing in the repository defines a Claw runtime interface, API or test hook.
- "Agentic home plugin" appears once (`SKILL.md` line 40, an Ask Oracle plugin row). "Companion" appears only as an ordinary word, not the product.
- **Not found in any inspected file:** Enterprise Operating Envelope, Outcome Trust Harness, Outcome Receipt.
- Samples (`aiapps/hcm`, `fin/ledger-insights`, `scm/*`, `prc/purchasing`; EPM-style logic in a workforce-planning skill's `business-logic.md`): sample evidence for business rules, listed in the scratchpad notes only.

## Not verified (class B, from search summaries; downgraded from the earlier ledger)
Claw announced 2026-09-29; Agentic Applications announced 2026-03-24 (22 apps) and a Claw-powered set 2026-10-26; Companion and Agentic Home announced 2026-10-26; Envelope, Trust Harness and Receipt described in Oracle blogs as policy layer, runtime enforcement and per-run audit record. Re-read them in a browser before relying on any of it. AI Agent Studio is documented in 26B-26D guides (class B until read).

## Rules
1. Keep classes apart; never merge a sample, an announcement and a supported interface.
2. No claim that an agentic outcome is automatable or has a supported API without a read source; none exists yet.
3. Do not implement product functionality from this skill; do not execute or integrate ATLAS or any Oracle tool without a separate approval.

## Principles worth reusing for QAVA's own AI evaluation (class D, from read prompts)
Hold external calls fixed with replay data while evaluating the model-dependent steps; assert required and prohibited paths; combine deterministic checks with a rubric-based judge only where deterministic checks cannot decide; tag tests for selective runs; keep accepted baselines and budgets; compare models on identical data and report only token and cost fields actually emitted. See `ai-engineering` and `test-engineering`.

## To verify next
Read the 26D Financials What's New (`26D-fin-wn-f51915`) and the AI Agent Studio guide in a browser or authorised corpus; inspect the aistudio.js source (scripts folder) in the upstream oracle/fusion-ai-studio repository (not a file in this repo) for the real ATLAS behaviour before claiming any ATLAS capability.
