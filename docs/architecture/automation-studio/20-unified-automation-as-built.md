# Unified UI + API + multi-window automation: as built

Date: 2026-11-15 · Branch: `studio-unified-automation` · Plan: docs 16–19 in this folder.

This is the record of what was built and what was proven. Where it differs from doc 18 (written
before the code), **this document and the code are authoritative**.

## What a tester can do now

| Capability | State | Proof |
|---|---|---|
| Record across a popup and a new tab with the existing extension | Built, tested with the real extension | `tests/test_automation_studio_recorder.py::test_extension_records_a_popup_and_a_new_tab_…` |
| Replay across windows (popup that closes itself, new tab, switch back) | Built, tested in real Chromium | `tests/test_automation_studio_unified.py::test_playback_follows_a_popup_…` |
| Add an API request, an API check or a saved API value between recorded actions (side panel and portal Record view) | Built, tested | same recorder test; `test_inserted_api_step_lands_between_recorded_steps_…` |
| REST and SOAP steps in the same test as browser steps, sharing variables both ways | Built, tested | `tests/test_automation_studio_engine.py` (API section) |
| API connections per environment, credential by project secret | Built, tested | `test_connection_crud_permissions_and_a_mixed_run_…` |
| "Send test request" and click-to-build checks | Built, tested in the SPA | `tests/test_automation_studio_unified_ui.py` |
| Wait until (poll) with interval, time limit and cancel | Built, tested | `test_wait_until_polls_then_passes_and_times_out_as_a_failure` |
| Oracle helpers: wait for scheduled process (ESS), wait for integration instance (OIC) | Built from Oracle's REST docs, tested against a stub only. **NOT VERIFIED on a real pod** | `test_oracle_wait_helpers_expand_into_a_poll_and_a_check` |
| Request and response stored per API step, credentials masked | Built, tested | engine + UI tests |
| Test with no browser step runs without launching a browser | Built | `LazyDriver`, exercised by the mixed-run test |
| Project Integrations tab from real records and real results | Built, tested | `tests/test_integration_dashboard.py` |
| Double-click and file upload captured by the recorder | Built, normaliser tested; extension capture **not** exercised by a browser test | `test_double_click_and_file_upload_are_recorded_as_steps` |

## The model as built (`core/automation_studio/model.py`)

Schema is still `qava.flow/1`. Old tests validate and run unchanged; a definition that uses none of
the additions needs runner capability 1, otherwise 2 (`required_capability`).

- **Windows**: `wait_for_window` (value = name for the new window), `switch_window` (value = name,
  `main` is the first window), `close_window` (optional value; with a name it is tolerant of a window
  the application already closed).
- **API**: `api_request` with `params` `{connection, method, path, query, headers, body_type, body,
  soap_action, expect_status, save_as, hide_response_body}`. `path` is relative to the connection;
  a full URL is refused. Without `expect_status`, a status of 400 or more fails the step.
- **Check / save**: `assert_response` and `extract_response` with `params` `{source, path, response}`;
  `source` is `status | header | json | xml | body | duration_ms`. `assert_response.match` is
  `equals | not_equals | contains | regex | less_than | greater_than | exists`.
  `extract_response.params.sensitive` keeps the value masked and stops the response body being stored;
  `params.default` supplies a value when the path is not there yet (used while polling).
- **Wait until**: `loop` with `mode: "until"`, `condition`, `interval_seconds` (1–600),
  `timeout_seconds` (1–`STUDIO_POLL_MAX_SECONDS`), and at least one child step.
- **Conditions** (for `if` and `until`): added `variable_in` (`values`), `variable_matches`
  (`pattern`), `response_status_is` (`status`, `response`).
- **Text**: `${name}` works in typed values, every API field and condition values;
  `${secret:NAME}` reads a project secret. Anything built from a secret stays masked.
- **Data-changing**: an `api_request` whose method is not GET/HEAD/OPTIONS is data-changing by
  default: sent once, never retried. An author may set `mutating: false`; the editor shows that to
  the approver.
- **JSON path**: `a.b[0].c`, `a["b c"]`, `items[?Name=Acme].Id` (first match). **XML path**: tag path
  with namespaces ignored, `/@attr` for an attribute; parsed with `defusedxml`.

## Recorder as built

- Extension 1.2.0 (1.1.0 added multiple tabs). A recording follows any tab opened **by a tab already in the recording**
  (`openerTabId`). Each event carries a window name; a change of name becomes a `switch_window`
  step. One new permission, `alarms` (no install prompt), for retry after the service worker sleeps.
- Edit document gained `inserted: [{id: "i<n>", after: "<step id or empty>", node}]`. Only steps
  that need no page element can be inserted (`normalizer.INSERTABLE_ACTIONS`, or a wait-until block
  made of them).
- Not built: SPA navigation capture (the clicks already reproduce it; a recorded "open URL" would
  reload the page on playback), drag and drop (no action for it in the model), a notice when the
  tester leaves the approved hosts to sign in, promoting a captured network call to an API step
  (API steps are authored, by decision).

## Integration dashboard as built (`core/integration_dashboard.py`)

- A project with integration records (from its design documents) shows those records. Status is
  **Verified** only when the latest end-to-end result passed, **Failed** when it failed, otherwise
  **Not verified**. The evidence source is shown.
- A test is linked to integrations in the Flow Builder overview. Each finished run then writes a
  `verification_checks` row (`integration_transaction`, evidence `studio_run:<id>`). A fixture
  environment is recorded but never counts as a pass.
- No records: a demo account (or a project a demo account owns) still sees the demo catalogue;
  everyone else sees an empty list with the reason.
- Not built: `core/config_testing.collect_results` reading Automation Studio runs. That function
  matches library test-case ids of a configuration change request; Studio tests have no such id, so
  it needs a mapping decision first.

## Security notes

- An API step can only call its connection's host; on the QAVA host the request is DNS-pinned to a
  public address (`core.url_safety.resolve_pinned_target`), redirects are not followed, sizes are
  capped (`STUDIO_API_MAX_REQUEST_KB`, `STUDIO_API_MAX_RESPONSE_KB`).
- Stored request/response detail masks credential headers and every secret value the run used.
  Known limit: a secret shorter than 4 characters is not value-masked.
- "Send test request" refuses PROD and deactivated environments, and a data-changing method needs
  an explicit confirmation. It is audited.
- New routes are covered by the route authorization matrix and the cross-project tests.
- Open: the test-request route has no per-user rate limit of its own.

## Not verified

Anything that needs a real Oracle Fusion or Oracle Integration pod: the two Oracle helpers, Fusion
popups and LOV windows on a live page, OAuth client-credentials against a real token service
(covered only by code review, not by a test), SOAP against a real service.

## Fixing an ambiguous locator without writing a locator (2026-11-15)

When a step's locator matches several visible elements the run still fails (QAVA never guesses), but
the tester is now given a way to fix it by pointing, not by editing a selector.

- **Numbered choices (all runners, including the customer agent).** The driver collects the matches
  and gives each the most stable locator that finds **exactly that element on the live page** (checked
  by comparing the resolved element, not just counting). Tried best first, nearest container first
  within a kind: (0) a container with an accessible name (`landmark` `role:name::inner`), (1) a page
  landmark without a name (`navigation`, `banner`, `contentinfo`, `main`, `complementary`, `dialog`),
  (2) a container with a `data-testid` / `data-test-id` / `data-automation-id` (`within`), (3) a stable
  `#id` (`within`), (4) a generic unnamed container (list, row, article...), and last (5) `nth`:
  "the Nth of exactly N" (`link:Get started::1/3`). `nth` is guarded: if the page no longer has exactly
  N matches it finds nothing, so QAVA fails instead of clicking a different one, and the fragility
  rating says so. The two new strategies are in `model.LOCATOR_STRATEGIES`; `within` accepts only a
  test-id attribute or `#id` as its container (`playwright_driver._WITHIN_CSS_RE`). The failure
  screenshot is the **whole page** (up to 12000 px, else the visible screen) with the offered matches
  outlined and numbered in page coordinates, and each option says where it is ("in the navigation",
  "the 2nd of 3 on the page, near \"...\""). They appear as a
  `pick_element` suggestion under Object Repository › Locator suggestions; the tester clicks a number,
  and accepting creates a new object version or draft test version (same rules and approvals as any
  healing suggestion). `healing` never fired for ambiguity before, because it only handled "not found".
- **Anchors at recording time.** The recorder now sends row, list item and article ancestors with a name
  (a row is named by its own text), each container's test id, and the element's position among
  identical repeats on the page (`peers`, only when it repeats). `locators.build_candidates` adds a
  `landmark` anchor (named container), a `within` anchor (test id) and an `nth` candidate. An unnamed
  `section` still does not anchor (existing rule). Best effort: a candidate that does not match at run
  time is simply not used.
- **Pick on the live page (QAVA-hosted runner only).** After a run that failed with offered choices
  has been recorded and finished, the worker keeps its browser open for `STUDIO_LIVE_PICK_SECONDS`
  (default 180, `0` turns it off; hard cap twice that; closes after 90 s if nobody opens it). The
  tester opens "Pick on the live page" on the suggestion, sees the whole page as the run left it, and
  clicks the element (coordinates are pixels of the snapshot; the runner scrolls to the point); the server queues a request (`studio_live_picks`), the worker answers it with
  `PlaywrightDriver.live_pick(x, y)`, which returns a locator only if it finds that very element and
  no other. The click becomes a `pick_element` suggestion with one option. Routes:
  `GET /runs/{id}/live`, `POST /runs/{id}/live-picks` (`snapshot` / `click` / `close`),
  `GET /runs/{id}/live-picks/{pick_id}`; all need `author_automation`, one pending request at a time,
  audited as `studio_live_pick`. Password fields are never offered. Why a window closed (time ran out,
  idle, closed by the person, or an error) is logged and written to the run log; a transient database
  error no longer ends it, and an error in the window can never change the run's result. The window holds one worker slot
  while it is open and is skipped for suite child runs and cancelled runs.
- **Text the recorder saw with a space.** The recorder reads visible text, where two neighbouring
  elements ("Estimated cost", "₹95,000") are separated by a space or line break; the page's own text
  has nothing between them, so an exact `text` / role-name match never found them. Multi-word names and
  texts now match with any whitespace between the words, including none (`playwright_driver._flex`;
  single words stay exact), and `assert_text` / `assert_value` compare with whitespace collapsed
  (`_matches`). The recorder also saves a `text_contains` candidate, the stable leading part of a text
  that carries a number or currency sign (`locators.stable_text`, 8 characters or more), so a changed
  price does not break the step.
- **Not done / limits.** A page that is served in two different layouts to different visitors (A/B tests)
  cannot be fixed by any locator: the run fails on the layout it was not recorded against. QAVA does not
  yet say "this page looks different from the recording". Not for the customer-hosted agent (it owns its browser; it gets the numbered
  choices only). The live view is a snapshot you click and refresh, not a streamed browser. Only role
  locators get choices (a CSS- or text-only ambiguity gets none). Elements with no name or role
  are refused with a reason. Tests: `tests/test_automation_studio_pick.py` (real Chromium, including a
  full run → live window → click → new draft version).

## Enterprise interactions, frames, dialogs and failure evidence (2026-11-15)

Proof: `tests/test_automation_studio_lab.py` (34 checks in real Chromium; report in
[21-enterprise-lab-report.md](21-enterprise-lab-report.md)). These are Fusion-style patterns on local pages. **Nothing here
was run against a real Oracle pod.**

- **Frame identity.** A frame path step is a position (`0`) or an identity: `name:billing`, `title:Payments%20widget`,
  `src:%2Ff%2Fbilling` (a part of the frame's address, no query). The recorder (extension 1.2.0) writes an identity when it is
  unique among the frame's siblings and does not look generated (4+ digits, hex runs, `_`, `pt1`, `j_id`); otherwise a position.
  A frame from another site hides its element from the page, so it stays a position. At run time an identity must match exactly
  one frame: two matches fail with "matches 2 frames; QAVA will not guess" and a missing frame is named as the frame. A frame the
  page removes and builds again is found again; frames the page re-orders are still the right ones (a position is not).
  Old recordings (digits only) run unchanged.
- **Browser dialogs.** Before this a `confirm` was silently cancelled by the browser. Now `handle_dialog` (value `accept`,
  `accept:text` for a prompt, or `dismiss`; optional "dialog must say") is placed before the click that opens the dialog.
  An `alert` is accepted and noted. A confirm, prompt or leave-page dialog nobody planned for is cancelled and **fails the step**.
  An armed answer whose dialog never appears fails the step. Dialog text and the answer are step evidence; text typed from a
  secret is never stored. The recorder does not capture dialogs (the extension cannot see them): add the step in the Flow Builder.
- **New actions** (engine capability 3): `right_click`, `scroll` (page, or a list/panel when it has a target; `down:600`, `top`,
  `bottom`), `scroll_into_view`, `drag_drop` (`params.to` is the drop target; HTML5 drag and pointer-driven drag both proven),
  `download` (kept next to the run's evidence by name, size and SHA-256, never opened; optional name check and size limit, default
  50 MB, max 200; not retried), multi-file `upload_file` (`a.pdf|b.pdf`) and multi-select `select` (`Red|Blue` on a `<select multiple>`).
  The recorder records right-click. Scroll, drag, download and dialog steps are added in the Flow Builder.
- **Failure evidence** (`detail.diagnosis`, shown in the run timeline): `covered` (an overlay or spinner takes the click),
  `hidden`, `disabled`, `replaced`, `ambiguous`, `frame_not_found`, `frame_ambiguous`, `dialog_unanswered`, `dialog_missing`,
  `page_differs` ("this page is not the one the step was recorded on", from the recorded path and title; wording is hedged because
  a path can hold a record id) and `not_found`. A recorded step now carries `page: {path, title}`.
- **Shadow DOM.** Open roots, nested, were already reached by Playwright's role, text and CSS locators; now proven. The recorder
  walks out of a shadow root so a `within` anchor on the host component's test id picks the right one of two identical buttons
  (proven). A **closed** root cannot be reached by anything: the recorder warns when it sees one (`chrome.dom.openOrClosedShadowRoot`),
  and a failed step on a page with empty custom components says it may be a closed root.
- **Healing controls.** `STUDIO_HEALING=off` stops suggestions and the live pick window. Every suggestion shows a confidence level
  and reasons (`review.reasons`), says `auto_applied: false`, and a repair of a data-changing step needs `confirm_data_changing`
  (HTTP 409 without it). Suggestions were never applied automatically and still are not.
- **Not done:** capturing native dialogs, scroll and drag while recording; an OCR or screenshot-comparison fallback (by decision);
  canvas and rich-text editors; cross-origin frames by identity; downloads served back to the browser as evidence (they are kept
  on the runner's evidence folder only).
