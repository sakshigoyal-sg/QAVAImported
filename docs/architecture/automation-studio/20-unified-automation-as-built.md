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

- Extension 1.1.0. A recording follows any tab opened **by a tab already in the recording**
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
