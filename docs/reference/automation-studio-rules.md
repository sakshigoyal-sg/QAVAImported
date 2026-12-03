<!-- Moved verbatim from CLAUDE.md on 2026-12-01 (context diet). Paths in this file are repo-root-relative. -->


## Automation Studio: unified UI + API + multi-window model (2026-11-15)

One model (`qava.flow/1`, additive), one engine, one variable scope for browser, window, API and
wait steps. As-built record, limits and what is not verified:
[`docs/architecture/automation-studio/20-unified-automation-as-built.md`](docs/architecture/automation-studio/20-unified-automation-as-built.md)
(design docs 16–19 beside it, ADR-092..094). Rules to keep:

- **A new step type goes in `core/automation_studio/model.py::ACTIONS`**, never in a second model.
  Actions run by the engine itself are in `ENGINE_ACTIONS`; everything else goes to the `Driver`.
  A definition using the additions needs `required_capability() == 2`; an older customer agent is
  refused before the run starts.
- **API steps run in the engine** (`api_step.ApiExecutor`), not in the browser driver, so they work
  on the QAVA worker and the customer agent alike (`Dockerfile.agent` ships `api_step.py`). They may
  only call their named connection (`studio_connections`, credential = a `studio_secrets` name);
  the QAVA host pins the address with `core.url_safety`, the agent does not (same as its browser).
- **Data-changing API calls** (any method except GET/HEAD/OPTIONS) are sent once and never retried.
- **Secrets**: `${secret:NAME}` in any text; a value derived from a secret stays masked
  (`engine._Tainted`); step evidence goes through `api_step.redacted_detail` into
  `studio_run_steps.detail_json`. Never store a raw request.
- **Windows**: `PlaywrightDriver.page` is always the current window; `main` is the first. The
  recorder (`extension/qava-recorder`, 1.2.0) follows only tabs opened by a tab already recorded.
- **Recorder edits** accept `inserted` steps only from `normalizer.INSERTABLE_ACTIONS`.
- **Integrations tab**: `core/integration_dashboard.py` decides real / demo / none. Real status comes
  only from recorded results (`verification_checks`); a fixture run is never a pass.
  `core/integration_status.py` (the demo catalogue) is unchanged and still read elsewhere.
- **Ambiguous locators are fixed by pointing, never guessed.** The driver offers only anchored options
  proven unique on the live page (`playwright_driver._pick_options`, `live_pick`); they become
  `pick_element` healing suggestions a person accepts. "Pick on the live page" keeps the QAVA runner's
  browser open for `STUDIO_LIVE_PICK_SECONDS` after the run (`worker.live_pick_window`, table
  `studio_live_picks`). Never add a silent "first match".
- **Frames are named by identity, not only position.** A frame path step is a position (`0`, the original
  form, still works) or `name:` / `title:` / `src:` (percent-encoded). An identity must match exactly one frame;
  two matches fail with a message, never a guess (`playwright_driver._scope`, `_FrameProblem`).
- **Browser dialogs are never answered silently** (`handle_dialog` step, armed before the click). An alert is
  accepted and noted; an unplanned confirm, prompt or leave-page dialog is cancelled and FAILS the step. Downloads
  are kept only by a `download` step (name, size, SHA-256); an unrequested one is cancelled and noted.
- New actions `right_click`, `scroll`, `scroll_into_view`, `drag_drop`, `download`, `handle_dialog` need engine
  capability 3 (`model.INTERACTION_ACTIONS`). A failed step carries `detail.diagnosis` (covered, hidden, disabled,
  frame, page differs from the recording, closed shadow root hint). Healing: `STUDIO_HEALING=off` stops suggestions;
  a repair of a data-changing step needs `confirm_data_changing`; nothing is ever applied automatically.
- The enterprise lab (`tests/test_automation_studio_lab.py`, report via `scripts/studio_lab_report.py` into
  `docs/architecture/automation-studio/21-enterprise-lab-report.md`) is the only proof for shadow DOM, frames,
  overlays, virtual grids, dialogs, downloads and drag and drop. It uses local pages, not Oracle Fusion.
- Oracle helpers `oracle_fusion.wait_for_scheduled_process` / `wait_for_integration` are built from
  Oracle's REST documentation and are **not verified against a real pod**.
- Tests: `tests/test_automation_studio_engine.py`, `test_automation_studio_unified.py`,
  `test_automation_studio_unified_ui.py`, `test_automation_studio_recorder.py`,
  `tests/test_integration_dashboard.py`, `tests/test_automation_studio_pick.py`,
  `tests/test_automation_studio_lab.py`, `tests/test_automation_studio_interactions.py`.
