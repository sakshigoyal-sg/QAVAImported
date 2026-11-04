# Automation Studio — completion mandate progress record

Baseline: branch `feature/automation-studio`, commit `e85bae2` (same commit as `origin/develop` and
`origin/develop-demo-reconcile`). Working tree clean at start. No commit/push authorised.

| WS | Title | Status |
|----|-------|--------|
| 1 | Studio UI and functional validation | **done** |
| 2 | QAVA Recorder extension | **done** |
| 3 | Customer-hosted execution agent | in progress |
| 4 | Browser compat, security tests, legacy migration | not started |
| 5 | Documentation | not started |
| 6 | Final validation and report | not started |

## WS1 — done
- All 13 areas walked in a real browser; no script errors.
- New `tests/test_automation_studio_ui.py` (3 tests, real Chromium through the SPA):
  - full authoring journey: environment, data set, secret, object, Flow Builder drag and drop / decision / loop / reorder / save / reopen / versions / approve, run, suite, reports, governance, 375 px;
  - permissions (analyst, viewer, non-member org admin);
  - error states.
- Defects fixed:
  - horizontal page scroll at 375 px on Data, Environments, Governance, Reports and others (bare `1fr` grid tracks, unwrapped wide tables);
  - Flow Builder canvas squeezed on 1440 px, so decision branches were clipped (now slimmer side panels plus a container query that stacks branches);
  - the "Changes business data" checkbox wrapped (`label.st-row` no-wrap).
- Screenshots: `docs/architecture/automation-studio/screenshots/` (26).

## WS2 — done
- `extension/qava-recorder/` (MV3):
  - side panel, optional host permissions, memory-only session token;
  - capture with redaction at source, Add check picker and highlight;
  - IndexedDB outbox, serialized sequence numbers;
  - step editing (description, action, value, match, mutating, locators, reorder, remove);
  - pause/resume, stop & save. No playback.
- Server:
  - recording-time step ids `r<seq>`;
  - session edits (`edits_json`, `paused` columns, additive migration);
  - token endpoints `GET /api/studio/recorder/steps`, `PUT /edits`, `POST /pause`, `POST /finish`;
  - name-based secret redaction on ingest;
  - author permission rechecked on every recorder call.
- Bug found by tests and fixed: the order merge read the list while it was being sorted.
- Bug found by tests and fixed: the panel redrew every poll under the pointer.
- `tests/test_automation_studio_recorder.py` (5 tests) includes a real-extension e2e: record → edit in panel → save → run PASSED.

## Tests executed (this mandate)
- `test_automation_studio_ui.py` 3/3, `test_automation_studio_recorder.py` 5/5.
- `test_automation_studio_engine.py` + `test_automation_studio_e2e.py` 25/25 (re-run after recorder changes).

## Known blockers
- No live Oracle Fusion DEV/TEST pod: all execution is against the local fixture app.
- Branded Chrome/Edge no longer accept `--load-extension`, so the automated extension test uses Playwright Chromium; Edge/Chrome install is manual or by policy.

## Files changed in this mandate
- `static/studio.css`, `static/pages/studio.js`, `static/index.html` (cache version)
- `core/automation_studio/normalizer.py`, `store.py`, `routes.py`
- new: `extension/qava-recorder/*`, `tests/test_automation_studio_ui.py`, `tests/test_automation_studio_recorder.py`,
  `docs/architecture/automation-studio/PROGRESS.md`, `docs/architecture/automation-studio/screenshots/*`

## Continuation
- Demo server: `scratchpad/run_studio_demo.py` (isolated temp DB, QAVA on :8010, fixture on :8766, embedded worker).
- Seed the demo with `scratchpad/seed_demo.py`.
- Screenshots: `scratchpad/shots.py <outdir>`.
- Next action: WS3, `core/automation_studio/agent_cli.py`.
