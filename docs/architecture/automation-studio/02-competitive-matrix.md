# 02 — Competitive Feature Matrix

The Opkey column reflects **publicly documented** claims only (sources listed in [00-README](00-README.md)). Where Opkey's public material does not mention a capability, the cell says "not stated publicly". The QAVA current state was verified on `origin/develop` @ `37021bf`.

**Classification:** **MVP** = required for Release 1 · **R2** = required for competitive release · **R3** = future enhancement · **—** = not required.

| # | Capability | Opkey (public) | QAVA today (verified) | Gap | Class |
|---|---|---|---|---|---|
| 1 | No-code test authoring | No-code drag-and-drop builder and recorder; NLP plain-language authoring | Flow Builder authors steps in a 10-action vocabulary via form fields (`static/pages/flow-builder.js:39`); not tester-grade | Business-sentence step editor, variables, assertion builder | **MVP** |
| 2 | Browser recording | Test recorder for business users | Stepwise is a standalone recorder with no backend. Studio has a minimal recorder in a separate app (`fusion_test_studio/browser_extension/`). The portal has no ingestion | Recorder + portal receiver | **MVP** |
| 3 | Playback | Execution engine/agent; hosted multi-browser cloud | `FusionPlaywrightAdapter`: raw selectors, env-var password, no candidate fallback (`automation/fusion_playwright_adapter.py:98-123`); default runs are MockAdapter | Runtime v2 + worker | **MVP** |
| 4 | Visual step editor | Drag-and-drop builder | Flow Builder edits DRAFT steps; Stepwise panel editor (no persistence to QAVA) | Unified editor in Studio | **MVP** |
| 5 | Object repository | Automatic detection of object property changes, with alerts | `automation_objects` + append-only locator versions (`core/database.py:661-698`); manual entry only | Recorder-fed objects, duplicate detection, validation | **MVP** (basic) / **R2** (advanced) |
| 6 | Reusable components | Not stated publicly in the sources reviewed (common in the category) | Stepwise "utilities" with params (local only); nothing in the portal | Component model + dependency impact | **R2** (one system component in MVP; decision D4) |
| 7 | Test data | Data-driven testing / parameterisation | None in the portal; Stepwise has utility args only | Variables (MVP), datasets (R2) | **MVP** / **R2** |
| 8 | Assertions | Not detailed publicly | 3 assert actions in the vocabulary (`automation/executable_step.py:20-23`); Stepwise has 23 local assertions | Extend vocabulary: url, row, enabled, count, toast | **MVP** |
| 9 | Test suites | Smart regression suite recommendations | `automation_suites` over `executable_test_definitions` only (`core/database.py:349-366`) | Suites over flow versions | **MVP** (sequential) |
| 10 | Execution management | Scheduler, agent, Jenkins add-on (distributed deployment doc) | In-process `BackgroundTasks`; in-memory `JOB_STORE` (`app.py:191`); suite run/operations routes exist | Queue, worker, cancel, live progress | **MVP** |
| 11 | Parallel execution | Hosted multi-browser parallel execution | None | Worker concurrency + remote workers | **R2** |
| 12 | Failure analysis | Not detailed publicly | Classification by message substring: TIMING/LOCATOR/etc. (`automation/runner.py:29-32`) | Business-language causes, expected vs actual, evidence | **MVP** (basic) / **R3** (AI root cause) |
| 13 | Self-healing | Self-healing scripts; fixes propagated to all impacted tests automatically | None in the portal (adapter explicitly "no self-healing"); Stepwise has fingerprint healing (local) | Repair *suggestions* with approval; propagation through the object repository | **R2** |
| 14 | Reporting | Quality lifecycle reporting; impact analysis reports | Execution runs/steps tables; release evidence pack (`core/release_evidence_pack.py`) | Execution reports, trends, flaky, coverage | **MVP** (run report) / **R2** (analytics) |
| 15 | Enterprise deployment | Cloud + on-prem execution engine (agent); CI add-ons | Single-host FastAPI; webhook HMAC sources for inbound results (`core/database.py:954`) | Customer agent, CI trigger API | **R2** |
| 16 | Prebuilt Oracle test library | 7,000+ prebuilt Oracle Fusion tests | OTM scenario library (governed, OTM-only) → flow generation (`app.py:7393`) | Starter flows | **R2** (starter) / **—** (7k parity) |
| 17 | Impact analysis → regression | Impact Analysis Agent: release notes → impacted configs → targeted suites | **Exists**: release diff, impact analyzer, regression predictor, hash-bound suite lineage (`core/regression_suite_lineage.py:128,191`) | Point it at recorded flow versions | **R2** (differentiator) |
| 18 | Test discovery / process mining | Process-mining-based test discovery | Knowledge graph of business processes and test cases (`kg_entities`) | Recording-derived process tagging | **R3** |
| 19 | Config drift / environment comparison | Config drift detection across DEV/TEST/PROD | Config platform, Fusion connections (`core/config_platform/`, `core/fusion_environment.py`) | Out of Studio scope | **—** (exists elsewhere) |
| 20 | Training docs from tests | Auto-generated role-based training guides | None | Not core | **—** |

## Where QAVA can genuinely differentiate

These are claims QAVA *could* make once built. None are true today.

1. **Release-impact → recorded-test regression, with an auditable chain.**
   - QAVA already has hash-bound, immutable approval lineage from an impact job to a suite (`impact_regression_suite_lineage`, append-only triggers at `core/database.py:389-420`).
   - Extending that lineage to recorded flow versions gives a chain an auditor can follow: release note → impacted configuration → regression suite → run evidence. All of it is project-isolated.
2. **Governed automation.**
   - The DRAFT → IN_REVIEW → APPROVED → ACTIVE lifecycle with frozen versions (`core/automation_flow_engine.py:51-75`) and append-only locator history is stronger change control than a typical recorder's "save".
   - That matters for SOX-regulated Fusion customers.
3. **FDD and test-design-to-automation.**
   - QAVA generates FDDs and test cases already.
   - Mapping those manual steps to recorded steps (with "not yet automated" honesty) closes a loop competitors start from scratch.
4. **Fusion-aware semantic steps.**
   - Row-anchored table actions, LOV actions and region-scoped labels produce steps that read like business instructions, and they survive ADF re-renders.
5. **Strict tenant isolation as a selling point.**
   - G1-1's owner/member-only visibility, plus customer-held secrets on agents.

## Where QAVA should *not* compete (now)

- **Prebuilt library size.** A thin library is worse than none.
- **Breadth across apps** (Workday, SAP, Salesforce, mobile). The architecture keeps the adapter boundary (`automation/adapter_base.py`) so this stays possible later.
- **Training and documentation generation.**
