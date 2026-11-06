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
| 4 | Browser compat, security tests, legacy migration | **mostly done**: see below |
| 5 | Documentation (09 capability matrix, 10 Opkey mapping, 11 Fusion guide, 12 test report, 13 agent guide) | not started |
| 6 | Final validation and report | not started |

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
- **Next action:**
  1. Finish the remaining WS4 tests.
  2. Run the full suite again, without leaving it running overnight.
  3. WS5 docs 09–13.
  4. WS6 report.
