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
