# 09 — As-Built Capability Matrix

> Written 2026-11-07, on `develop` after the Phase 1/Phase 2 + Enterprise UI/UX Polish commits
> (`d8e408f`, `35768d7`/`5595632`, `7934b3d`) and after WS4's test-coverage pass (this session).
> This is the as-built counterpart to `02-competitive-matrix.md`, which was written *before* any
> product code existed (verified at pre-build commit `37021bf`) — read that doc for the original
> MVP/R2/R3 classification; this one states only what is real and verified today.

| # | Capability | `02`'s classification | Built? | Evidence |
|---|---|---|---|---|
| 1 | No-code test authoring | MVP | **Yes** | Flow Builder (`static/pages/studio.js` `fb*`): canvas (React Flow), step list, technical (JSON) views; full step-kind vocabulary in `core/automation_studio/model.py` `ACTIONS` (fill/select/click/hover/assert_*/etc.) |
| 2 | Browser recording | MVP | **Yes** | QAVA Recorder (MV3 extension) feeds a normalizer producing canonical `qava.flow/1`; Studio's Record & Create area shows a live, editable preview |
| 3 | Playback | MVP | **Yes** | One engine + `PlaywrightDriver` (`core/automation_studio/playwright_driver.py`), real Chromium/WebKit/installed-browser runs, no mock adapter in this path |
| 4 | Visual step editor | MVP | **Yes** | Flow Builder's 3-tab + persistent inspector (`static/pages/studio.js:851-1159`) |
| 5 | Object repository | MVP (basic)/R2 (advanced) | **Basic done** | "Save to Object Repository" promotes a step's locator; dedupes identical objects server-side; versions + fragility scoring exist |
| 6 | Reusable components | R2 | **Yes** | Extract-component route (`routes.py:817-842`), `component` node type consumed by `engine.py:_run_component`; tested this session |
| 7 | Test data | MVP/R2 | **Yes** | Datasets (CRUD + CSV import, `routes.py:1021-1062`), secrets, `generated`/`variable` value kinds; tested this session |
| 8 | Assertions | MVP | **Extended** | `assert_visible/text/value/variable/hidden/enabled/url/count` — the full extended vocabulary `02` called for, all tested this session (engine-level) |
| 9 | Test suites | MVP | **Yes** | Studio's own suite model + schedules (`service.py`), AI regression-pack recommendation (`agents.regression_selection`) |
| 10 | Execution management | MVP | **Yes** | Background worker (`worker.py`), re-run (`routes.py:1234-1249`), live run progress in Execution Centre |
| 11 | Parallel execution | R2 | **Partial** | Worker concurrency exists (`concurrency 2` observed in `studio_worker.log`); multi-remote-worker scaling not separately verified |
| 12 | Failure analysis | MVP (basic)/R3 (AI) | **Basic done** | `PlaywrightDriver._goto()` classifies `CONNECTION` vs. sign-in vs. assertion failures; RCA category surfaced in run detail. AI root-cause is not built. |
| 13 | Self-healing | R2 | **Not built** | No self-healing/auto-repair exists; Object Repository's fragility scoring is a precursor signal only |
| 14 | Reporting | MVP (run)/R2 (analytics) | **Run report done** | Execution Centre run/step detail, evidence gallery; Reports & Analytics dashboard with day-range filter. Trend/flaky analytics beyond this are shallow. |
| 15 | Enterprise deployment | R2 | **Yes** | Customer-hosted execution agent (`agent_cli.py`) — see `13-agent-guide.md` |
| 16 | Prebuilt Oracle test library | R2 (starter)/— (7k parity) | **Starter only** | OTM scenario library → flow generation exists but only reachable via the legacy, sidebar-orphaned `flow-builder.js` (a confirmed navigation gap — see `docs/architecture/navigation/`) |
| 17 | Impact analysis → regression | R2 (differentiator) | **Yes, pre-existing** | Unrelated to Studio's own build — this was already real per `02` and remains the strongest differentiator |
| 18 | Test discovery / process mining | R3 | **Partial** | Studio's own "Test Discovery" area exists (process cards, generate-flow hand-off) but is disconnected from the OTM/taxonomy pipeline — see navigation blueprint Journey 1 |
| 19 | Config drift / environment comparison | — (exists elsewhere) | n/a | Unchanged, out of Studio's scope |
| 20 | Training docs from tests | — | **Yes, informal** | Studio's hidden "Training Guide" pseudo-area exists per-test, though it mis-highlights the rail (a minor, documented navigation bug) |

## What shipped beyond `02`'s original scope

- Environment lifecycle (activate/deactivate, dependency-blocked delete, connection classification)
  and runner/agent health self-tests (`PlaywrightDriver.browser_self_test()`) — not in the original
  20-item matrix, added because real execution needed real environment management.
- Project-membership-gated member add/remove inside Studio's own governance screen (delegates to the
  portal-wide mechanism — tested this session).
- Evidence retention purge (`STUDIO_EVIDENCE_RETENTION_DAYS`) — an operational necessity once real
  screenshot evidence started accumulating.

## What is confirmed still missing or broken (not sugar-coated)

- Self-healing (item 13) — not built at all.
- AI root-cause analysis (item 12) — not built.
- The prebuilt-library and process-mining capabilities (16, 18) exist as backend data but are not
  reachable through Automation Studio's own navigation — they sit behind the legacy, orphaned
  `flow-builder.js` instead (see the navigation blueprint for the specific fix proposed).
- No live Oracle Fusion DEV/TEST pod has ever been connected — every execution claim above is
  verified against the local fixture app only (see `11-fusion-guide.md`).
- Firefox cannot run on this workstation (OS policy, unrelated to the product).
