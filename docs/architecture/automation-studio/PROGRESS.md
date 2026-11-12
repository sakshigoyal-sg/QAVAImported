# Automation Studio — progress record

Two briefs are tracked here: the **Completion Mandate** (six workstreams) and the later
**Enterprise UI/UX Polish** brief.

Branch `feature/automation-studio`. Pushed so far:

- `e85bae2`: core.
- `25f6c81`: WS1–WS3 and part of WS4.

`develop` has since received `316cc4b` and `7c3f0dc` from another workstream. Nothing after
`7c3f0dc` is committed. Every commit or push needs explicit approval.

## Completion Mandate

| WS | Title | Status |
|----|-------|--------|
| 1 | Studio UI and functional validation | **done** (in 25f6c81) |
| 2 | QAVA Recorder extension | **done** (in 25f6c81) |
| 3 | Customer-hosted execution agent | **done** (in 25f6c81) |
| 4 | Browser compat, security tests, legacy migration | **done** (2026-11-07): see `12-test-report.md` |
| 5 | Documentation (09 capability matrix, 10 Opkey mapping, 11 Fusion guide, 12 test report, 13 agent guide) | **done** (2026-11-07) |
| 6 | Final validation and report | **done** (2026-11-07): `15-ws6-final-report.md` |

> Updated 2026-11-12. The two lists below ("WS4, done" / "WS4, remaining") are the record of where
> WS4 stood mid-mandate and are kept for history. Everything under "WS4, remaining" was finished in
> the closing session; the as-built account is `15-ws6-final-report.md` and `12-test-report.md`.

**WS4, done:**

- Browser runs:
  - Chromium, WebKit, installed Edge and installed Chrome pass.
  - Firefox is blocked by the workstation OS (`spawn EPERM`). It is reported, not worked around.
- Legacy-path revocation tests.
- Cross-project isolation and post-revocation tests.
- Foreign-reference refusal.
- Legacy importer (`migration.py`) with its tests.

**WS4, remaining:**

- Functional tests still missing:
  - CSV import, parameterise, variants, extract-component;
  - schedules firing, regression-pack creation;
  - retention purge, members add and remove;
  - re-run;
  - AI discovery with a mocked model;
  - hover, URL / count / hidden / enabled checks, variables, generated values, times-loop.
- Full-suite regression run, done cleanly. The first attempt ran from 21:35 into the next morning with stale code, and was stopped. See "Data incident" below.

## Enterprise UI/UX Polish

**Status: implemented and validated.** Report:
[`14-ui-ux-polish-report.md`](14-ui-ux-polish-report.md).

| Step | Status |
|---|---|
| 1 Inspect, list gaps | done |
| 2 Design system (`static/studio.css`, Studio-scoped tokens) | done |
| 3 Shell: grouped and collapsible rail, compact header, project sync, user menu, badges | done |
| 4 All 13 screens and Flow Builder | done |
| 5 Cross-screen journeys (empty-state actions, alerts that lead somewhere, Record → Builder → Run) | done |
| 6 Responsive and functional validation | done (see report) |
| 7 Screenshots and report | done: `screenshots/ui-polish/{before,after}/` |

## Data incident (2026-11-05), resolved

My full-suite run started on 11-04 at 21:35. It still had the **old** version of
`tests/test_impact_job_authorization.py` and `tests/test_impact_scope_provenance.py` loaded.
The fix for those two tests arrived in `316cc4b` while the run was still going.

At 10:42 on 11-05 those old tests wrote 16 stub `kb_*_All_26C.json` files into the real
`knowledge_base/impact_analysis/` and rewrote `data/project_presentation/1.json`.

Resolution:

1. The stale run was stopped.
2. All 16 files were verified as test stubs and moved, not deleted, to the session scratchpad (`leaked_kb_quarantine/`).
3. `1.json` was restored from git. The tree is clean.
4. The demo server script now disables the copilot ingestion scheduler, so a long-running demo cannot write to the real `chroma_db/` or `knowledge_base/`.

## Fix (2026-11-06): modules failing with "Input should be a valid integer"

**Symptom.** Test Repository, Components, Object Repository, Test Data, Test Suites, Execution Centre
and Reports & Analytics all showed "Input should be a valid integer, unable to parse string as an
integer".

**Root cause.** It is one shared front-end defect in `static/pages/studio.js`:

- Every Studio API path is built by `_stBase()` as `/api/studio/projects/${st.pid}`, and the server types `project_id` as `int`.
- `stInit` draws the rail before it loads the project list.
- `stInit` then returned early, leaving `st.pid` as `null`, when:
  - the list was empty, for example an account that is neither owner nor member since project-membership enforcement (Step 3); or
  - the list failed to load.
- A rail click in that state, or during a slow load, sent `/api/studio/projects/null/...`. FastAPI answers that with exactly this 422 (`int_parsing`, `loc: ["path","project_id"]`).
- Reproduced in the browser:
  - An empty project list gave `422 /api/studio/projects/null/tests` and `/null/runs`.
  - A 2.5 s project-list load followed by a click gave `422 /null/objects`.
- With a numeric id, all the routes return 200. Routing was also checked: each path matches its own Studio route first.

**Fix, in the shared layer only. No backend, API or permission change.**

- `stValidPid()` accepts only a positive integer.
- `_stBase()` refuses to build a URL without one.
- `stInit`:
  - records `st.status`;
  - normalises project ids to numbers;
  - on an empty or failed list, clears any project id left from an earlier account (`stNoProject`).
- `stGo`:
  - shows the loading skeleton while the list is loading;
  - shows "No projects yet" or "Could not load / Try again" when there is no project;
  - never calls the API without a project.
- A module clicked mid-load opens once the list arrives.
- `stLoadEnvs`, `stRunnerStatus` and `stSetProject` skip or ignore invalid ids.
- The `studio.js` cache version in `index.html` was bumped.

**Tests.** `tests/test_automation_studio_ui.py::test_permissions_hide_and_refuse_privileged_controls` now
checks two cases:

- **Non-member account:** clicks nine modules, then asserts that "No projects yet" stays on screen and that no `/api/studio/projects/` request is sent.
- **Click during a slow project-list load:** opens Execution Centre with no 4xx response.

## Phase 1 (2026-11-06): environment management and Playwright runner

I reused rather than duplicated: the environment store and encrypted password, the one engine and
`PlaywrightDriver`, `worker.py` and `agent_cli.py`, the step model, evidence, and the Execution Centre.

### Environments

- **Activate/deactivate:**
  - New `enabled` column (additive migration) and `PUT /environments/{id}/state`.
  - Run preflight, recording start and run claim (QAVA runner and agent) all refuse a deactivated environment.
- **Removal:**
  - `DELETE` returns 409, naming what blocks it: queued or running runs, suites, enabled schedules, open recordings, assigned agents.
  - `GET /environments/{id}/dependencies` returns the same list.
- **Read:** `GET /environments/{id}`.
- **Connection check:** it reports a `category` and `reason`:
  - connection failures are classified from the exception chain (Windows' "All connection attempts failed" hides the cause);
  - it detects sign-in: 401/403 → `required`, a password field → `form`;
  - it follows redirects only to approved HTTPS hosts.
- **Authentication** stays the sign-in check, which is a real browser run.

### Runner health

- `playwright_driver.browser_self_test()` launches the browser, renders a page, runs script in it, closes it, and reports the installed engines.
- **QAVA runner** (`worker.run_forever`):
  - runs the self-test at start, on request (`POST /workers/{id}/health-check`), and every 60 s while failing;
  - claims nothing while its self-test fails;
  - reports STOPPED on exit.
- **Customer agent** (`agent_cli`): does the same and reports `capabilities.health`. The server refuses work to an agent whose self-test failed.
- **States:** `routes.runner_state()` gives STARTING, ONLINE, BUSY, OFFLINE and ERROR.
  - It is used by the header pulse, overview, run list and Environments.
  - A runner is ONLINE only after its own self-test passed.
  - **Fixed:** the runner used to read "online" as soon as it registered.
- The installed-browser list now comes from the self-test (it was hard-coded).
- There is an attention item for a runner in ERROR.

### Run diagnostics

`PlaywrightDriver._goto()` turns `net::ERR_*` into BLOCKED "Connection problem: …" (RCA category `CONNECTION`), kept apart from sign-in problems.

### UI (Environments)

- active/deactivated chip and Activate/Deactivate;
- "Check connection" with the reason, timing and sign-in hint;
- Remove shows the blocking reason;
- runner table with State and "Browser check" result, and a "Check browser" button that refreshes until the runner reports;
- deactivated environments are left out of the run, suite, schedule and record pickers.

### Tests

`tests/test_automation_studio_env_runner.py`:

- environment lifecycle and dependencies;
- connection classification (REFUSED, DNS, 401, 500, form);
- real-Chromium runner online → on-request re-check → end-to-end run (sign-in, navigate, wait, fill, select, click, verify visible, verify text, screenshot) PASSED with JPEG evidence, Execution Centre row and report;
- a wrong expectation FAILS with the rest NOT_RUN;
- an unreachable app is BLOCKED as CONNECTION;
- a runner in ERROR claims nothing and recovers;
- an agent with a failed self-test is refused work.

## Phase 2 (2026-11-06): Record & Create, Test Repository, Flow Builder

### Reused

These were already built and tested, so I left them alone:

- the QAVA Recorder (MV3 extension) and the recorder token API;
- the normalizer: canonical `qava.flow/1`, the Fusion list-of-values fold, passwords stored as secret references, and objects created on save;
- the extension's edit model;
- versions and compare;
- duplicate, extract-component and parameterise;
- the React Flow canvas with its palette, inspector, stages, decisions, loops, try blocks, components, data sets, variables and parameters;
- validation, undo/redo, save and reopen;
- the Object Repository with versions and fragility scoring;
- one engine and driver, plus evidence and the Execution Centre.

### Added

**Studio-side recording preview edits**

- `PUT /recorder/sessions/{id}/edits` uses the extension's edit document.
- The Record & Create live view shows ↑ ↓ ✎ ✕ on each captured step.
- The ✎ dialog edits the description, the value or expected value, the match mode and the changes-data flag. A secret field cannot get a typed value.

**Unidentified and weak elements**

- Elements are flagged in the preview as "not identified" or "weak locator", with a warning naming the step.
- Nothing is guessed at run time: a locator that matches nothing FAILS the step as NOT_FOUND, and the rest of the run is NOT_RUN.

**Repository**

- sorting (UI select and the `sort` / `order` parameters);
- guarded soft delete (`deleted_at`). A test with history, an approval or dependants returns 409, and the user is told to retire it instead;
- the test detail lists the suites it belongs to, its recent runs and any delete blockers. The Flow Builder's test overview shows the suites and recent runs, with links to each run;
- More… › Delete in the Flow Builder.

**Object Repository**

- "Save to Object Repository" on a step's inline locators replaces them with an `object_id`.
- `POST /objects` reuses an identical stored object instead of duplicating it.

### Tests

`tests/test_automation_studio_authoring.py` covers:

- **The full journey:**
  - real extension recording in the fixture app (sign in, navigator, list-of-values supplier, amount, business unit, Submit, OK);
  - the Studio preview: remove OK, reorder down and back up, describe Submit as changing data;
  - Stop & save, then repository search and sort, then open in the Flow Builder;
  - add Verify text and promote its locator to an object;
  - save v2, reopen, then ▶ Run on the Playwright runtime;
  - a PASSED run with the check's actual value, JPEG evidence, and the Execution Centre page showing steps and screenshots;
  - the repository showing the run and refusing deletion.
- versions, sort, folders and duplicate; delete blocked by run, suite, approval and system component; the delete permission roles (viewer 403, other project 404, analyst allowed); history kept and keys never reused;
- preview edits, an unidentified element, bad edits, the author requirement, and a closed session;
- an invalid repository locator (FAILED NOT_FOUND, rest NOT_RUN), and a wrong expectation (FAILED with the real actual value, screenshot kept, the data-changing Submit run once).

## Phase 3: test intelligence (2026-11-10)

New module `core/automation_studio/intelligence.py` extends `discovery.py` and `agents.py`; there is no second pipeline. Routes are listed in `docs/architecture/api-routes.md` (Phase 3).

**Tables:**
- new: `studio_discoveries`, `studio_requirements`, `studio_test_designs`, `studio_trace_links`;
- new columns on `studio_processes`: `module`, `functional_area`, `discovery_id`, `flow_json`, `meta_json`.

**Capabilities:**
1. **AI Test Discovery.** Documents produce modules (Oracle Fusion module terms), Oracle process areas (`data/oracle_taxonomy.json`, read-only, classification only), requirements and business rules, roles, integrations (with missing details), reports, extensions, dependencies and unclear or missing items.
   - Every item cites its source line.
   - Re-runs add no duplicates.
   - Rule and question sections are no longer read as processes.
2. **Process Flow Generation.** Each process gets an editable business flow: decisions with alternate paths, exception paths, gaps the source leaves undescribed, and inputs, outputs and validations.
   - Edits are versioned.
   - "Send to Flow Builder" uses the edited flow, and decisions keep a record placeholder.
3. **Test Case Generation.** Built from an approved process and its rules: end to end (tagged regression), alternate, negative, exception, boundary and requirement-level cases.
   - Expected results are quoted from the source or listed as missing.
   - Duplicates and overlaps are flagged.
   - Cases are reviewed, edited and approved, then saved as DRAFT tests with placeholders and requirement links.
4. **Coverage.** Computed from stored links only (covered, partial, planned, not covered), by module and by process, plus processes without tests and duplicate coverage. Links survive new test versions.
5. **Regression selection.** Works from change text or a release document, through requirements, processes, modules, objects and components, and gives reasons. The reviewer selects the suite; nothing is run.
6. **Failure analysis.** Uses the run's recorded evidence, is classified, and is always marked as not confirmed. Optional AI hypotheses must cite evidence ids.
7. **Self-healing review.** Each suggestion has an explanation, a health comparison and the affected tests.
   - Explicit confirmation is required when approved tests are affected.
   - It counts as verified only by a later run.

**AI provider:** the existing `tool_llm` providers. With none configured, the UI and API say so; discovery falls back to rules and labels it.

**Tests:** `tests/test_automation_studio_intelligence.py` (7 tests: API workflow, regression, real failed-run analysis, healing confirm and verify, AI quote and evidence checks plus unavailability, isolation and permissions, and the UI in a real browser).

**Limits:**
- Rule-based extraction depends on document structure: headings, numbered or bulleted steps, and modal wording.
- AI paths were tested only with a scripted stand-in, not against a live provider.
- No validation against real Oracle Fusion documents or a pod.

## Known blockers

- No live Oracle Fusion DEV/TEST pod: all execution is against the local fixture app.
- Branded Chrome and Edge refuse `--load-extension`, so the automated extension test uses Playwright Chromium.
- Firefox cannot start on this workstation (OS policy).

## Continuation

- **Demo server:** `scratchpad/run_studio_demo.py`. It uses an isolated temp DB, QAVA on :8010, the fixture app on :8766, the embedded worker, and has the ingestion scheduler disabled.
- **Screenshot scripts:**
  - `scratchpad/shots.py <outdir>`: every screen.
  - `scratchpad/shot_states.py <outdir>`: key interaction states.
  - `scratchpad/shot1.py <area> <png> [width] [arg]`: one screen.
- **Next action (updated 2026-11-12):** the Completion Mandate is closed. WS4, WS5 and WS6 are
  finished (`15-ws6-final-report.md`); the four items that used to be listed here are done. What is
  open now:
  1. **A live Oracle Fusion DEV/TEST pod.** Every execution result so far is against the local
     fixture application; nothing is verified against Fusion until a pod is connected
     (see "Known blockers" and `11-fusion-guide.md`).
  2. **Legacy consolidation follow-through** (navigation roadmap Stage C,
     `../navigation/09-implementation-status.md`): the earlier Flow Builder page and the earlier
     suite-run pipeline are redirected or demoted to labelled fallbacks, not deleted. Deleting
     `static/pages/flow-builder.js` and removing the earlier suite run needs (a) the Scenario
     library hand-off in Test Discovery validated against a project with the governed OTM library
     registered, (b) an observation window with no regression reports, and (c) a decision on
     migrating existing earlier-pipeline suites into the Studio.
  3. **Recorder extension follow-ups** that live outside `static/` (for example showing the
     server's "Too many pairing attempts" 429 text in the extension's own pairing screen).
