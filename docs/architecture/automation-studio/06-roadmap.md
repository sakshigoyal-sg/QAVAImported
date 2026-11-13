# 06 — Implementation Roadmap

Estimates are in engineer-weeks (ew) for one experienced full-stack engineer working with Claude Code. They assume a Fusion DEV/TEST pod is available from Stage 3 onward (decision D7). They are planning estimates, not commitments.

All work happens on the approved feature branch (proposed: `feature/automation-studio`, off `develop`). Nothing is committed or merged without your approval.

## Release 1 — Marketable MVP (≈ 15–18 ew)

Stages are ordered by dependency. Each stage ends with a demo and a report of the files changed and the tests run.

### Stage 1 — Foundations and honesty fixes (1.5 ew)
- Fix G1–G3 and G5–G6 ([05](05-gap-analysis.md) §3): verdict rules (INCONCLUSIVE / NOT_RUN / BLOCKED / CANCELLED / simulated), worker-side scope revalidation, a comment fix, and the credential_ref resolver.
- `qava.step/1` schema + validator in `automation/executable_step.py`. The legacy shape stays valid.
- New tables via `init_db()`, with guarded ALTERs: `recorder_sessions`, `recorder_events`, `execution_queue`, `test_variables`, `test_variable_env_values`, `automation_flow_test_case_links`, plus the added columns.
- New `AuditEvent`s and the `RECORD_AUTOMATION` permission. Decision D6 is applied.

**Acceptance:**
- A zero-assertion run is INCONCLUSIVE.
- A failure at step 3 of 6 yields 3 NOT_RUN rows.
- Revoking membership mid-suite blocks the remaining tests, and the block is audited.
- Every legacy route test still passes.

### Stage 2 — Recorder receiver and QAVA Recorder extension (4 ew)
- Port `contracts`, `locators`, `normalizer` and `security` into `core/automation_studio/`.
- Recorder routes: sessions, claim, context, events (idempotent by sequence), finish → a DRAFT version plus objects in one transaction.
- `extension/qava-recorder/`, from Stepwise:
  - scoped permissions and dynamic content scripts
  - single-writer session and IndexedDB outbox
  - redaction at capture
  - the locator rework, popups, SPA navigation and the LOV fold
  - the re-skinned side panel
  - the verification picker
  - "Check steps"
- Fix G7–G8.

**Acceptance:**
- Recording on an unapproved host captures nothing.
- A password typed during recording does not appear in any request payload, IndexedDB entry, DB row or log. Proven by a test that greps for a canary value.
- Killing the network mid-recording and restoring it produces an identical draft, with no duplicates.
- Another project's member gets 404 on every session route.

### Stage 3 — Runtime and worker (3 ew)
- `automation/qava_playwright_adapter.py`, ported from Studio's driver: candidate resolution, actionability retry, host routing, fresh context, the login component, the Fusion idle wait, masking, evidence.
- `automation/worker.py`: claim, lease, heartbeat, cancel. `requirements-worker.txt`.
- The flow execution engine routes `qava.step/1` versions to the queue.

**Acceptance:**
- In the local fixture suite (see Testing), a recorded fixture flow replays in a fresh context.
- An ambiguous locator fails with a clear message and is never `.first()`.
- A mutating step is never re-executed on retry.
- Masked fields are blacked out in the screenshots.
- A server restart during a run leaves the run BLOCKED ("Runner stopped"), not hung.

### Stage 4 — Automation Studio UI (5–6 ew)
- The sidebar group and context bar; Overview, Tests, Record, Test Editor, Execution Centre, Objects (basic), Test Data (variables and environment values), Suites (sequential), Settings (environment recorder hosts, masking rules, retention, paired devices).
- Loading, empty and error states on every screen. No placeholders.
- Retire the Flow Builder and Automation Operations nav entries (redirect to the Studio). Update `tests/test_ux1_assurance_shell.py` deliberately.

**Acceptance:** the journey in [03](03-product-blueprint.md) §4 "Functional tester" works end to end against the fixture app, with no console errors, and every metric tile traces to a query.

### Stage 5 — Fusion reliability gate (2–3 ew, needs a pod)
**The reliability pack:** six real flows on a DEV/TEST pod. Each is recorded by a functional consultant, not an engineer.

1. P2P: create and submit a requisition, verify confirmation.
2. P2P: create a supplier invoice (Payables), validate it, verify its status.
3. O2C: create a sales order (single user), verify the order number.
4. R2R: create and post a journal entry, verify its status.
5. HCM: hire an employee (Quick Action), verify the person exists.
6. Projects or Inventory: create a project, or a misc. receipt, and verify it.

The pack runs 20 times per flow. Every failure is triaged into **product bug**, **Fusion-component gap** (then add a named-component strategy, following the Studio precedent) or **environment**.

**Gate G2 (the panel's C2):**
- ≥ 95% pass over 20 runs per flow, after fixes.
- Zero false passes, verified by deliberately breaking one expected value per flow.

Only after G2 may any document, demo script or marketing material say "works with Oracle Fusion"; the claim is then scoped to the flows tested.

### Stage 6 — Hardening and release (1 ew)
- Retention purge job, evidence-pack download, audit review, and a permission matrix test across owner / member / same-org non-member / other org / super_admin.
- Extension packaging for Chrome and Edge, with an enterprise-policy install guide.
- CLAUDE.md, `project-structure.md`, ADRs in `docs/DECISIONS.md`, and `api-routes.md` updated (Definition of Done).

**R1 exit criterion:** the product success criterion ([00](00-README.md)), demonstrated live on a real pod. A recording of the demo is kept as evidence.

## Release 2 — Competitive automation platform (≈ 14–18 ew)

Ordered by commercial value.

| Order | Capability | Depends on | Est. |
|---|---|---|---|
| 1 | Locator repair suggestions (fingerprint + Studio healing), approval → new locator version, "used by" re-run | R1 | 2 ew |
| 2 | User-defined reusable components (versioned, parameterised, dependency view, impact on change) | R1 | 3 ew |
| 3 | Impact-driven regression over recorded flows (extend lineage + predictor) | 2, KG process links | 2 ew |
| 4 | Datasets and data-driven iterations, synthetic data generators | R1 Test Data | 2 ew |
| 5 | Remote runners: cloud worker container + customer agent (HMAC), per-project concurrency, parallel suites | R1 worker | 3 ew |
| 6 | Scheduling + CI trigger API (signed token) + Jenkins/Azure DevOps examples | 5 | 1 ew |
| 7 | Reports: trends, flaky detection (pass/fail flip-rate), module coverage, maintenance queue, duration | R1 data | 2 ew |
| 8 | Execution cycles, outbound defects (Jira plugin), version compare in the editor | R1 | 2 ew |
| 9 | Starter flows (the reliability-pack flows as templates), R2 action set (upload, DnD, multi-select, ESS wait) | 2 | 1–2 ew |

## Release 3 — AI-led Fusion automation

- FDD and manual test case → automation candidates: AI proposes `qava.step/1` drafts from QAVA's generated test cases and the Nav Resolver's verified paths (`core/nav_resolver.py`). A human records or confirms each step. A candidate is never marked automated.
- AI failure root cause: classifies a failure from the screenshot, DOM diff and step history, then proposes a repair for approval.
- Fusion business-process libraries per module, built from confirmed recordings, never from LLM knowledge (Knowledge Layer rule 3).
- Release-intelligence integration: per-quarter "certification run" packs.

## Testing strategy

- **Isolation:** every new test uses the existing tmp-DB fixtures pattern (monkeypatch `core.database.DB_PATH` to `tmp_path`, force IDENTITY to SQLite; see `tests/test_project_isolation.py`). Nothing writes to `data/portal.db`, `knowledge_base/` or the real KG. Evidence goes to `tmp_path`.
- **Fixture Fusion-like app:** a small static HTML app under `tests/fixtures/fusion_like/`. It reproduces the patterns named in the brief: ADF-style colon ids, an `oj-` style combobox with an async option list, a virtualised table, a dialog, a toast, an iframe and a popup window. It is served by a local `http.server` in tests. This lets the recorder, normalizer and runtime be tested deterministically without a pod. It is **not** evidence of Fusion compatibility; only Stage 5 is.
- **Extension tests:** Playwright launches Chromium with the unpacked extension (`--load-extension`) against the fixture app: record, then check the events received by a tmp-DB portal.
- **Security tests:**
  - the canary-secret grep (Stage 2)
  - the permission matrix (Stage 6)
  - token replay and expiry
  - cross-project event injection
  - the host allowlist
- **Live tests** under `tests/live/`, self-skipping without pod environment variables (existing convention).
- **Gate:** targeted tests per change. The full `./dev/verify.py` runs before any merge to `main` (CLAUDE.md).
