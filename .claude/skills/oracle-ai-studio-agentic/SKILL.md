---
name: oracle-ai-studio-agentic
description: Use when reasoning about, planning tests for, or generating anything about Oracle Fusion AI Agent Studio artifacts (agentic apps, workflows .wf, business objects .bo, tools, policies, Ask Oracle plugins, Fusion Claw configuration) or Oracle's own workflow and app test authoring (ATLAS-style tests, evaluation modes, sync and drift). Evidence is Oracle's UPL-1.0 oracle/fusion-ai-studio repository at a pinned commit; research and test-design guidance only, no product code.
---

# Oracle AI Agent Studio artifacts (from oracle/fusion-ai-studio, UPL-1.0)

Evidence: `data/oracle_knowledge/upl_intelligence/agentic_workflow_patterns.json` (counts) and the staged repo (commit in `upl_staging_manifest.json`). Adapted, condensed text; (c) 2026 Oracle and/or its affiliates, licensed UPL-1.0 (see `.claude/THIRD_PARTY_NOTICES.md`). Knowledge is `sme_review: pending`. The repo is sample and reference material, not a statement of what a customer pod runs.

## Artifact kinds (as the repo's own routing table names them)
Workflow `.wf`, agentic app `.app`, business object `.bo`, tool `.tool`, deeplink `.dl`, topic, agent, connector definition and instance, approval process, policy store `.policy` and `.policyTemplate`, document schema, function template, Ask Oracle plugin `.aoplugin`, Fusion Claw settings (an `.app` for settings plus `.wf` for capabilities). In the 144 published workflows the artifact mix is 97 `.bo`, 144 `.wf`, 5 `.app`, 2 policies, 2 policy templates, 1 tool, 1 deeplink. Areas: HCM (absences, benefits, career development, compensation, employment, human resources, journeys, learning, recruiting, succession, talent management, time and labor), Finance (ledger insights), SCM, Procurement.

## What workflows are made of
Node-type frequency across the 144 workflows (occurrences): CODE 1162, BO_FUNCTION 578, CONDITION 488, LLM 386, RETURN 311, START 184, END 184, SWITCH 146, REST 140, SET_FIELDS 84, EMAIL 70, WORKFLOW 42, LOOP 34, TOOL 32, PARALLEL 23, WHILE 6, CAPABILITY 4, POLICY 3. Reading: most nodes are deterministic (code, business-object function, branching); LLM nodes are about one in ten. A test strategy that only grades model text misses most of the logic.

## Oracle's test authoring model (concepts QAVA can borrow; not QAVA features today)
- Test shape follows the interaction, not the trigger: one invocation with one response is a single-turn test; a scripted multi-turn dialogue is a conversation test.
- Evaluation modes: deterministic, hybrid, semantic-focused. A semantic judge is added only when a semantic (LLM/agent/RAG) node owns the final output; routing or transformation-only paths stay deterministic. Rubric items carry stable ids.
- Data capture policies: record-later, record-now, model-generated, baseline-replay. Replay data is data, assertions are contract.
- Sync and drift: a plan classifies each existing test as evidence-refresh (re-record, leave assertions alone), contract-update (change only fields named by drift codes) or review (never auto-rewrite custom or orphaned tests).
- Loop coverage is an extra scenario facet; scenario identity is never replaced by a loop-specific kind.

## Using this in QAVA
- Generating tests for agentic apps: derive scenarios from node paths (conditions, switches, loops) before writing prompts; give each LLM-owned output a rubric and everything else a deterministic assertion.
- Do not claim QAVA validates Fusion agents until a test run exists; pair with `oracle-agentic-research` for evidence classes.
- Never copy the repo's workflow files into customer deliverables as if QAVA authored them; cite repo and commit.
- Artifacts carrying Apache-2.0 frontmatter elsewhere in Oracle's skills repo are excluded from adaptation (see `oracle-upl-library`).
