# 04 — Technical Architecture

## 1. System overview

```mermaid
flowchart LR
  subgraph Browser["Tester's browser (Chrome / Edge)"]
    F["Oracle Fusion tab<br/>(approved host only)"]
    CS["content script<br/>capture + locator engine"]
    SW["service worker<br/>session owner, outbox"]
    SP["side panel<br/>QAVA Recorder UI"]
    F --- CS
    CS -- "chrome.runtime msg" --> SW
    SP -- "commands" --> SW
  end

  subgraph QAVA["QAVA portal (FastAPI)"]
    UI["Automation Studio SPA<br/>static/pages/studio-*.js"]
    RR["Recorder receiver<br/>core/automation_studio/recorder_routes.py"]
    AR["Authoring API<br/>existing flows / flow-versions / objects routes"]
    ER["Execution API<br/>enqueue, cancel, status, evidence"]
    DB[("AUTOMATION domain<br/>SQLite: flows, versions, objects,<br/>suites, runs, steps, queue,<br/>recorder sessions, test data")]
    SC["ScopeContext + RBAC<br/>core/scope_context.py, core/rbac.py"]
    AU["Audit log<br/>core/audit.py"]
  end

  subgraph Workers["Runners"]
    W1["Local worker process<br/>python -m automation.worker (MVP)"]
    W2["Cloud worker container (R2)"]
    W3["Customer-managed agent (R2)<br/>outbound HTTPS only"]
  end

  SW -- "HTTPS + session token" --> RR
  UI --> AR & ER
  RR & AR & ER --> SC
  RR & AR & ER --> DB
  RR & AR & ER --> AU
  ER -- "enqueue" --> DB
  W1 -- "claim / lease" --> DB
  W2 & W3 -- "HTTPS claim API, HMAC" --> ER
  W1 & W2 & W3 -- "Playwright, fresh context" --> FUS["Oracle Fusion<br/>DEV / TEST pod"]
```

Design rules:
- The extension **records and checks**. A runner **executes**. The portal **decides**: it is the only component that authorizes, versions, and stores the record of truth.
- Every arrow into the portal passes through `resolve_scope()` (`core/scope_context.py:77`) or a token that was minted after a `resolve_scope()` call.
- No new database engine. New tables live in the existing AUTOMATION domain (`core/repository.py` `DatabaseDomain.AUTOMATION`) and are created in `init_db()`, following the `CREATE TABLE IF NOT EXISTS` + guarded `ALTER` convention (`core/database.py:73`).

## 2. QAVA Recorder (evolution of Stepwise)

**Source location (decision D5):** `extension/qava-recorder/` inside the QAVA repository, imported from Stepwise 1.0.0 with history noted in the README. A build script produces the Chrome and Edge packages (same MV3 bundle; Edge accepts Chrome MV3).

### 2.1 What is kept, changed or removed

| Stepwise part | Fate | Notes |
|---|---|---|
| Side panel shell (`app.html`, `app.css`, panel parts of `app.js`) | **Keep, re-skin** | Recording view, live step list, verification picker |
| Capture listeners (`content.js:295-321`) | **Keep + extend** | Add `input` debounce for LOV typing, `dblclick`, file chooser (R2), native drag/drop from Studio (`fusion_test_studio/browser_extension/content.js:179-216`) |
| Locator engine `genLocators` (`content.js:80-101`) | **Rework** | Emit Studio-shaped `LocatorCandidate` (strategy, value, stability, uniqueness, readability, reason, match_count, frame_path); add `data-oj-subid`, row context, label via `aria-labelledby` resolved within the root node; allow textbox/combobox role+name; ADF id rejection rule (see 2.3) |
| Fingerprint `fp` (`content.js:104-105`) | **Keep** | Stored as `fingerprint_metadata_json` on object locator versions; feeds repair *suggestions* (R2) |
| Frame path handshake (`content.js:268-280`) | **Keep, harden** | `postMessage` target origin = approved origin, not `'*'` |
| Menu toggle / opener capture (`content.js:265-267`) | **Keep** | Becomes a `preconditions` hint on the step |
| Element picker (`content.js:323-331`) | **Keep** | Used for "Add verification" and "Validate in browser" |
| Local playback `exec` (`content.js:168-207`), healing loop (`app.js:686-722`), `runTests` (`app.js:675-767`) | **Remove from product** | Replaced by "Check steps": resolve and highlight only, no clicks (D1/D3) |
| Local test library, utilities, modules, reports (`chrome.storage` keys) | **Remove** | QAVA is the system of record |
| Exports: Playwright JS/C#, XLSX/CSV/MD (`app.js:402-414`) | **Move to portal** (engineer-only, R2) | Generated server-side from the stored version; secrets never exported |
| Draft persistence (`background.js`, `app.js:40`) | **Replace** | Single-writer session in the service worker plus an IndexedDB outbox |

### 2.2 Manifest (target)

```json
{
  "manifest_version": 3,
  "name": "QAVA Recorder",
  "permissions": ["storage", "sidePanel", "scripting", "webNavigation", "tabs"],
  "optional_host_permissions": ["https://*/*"],
  "background": { "service_worker": "sw.js", "type": "module" },
  "side_panel": { "default_path": "panel.html" },
  "content_security_policy": { "extension_pages": "script-src 'self'; object-src 'none'" }
}
```

There is **no static `content_scripts` entry and no `<all_urls>`.** When a session is claimed:
1. The service worker reads the session context: allowed hosts, plus the QAVA portal origin.
2. It calls `chrome.permissions.request({origins: [...]})`. The browser shows a prompt, which happens once per host.
3. It calls `chrome.scripting.registerContentScripts` restricted to exactly those origins, with `allFrames: true`.
4. When the session ends, the scripts are unregistered.

Requests from the extension's service worker to a host in its granted permissions are not subject to page CORS. The portal's CORS config (`app.py:2086`) is therefore unchanged and stays restricted.

### 2.3 Capture and locator rules

**Captured events:**

| Event | Captured as |
|---|---|
| click | `click` (checkbox → `check`/`uncheck`) |
| change on input/textarea | `fill` (debounced, merged per *frame + target*) |
| change on select | `select` |
| custom combobox pick (`role=option` click after typing into `role=combobox`) | `select_lov` — the typed text plus the option name, merged into one step |
| Enter / Escape / Tab inside an input | `press` |
| SPA route change (`webNavigation.onHistoryStateUpdated`) and full navigation | `navigate` hint (kept only when the next action is on a new page) |
| new tab or popup with `openerTabId` = the session tab, same allowed host | joins the session, as `switch_window` |

Not captured: mouse movement, scroll, hover (except where it opens a menu that is then clicked; recorded as a precondition), focus, blur.

**Candidate order.** Each candidate is scored with Studio's weighting (`fusion_test_studio/locators.py:117-149`).

| # | Candidate | Notes |
|---|---|---|
| 1 | `data-testid` / `data-test-id` / `data-automation-id` | |
| 2 | Accessible role + name, scoped to the nearest landmark/region/dialog/table caption | `region:"Requisition Lines" >> role=button[name="Add"]` |
| 3 | Label (including resolved `aria-labelledby`) | |
| 4 | `data-oj-subid` | |
| 5 | Row-cell (Studio `row_cell`) | When inside a row with a stable attribute |
| 6 | Placeholder / title / alt | |
| 7 | Stable `id` | Rejected when it matches the dynamic-id rule: Studio `DYNAMIC_ID_RE` plus an ADF rule — reject ids containing `:` segments with numeric indices (`pt1:_FOr1:1:...`) |
| 8 | `name` attribute | |
| 9 | Short exact text | Non-input elements only |
| 10 | CSS path | Last resort, flagged `low_confidence` |
| — | XPath | Not emitted (engineer can add manually) |

Uniqueness is measured *at capture time* in the same root and frame. Ambiguous candidates are kept with `match_count > 1` so the review UI can explain them.

**Value classification at capture** (port of `fusion_test_studio/security.py:43` `classify_value`):
- `type=password`, `autocomplete=one-time-code` / `current-password`, or a field name/label matching `SECRET_NAME_RE` → **SENSITIVE_REDACTED**. The value never leaves the content script.
- A project masking-rule match (label patterns) → **PERSONAL_MASKED**. The value is replaced by a placeholder and the tester must bind a variable.
- Anything else → **CONSTANT**. At review, the tester can promote it to a VARIABLE.

**Host policy:**
- Recording runs only when `location.origin` ∈ the session's allowed hosts (port of `validate_recording_url`, `fusion_test_studio/security.py:33`).
- IdP hosts are related-but-not-recorded: the session pauses while the tester signs in.

### 2.4 Session lifecycle

```mermaid
sequenceDiagram
  actor T as Tester
  participant UI as QAVA Studio
  participant API as Recorder receiver
  participant SW as Extension service worker
  participant CS as Content script (Fusion tab)
  T->>UI: Record → Start
  UI->>API: POST /projects/{pid}/recorder-sessions (env, name, optional test case)
  API->>API: resolve_scope(user, pid) · RBAC RECORD_AUTOMATION · env allows recording
  API-->>UI: session_id, claim_code (one-time, 10 min)
  T->>SW: clicks toolbar icon (user gesture)
  SW->>API: POST /recorder/sessions/claim {claim_code, extension_instance_id}
  API-->>SW: session token (hashed server-side, bound to project + user + env, TTL 2h) + context
  SW->>SW: permissions.request(allowed hosts) · registerContentScripts
  loop each captured action
    CS->>SW: rec-event (classified, redacted)
    SW->>SW: append to IndexedDB outbox (seq n)
    SW->>API: POST /recorder/sessions/{id}/events [seq n..m] (idempotent per seq)
    API-->>SW: ack m
  end
  T->>SW: Stop & review
  SW->>API: POST /recorder/sessions/{id}/finish {event_count, content_hash}
  API->>API: normalize → DRAFT automation_flow_version + objects (one transaction) · audit
  API-->>SW: flow_id, version_id
  SW->>SW: purge outbox · unregister scripts
  UI->>UI: open Test Editor on DRAFT
```

The session token is the only credential the extension holds. It cannot read or write anything except its own session's events. Revoking it (or project membership changing) stops ingestion: every events call revalidates the session's (project, user) through `resolve_scope`.

## 3. Structured test model — `qava.step/1`

Stored in `automation_flow_versions.steps_json` (`core/database.py:582-605`) as `{"schema": "qava.step/1", "steps": [...]}`. Legacy rows (a bare list of `ExecutableStep` dicts) remain valid and are run by the existing path, so nothing already approved breaks.

```json
{
  "id": "st_7f3a",
  "seq": 5,
  "action": "fill",
  "description": "Enter Quantity",
  "target": {
    "object_ref": 118,
    "label": "Quantity",
    "context": ["region:Requisition Lines", "row:{{item}}"],
    "candidates": [
      {"strategy": "label", "value": "Quantity", "scope": "region:Requisition Lines",
       "stability": 0.9, "uniqueness": 1.0, "readability": 0.95, "match_count": 1, "frame_path": ""},
      {"strategy": "data_oj_subid", "value": "qty", "stability": 0.8, "uniqueness": 1.0, "readability": 0.4, "match_count": 1}
    ],
    "frame_path": "",
    "window": "main"
  },
  "value": {"kind": "variable", "ref": "quantity"},
  "assertion": null,
  "mutating": false,
  "on_failure": "stop",
  "timeout_s": 30,
  "evidence": "on_failure",
  "source": {"recording_session": "rs_19", "event_ids": ["ev_88", "ev_89"]},
  "manual_step_ref": "TC-PR-014#5"
}
```

- `value.kind` ∈ `literal | variable | env | secret | generated (R2) | extracted (R2)`. A `secret` holds only a `credential_ref` name, never a value.
- `assertion` (on `assert_*` actions) = `{type, expected (a value object), operator: equals|contains|matches|exists|not_exists, soft: bool}`.

**Action vocabulary.** A closed set. `automation/executable_step.py` remains the single definition: it gains a `QAVA_STEP_ACTIONS` frozenset and a validator for this shape.

| MVP | R2 |
|---|---|
| `navigate`, `click`, `fill`, `select`, `select_lov`, `check`, `uncheck`, `press`, `switch_window`, `wait_for`, `assert_visible`, `assert_text`, `assert_value`, `assert_url`, `assert_row`, `call_component` (system component only), `manual_checkpoint`, `capture` | `select_row`, `upload_file`, `drag_and_drop`, `multi_select` (port from Studio), `extract_value`, `wait_for_process` (ESS), `assert_enabled`, `assert_count` |

**Mapping to existing tables:**
- `automation_flows` = a Studio "test" identity. Add the columns `test_key` (`AT-0042`), `process`, `owner_id`, `tags_json` (guarded `ALTER`).
- `automation_flow_versions` = an immutable version after DRAFT (the existing engine enforces this: `core/automation_flow_engine.py:200-330`). The `object_refs_json`, `test_data_refs_json` and `assertions_json` columns are populated as indexes derived from `steps` for queries ("used by").
- `automation_objects` + `automation_object_locator_versions` = the object repository. The recorder writes new objects with `source='recorder'` and `verification_state='unverified'`. Matching objects get a new locator version only if the candidates differ.
- **New** `automation_flow_test_case_links(flow_id, tc_entity_id, mapping_json)`: traceability to KG test cases and FDDs (manual-step mapping).
- **New** `recorder_sessions` and `recorder_events` (portal-side equivalents of Studio's `extension_recordings`/`extension_events`, `fusion_test_studio/extension_bridge.py:34-46`), plus `project_id` and `user_id`, the token hash, and an expiry.
- **New** `test_variables(project_id, name, type, sensitive, default_value)`, `test_variable_env_values(variable_id, environment_profile_id, value_encrypted)`.
- **Changed** `automation_suite_members`: add a nullable `flow_id` + `version_pin` (NULL = latest ACTIVE) alongside the existing `test_definition_id`, with a CHECK that exactly one is set.

**Normalizer.** Port `fusion_test_studio/normalizer.py` (event → semantic step, business descriptions) to `core/automation_studio/normalizer.py`, outputting `qava.step/1`. It also:
- merges keystroke-level fills
- folds combobox type + option pick into `select_lov`
- infers `mutating` from the button's accessible name (Submit / Approve / Reject / Post / Delete / Cancel / Save and Close / Complete) or Studio's `SENSITIVE_ACTIONS` mapping
- inserts a suggested `assert_text` after a mutating click when a confirmation or toast element appeared within 5s in the recorded event stream

## 4. Execution architecture

### 4.1 Queue and worker (MVP)

New table `execution_queue` (AUTOMATION domain):

```
id, run_id (FK execution_runs.run_id), project_id, suite_run_id NULL,
flow_version_id, environment_profile_id, browser, options_json,
status QUEUED|CLAIMED|RUNNING|DONE|CANCEL_REQUESTED|CANCELLED,
priority, worker_id, lease_expires_at, attempts, triggered_by, created_at
```

- **Enqueue.** The route creates the `execution_runs` row with status QUEUED, plus one queue row. A suite run creates one queue row per member test.
- **Worker** (`automation/worker.py`, run as `python -m automation.worker --concurrency 1`):
  1. Claims with an atomic `UPDATE … SET status='CLAIMED', worker_id=?, lease_expires_at=? WHERE id=(SELECT … status='QUEUED' ORDER BY priority, created_at LIMIT 1)`.
  2. Heartbeats every 10s to extend the lease.
  3. A lease that expires while RUNNING is marked BLOCKED ("Runner stopped"). It is **never re-run automatically**, because mutating steps may already have executed.
- **Scope at claim time.** The worker calls `revalidate_or_raise(user, project_id)` (`core/scope_context.py:120`) for `triggered_by`, before any Fusion action and before writing results. Denied → BLOCKED with an audit event `PERMISSION_DENIED`. This closes the gap in `run_flow_execution_job` (`app.py:1497`), which the Studio path no longer uses.
- **Cancellation.** CANCEL_REQUESTED is checked between steps. The current step finishes, then the remaining steps become NOT_RUN and the run becomes CANCELLED.
- The web process never imports Playwright (C18).

### 4.2 Runtime adapter

`automation/qava_playwright_adapter.py` implements `AutomationAdapter` (`automation/adapter_base.py:112`) by porting `_ManagedBrowserPlaybackDriver` (`fusion_test_studio/browser_agent.py:462-949`):

- `prepare()`:
  - new browser, then a **new context** per run
  - `context.route` host allowlist from the environment profile
  - viewport from the recording
  - optional tracing (environment setting)
- `login` = the system component "Sign in & open task":
  - The login profile on the environment is either `oracle_standard` (the Fusion/IAM sign-in form) or `recorded_idp` (a recorded IdP sub-flow, its values all `secret`).
  - The credential is resolved at run time from `credential_ref` through the Fernet store (`core/database.py:59-70`). It is held only in worker memory and never logged.
  - After login, the context's `storage_state` exists only in the worker scratch directory, deleted at cleanup.
  - MFA-protected users are not supported; see risk K4.
- **Resolution:** Studio's `_resolve_recorded_locator` (exactly one visible match, never `.first()`, bounded poll) and `_resolve_and_act` (actionability retry without re-selection). The winning candidate index is recorded per step. A non-first winner sets `needs_review` on the object.
- **Fusion idle wait** after each action: wait for (a) no in-flight XHR/fetch for 500ms, observed via `page.on('request')` counters, and (b) the absence of a visible ADF/JET busy indicator. The selectors for (b) are added **only once observed on the reliability pack**, per the Studio precedent (`docs/architecture/fusion-test-studio.md:364-378`).
- **Mutating steps** are never retried after an action was dispatched. Run-level retry happens only before the first step (Studio rule).
- **Evidence:**
  - a screenshot per step according to the step's evidence policy (default: on failure, plus the final step, plus every assertion)
  - `page.screenshot(mask=[...])` with the locators of every step whose value is SENSITIVE or PERSONAL_MASKED, plus project masking-rule label matches
  - the trace only when enabled
  - all files written to `outputs/execution_runs/{run_id}/`, and registered in `evidence_service` when `ENABLE_EVIDENCE_METADATA_SERVICE` is on
- The existing `FusionPlaywrightAdapter` and `MockAdapter` remain for the legacy `executable_test_definitions` path. `MockAdapter` runs are labelled "Simulated" in the UI and are never shown as real passes.

### 4.3 Verdict rules (in `automation/runner.py`)

```
if run blocked before first step            -> BLOCKED
elif cancel requested                       -> CANCELLED (remaining steps NOT_RUN)
elif any hard step/assertion FAILED         -> FAILED   (remaining steps NOT_RUN, never silently absent)
elif test has zero assertions               -> INCONCLUSIVE
elif any soft assertion FAILED              -> INCONCLUSIVE
elif adapter is mock                        -> PASSED but run.simulated = true (badge "Simulated")
else                                        -> PASSED
```

The existing `overall_status` values (`PASSED`/`FAILED`/`ERROR`/`ABORTED`, `automation/runner.py:112-191`) are mapped one-to-one for legacy runs: ERROR → FAILED with cause "Unexpected error"; ABORTED → BLOCKED.

### 4.4 Remote runners (R2)

- A runner is registered per project or organisation in a `runners` table: name, kind (cloud | customer), HMAC key (Fernet-encrypted, rotated like `webhook_sources`, `core/database.py:954`), allowed projects, last heartbeat.
- API:
  - `POST /api/runners/claim` (long-poll 25s)
  - `POST /api/runners/runs/{run_id}/steps`
  - `POST /api/runners/runs/{run_id}/evidence` (multipart, size-capped)
  - `POST /api/runners/runs/{run_id}/complete`
- Each request carries `X-Runner-Id`, `X-Runner-Signature` and `X-Runner-Timestamp`, verified with the same constant-time HMAC and replay window as `app.py:11445`.
- **Customer agent:**
  - The same `automation.worker` package, run with `--remote https://qava…`.
  - Outbound HTTPS only.
  - Secrets resolved from a local keystore or customer vault by `credential_ref` name; QAVA never sends the value (C4).
- Parallelism: `--concurrency N` on any worker, plus a per-project concurrency cap in the queue claim.

## 5. Security and isolation touchpoints

| Surface | Control |
|---|---|
| Every Studio route | `resolve_scope(current_user, project_id)` → 404 on denial; `require_permission(...)` for write actions |
| Permissions | New `RECORD_AUTOMATION`; reuse `APPROVE_AUTOMATION`, `EXECUTE_AUTOMATION` (`core/rbac.py:32-44`) |
| Who may mutate | **Decision D6**: owner **or** explicit member with the permission (via `get_project_for_user`), instead of owner-only `get_project` (`core/database.py:3216`) |
| Recorder token | One-time claim code → session token; SHA-256 stored; bound to (project, user, env, extension instance); TTL 2h; revoked on finish |
| Background work | Worker revalidates scope at claim, and before each test of a suite |
| Secrets | `credential_ref` only; Fernet at rest; never in steps, events, logs, screenshots, exports |
| Evidence | Masked screenshots; trace opt-in; download through 5-minute GET-only download tokens (existing pattern) |
| Audit | New `AuditEvent`s: `RECORDING_STARTED`, `RECORDING_FINISHED`, `RECORDING_REVOKED`, `TEST_VERSION_SUBMITTED`, `TEST_VERSION_APPROVED`, `RUN_ENQUEUED`, `RUN_CANCELLED`, `EVIDENCE_DOWNLOADED`, `EVIDENCE_PURGED`, `RUNNER_REGISTERED` |
| Retention | Per-project `evidence_retention_days` (default 90) and `trace_retention_days` (default 14); a daily APScheduler purge job (the scheduler already starts in `lifespan`) deletes files and marks rows `evidence_purged_at`; project deletion removes the evidence directory |
| Errors | `_sanitize_error` (`app.py:493`) on every runner-reported message before storage |

## 6. Business-process awareness

**MVP:** at recording finish, the normalizer derives a module and process suggestion from (a) the Fusion navigator/springboard labels clicked, (b) page titles, and (c) the tester's chosen module. It resolves those against `data/oracle_taxonomy.json` (Knowledge Layer rule 2: never invent names). The suggestion is shown as a "Suggested" chip and never applied without confirmation (C11).

**R2:** confirmed process tags link flows into the knowledge graph as `TEST_CASE`-adjacent entities. `RegressionPredictor.predict` (`core/regression_predictor.py:46`) and `approve_regression_suite` (`core/regression_suite_lineage.py:191`) can then select recorded flows for impact-driven regression.
