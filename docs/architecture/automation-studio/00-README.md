# QAVA Automation Studio — Phase 0 Blueprint

**Status:** Draft for approval. No product code has been written.
**Baseline:** `origin/develop` @ `37021bf` (branch `docs/automation-studio-blueprint`).
**Recorder base:** Stepwise extension (`Documents/stepwise-extension/stepwise-extension`, v1.0.0, not under source control), hardened with patterns taken from `fusion_test_studio/`.
**Date:** 2026-11-04

## Deliverables

| # | Deliverable (Part H) | File |
|---|---|---|
| 1 | Eight-member panel report | [01-panel-report.md](01-panel-report.md) |
| 2 | Competitive feature matrix | [02-competitive-matrix.md](02-competitive-matrix.md) |
| 3 | Product blueprint | [03-product-blueprint.md](03-product-blueprint.md) |
| 4 | Technical architecture | [04-technical-architecture.md](04-technical-architecture.md) |
| 5 | Repository gap analysis | [05-gap-analysis.md](05-gap-analysis.md) |
| 6 | Implementation roadmap | [06-roadmap.md](06-roadmap.md) |
| 7 | Risk register | [07-risk-register.md](07-risk-register.md) |
| 8 | Decisions requiring approval | [08-decisions-for-approval.md](08-decisions-for-approval.md) |

## Executive summary

1. **QAVA already has more of the backend than expected.** The following tables are all in place, project-scoped, with a governed DRAFT → IN_REVIEW → APPROVED → ACTIVE lifecycle:
   - versioned automation flows (`automation_flows` / `automation_flow_versions`)
   - an append-only object repository (`automation_objects` / `automation_object_locator_versions`)
   - suites
   - execution runs and per-step results
   - environment profiles with capability levels

   What is missing is a real recorder feeding these tables, a trustworthy Playwright runtime, and a product-grade UI on top of them.
2. **Stepwise is the right recorder UX base. It is not a safe product base as it stands.** Its side panel, step editor, multi-candidate locators, utilities and assertions are strong. It also:
   - stores passwords in plain text
   - runs on `<all_urls>` in every frame
   - plays back using untrusted synthetic DOM events
   - keeps everything in `chrome.storage`
   - has no Fusion awareness

   We keep the UX and capture engine. We replace storage, security and playback.
3. **The Fusion Test Studio side project has already solved the hard trust problems.** It has a project-bound pairing token, capture-time redaction, an HTTPS host allowlist, row context for ADF tables, `data-oj-subid` locators and a portal receiver contract. We port those *into the portal* rather than run a second app.
4. **Playback must be Playwright on the server or a worker, never the extension.** The extension records, previews and checks locators. A run's pass or fail verdict only ever comes from a Playwright worker in a fresh browser context.
5. **Three correctness and security issues must be fixed before anything is marketed:**
   - `runner.py` marks a run PASSED when every step executed, even with no assertions (false-pass risk).
   - The adapter `break`s on the first failure without writing rows for the steps that never ran (silent skipping).
   - `run_flow_execution_job` does not revalidate scope (G1-1 gap).
6. **MVP (Release 1) is one complete loop, done well:** Record → Review & edit → Assert → Parameterise → Save → Run in a fresh session → Inspect evidence, within a selected project and DEV/TEST environment. Suites (sequential) and a basic object repository are included because the tables already exist. Reusable components, datasets, parallelism and agents are Release 2.

## Product success criterion (verbatim target)

> A functional Oracle Fusion tester should be able to open QAVA Automation Studio, select a project and DEV/TEST environment, record a business process in Fusion, review and edit the steps, add assertions, save the test, and replay it successfully in a fresh browser session.

Every MVP acceptance criterion in [06-roadmap.md](06-roadmap.md) traces back to this sentence.

## Sources for the competitive benchmark

Public Opkey material only. No proprietary internals.
- [opkey.com/oracle](https://www.opkey.com/oracle)
- [How to choose a test automation platform for Oracle Fusion](https://www.opkey.com/blog/how-to-choose-a-test-automation-platform-for-oracle-fusion-cloud-applications)
- [Opkey AI test automation](https://www.opkey.com/ai-test-automation)
- [Oracle Cloud updates](https://www.opkey.com/oracle-cloud-updates)
- [Opkey distributed deployment — network layout](https://www.opkey.com/blog/OpKey-Distributed-Deployment-Network-Layout)
