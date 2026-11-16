# 16 — Unified automation: architecture map

**Date:** 2026-11-15.

**Branch:** `studio-unified-automation` (off `develop` at `046de2de`).

**Scope:** what exists today in the recorder, the QAVA application, the playback engine and the
Oracle integrations, and what the unified UI + API + multi-tab + integration work can reuse. This
is an inspection record. Nothing here is a design; the design is in
[`18-unified-workflow-model.md`](18-unified-workflow-model.md).

**Method:** three read-only inspections of the repository on 2026-11-14. Every line below cites
the file and line it was read from. Paths are relative to the repository root. Line numbers are as
of `046de2de` and will drift as the phases land.

**Legend:** **Reuse** = used as it is. **Extend** = kept, with an additive change. **Missing** =
does not exist in any form.

---

## 1. One picture

```
 Tester's browser                           QAVA server                         Runners
┌───────────────────────────┐   pairing   ┌──────────────────────────────┐   ┌──────────────────────┐
│ extension/qava-recorder   │   code →    │ core/automation_studio       │   │ worker.py (hosted)   │
│  panel.js   (side panel)  │   token     │  routes.py  recorder routes  │   │ agent_cli.py (cust.) │
│  background.js (worker)   │────────────▶│  store.py   sessions/events  │   │   └ engine.py        │
│   • ONE tabId today       │  events     │  normalizer.py  events→steps │   │       └ Driver       │
│   • IndexedDB outbox      │  (seq)      │  locators.py    candidates   │   │  playwright_driver   │
│  content.js (all frames)  │             │  model.py   qava.flow/1      │──▶│   • ONE page today   │
└───────────────────────────┘             │  service.py preflight/queue  │   │   • no HTTP step     │
                                          │  studio_runs / run_steps     │◀──│  step records, JPEG  │
 Portal SPA (vanilla JS)                  └──────────────────────────────┘   └──────────────────────┘
┌───────────────────────────┐                      not linked today
│ static/pages/studio.js    │             ┌──────────────────────────────┐
│  Record • Flow Builder    │             │ integration_requirements     │  Config Studio (real)
│  Execution Centre         │             │ verification_checks          │
│ React Flow canvas: an     │             │ core/integration_status.py   │  Integrations tab (demo)
│ isolated read-only island │             │ fusion_connections / FSCR    │  LLM-session only
└───────────────────────────┘             └──────────────────────────────┘
```

---

## 2. A — Browser extension

Two recorders exist. Only one is live.

| | QAVA Recorder (live) | InfoBeans Recorder (legacy) |
|---|---|---|
| Location | `extension/qava-recorder/` | `fusion_test_studio/browser_extension/` |
| Server side | `core/automation_studio/routes.py:1566-1845`, `store.py:1451-1535`, `normalizer.py` | `fusion_test_studio/extension_bridge.py`, own app on port 8090 |
| Wired into the portal | Yes: `app.py:2596-2597`, `static/pages/studio.js:1165-1286` | No. Frozen (`core/automation_studio/__init__.py:15-17`) |

The legacy code is reference material only. It already contains tab joining, file upload and drag
and drop, which the live recorder lacks.

| Topic | State today | Evidence | Status |
|---|---|---|---|
| Manifest | MV3, `sidePanel`, `scripting`, `storage`, `tabs`. Optional host permissions only. No `webNavigation`, no `alarms` | `extension/qava-recorder/manifest.json` | Extend (`alarms`) |
| Host access | Requested per environment host at Start; content script registered per host with `allFrames:true` | `panel.js:165,173-176`, `common.js:6-18`, `background.js:102-107` | Reuse |
| Worker state | `chrome.storage.session`; token never reaches the panel or content scripts | `background.js:22-41` | Reuse |
| Outbox | IndexedDB keyed `[session, seq]`; flushed in chunks of 100; deleted only after a 2xx | `background.js:46-61,81-92` | Reuse |
| Retry | `setTimeout` 5 s, lost when the worker restarts; the panel's 2.5 s poll drives it in practice | `background.js:92`, `panel.js:54` | Extend (`chrome.alarms`) |
| Events captured | input (700 ms debounce), change, check, click, Enter/Escape, navigate, picker assert | `content.js:104-201` | Reuse |
| Not captured | file upload, drag and drop, double-click, hover, SPA history changes, Tab key, `contenteditable` | `content.js:113,129` | Missing (Phase 6) |
| Ordering | No client timestamp; the worker assigns `seq` inside a serialiser; server sorts by `seq` | `background.js:122-125,173-174`, `normalizer.py:72` | Reuse |
| Redaction | Password and secret-like fields send `value: null, value_redacted: true`; server redacts again | `content.js:48-56,108`, `routes.py:1776-1783` | Reuse |
| iframes | Frame index path such as `0/2`; picker is top frame only | `content.js:89-96` | Reuse |
| Shadow DOM | Open roots work through `composedPath()`; closed roots do not | `content.js:102` | Reuse |
| Locators | Extension sends facts only. Candidates are built on the server | `locators.py:69-142` | Reuse |
| Pairing | Portal creates a session and a pairing code (TTL 7200 s); claim returns a `qrs_` token stored hashed | `routes.py:1574-1587,1732`, `store.py:1453-1491` | Reuse |
| Re-check on every call | Token calls re-check project visibility and `AUTHOR_AUTOMATION`; loss revokes the session | `routes.py:1711-1725` | Reuse |
| Claim throttle | 10 failed claims per minute per IP | `routes.py:154-189` | Reuse |
| Duplicate events | `UNIQUE(session_id, seq)` | `store.py:1494-1508` | Reuse |
| Start / pause / resume / stop | Implemented on both sides; finish refuses while events are pending | `background.js:144-202`, `routes.py:1832-1845` | Reuse |
| **Tabs and windows** | **One tab.** `st.tabId` is a single id. Events from any other tab are dropped. No `tabs.onCreated`, `onRemoved`, `onActivated`, no `windows.*` | `background.js:150,167,171` | **Extend** |
| Recorded tab closed | Nothing reacts; the session stays `recording` | — | Missing |
| Wildcard hosts | Server accepts `*.domain`; the worker compares exact host names, so wildcard hosts are dropped client side | `redaction.py:71-83`, `background.js:110-112` | Extend (bug) |
| Cross-domain detour | Off-host pages have no content script; the detour is skipped silently | `background.js:171-172`, `routes.py:1771` | Missing (Phase 6 notice) |
| Insert a step while recording | Not possible. Edits support `order`, `removed`, `overrides` only | `normalizer.py:175-227` | **Extend** |

Legacy reference for tab joining: `fusion_test_studio/browser_extension/service-worker.js:2,17,31-32`.
Even there, events carry no tab id and no switch step is produced.

---

## 3. B — QAVA application

| Topic | State today | Evidence | Status |
|---|---|---|---|
| Flow schema | `qava.flow/1`. Nodes: step, group, if, loop, component, try, comment | `model.py:1-52,86` | Reuse (additive only) |
| Actions | 27 core actions. None for windows, HTTP or polling | `model.py:55-83` | **Extend** |
| Adapter actions | `<adapter>.<name>`, expanded into core steps | `adapters.py:48-56,262-289` | Reuse |
| Validation | `validate_definition`; unknown action is reported and blocks submit, approve, preflight and suites | `model.py:186-251`, `routes.py:936-944`, `service.py:148,203` | Extend |
| Schema versioning | One constant, exact match, no migration path. Versions are append-only | `model.py:191-192`, `store.py:101-111,457-463` | Reuse |
| Recorded-event → step | `normalize()`; navigate dedupe, fill merge, Fusion LOV fold, mutating inference | `normalizer.py:67-167` | Extend (window events) |
| Recording edits | `validate_edits`, `apply_edits`, `preview`, `materialise` | `normalizer.py:175-357` | Extend (`inserted`) |
| Shared recording path | `routes._recording` serves the portal preview, the panel and save | `routes.py:1596-1617` | Reuse |
| Variables | Flat scope per data row. `${var}` only inside literal values. `{p:name}` for adapter params | `engine.py:40,150-152,328,350-353` | Extend |
| Value kinds | literal, variable, secret, generated | `model.py:89` | Reuse |
| Secret flag | Lost through `${}` interpolation and through `set_variable` | `engine.py:328,342-348` | Extend (bug) |
| Component secrets | Preflight and the agent payload look at the top-level definition only | `service.py:159-163`, `routes.py:2744,2760` | Extend (bug) |
| Datasets | Run-level rows and loop `rows` mode | `worker.py:161-165`, `engine.py:260-268` | Reuse |
| Editor | Palette, inspector, drag and drop, undo/redo; three views | `studio.js:1382-1808` | Extend |
| Variable picker | Lists test parameters only | `studio.js:1668,1672` | Extend |
| Canvas | React 18 + @xyflow/react vendored as an IIFE, mounted only into `#fb-canvas`, read-only | `static/index.html:13-15,3867-3870`, `flow-canvas-react.js:179-220` | Reuse (labels only) |
| Unknown action in the UI | Raw action string as label, `•` icon, no warning | `studio.js:1406-1416`, `flow-canvas-react.js:32-46` | Extend |
| Approval | From IN_REVIEW, by a second person, at least one assertion, no `todo` | `routes.py:926-973` | Reuse |
| Permissions | `author_automation`, `run_automation`, `approve_automation`, `manage_automation_environments` | `core/rbac.py:31-51` | Reuse |
| Step records | `studio_run_steps`; no column for a request or response | `store.py:215-239,1229-1240` | **Extend** (`detail_json`) |
| Evidence files | JPEG only, masked; served as `image/jpeg`; 90-day manual purge | `playwright_driver.py:285-293`, `routes.py:1463-1468,2961-2976` | Reuse |
| Run timeline | `stRunDetail`; one row per step | `studio.js:2210-2255` | Extend |

Every place that lists actions, and so must learn a new one: `model.py:55` (table),
`routes.py:268-278` (meta), `routes.py:1798-1806` (panel), `normalizer.py:202,254,275,315`,
`migration.py:48-59`, `model.py:118-123,301-320`, `agents.py:264,284`, and in the UI
`studio.js:62-70` (icons), `:1382-1388` (palette), `:1397-1404` (templates), `:1412-1425`
(descriptions), `:1767-1777` (inspector).

---

## 4. C — Playback engine

| Topic | State today | Evidence | Status |
|---|---|---|---|
| Technology | Playwright, one browser, context and page per run | `playwright_driver.py:136-148` | Extend |
| Driver interface | `perform`, `condition`, `screenshot`, `close` | `engine.py:86-99` | Extend |
| Engine-run actions | Only `assert_variable` runs inside the engine; all else goes to the driver | `engine.py:435-440` | **Extend** (seam for API steps) |
| **Multiple pages** | **None.** A popup becomes a page nobody follows. No `context.on("page")` | `playwright_driver.py:148,206-215` | **Extend** |
| Host policy | `allowed_hosts` checked on navigate steps and on main-frame navigation, including popups, because the route is on the context | `playwright_driver.py:151-163,314-316` | Reuse |
| Private-network block | Every request checked on the hosted runner; off for the customer agent by design | `playwright_driver.py:71-106,160-177`, `worker.py:216-222`, `agent_cli.py:339-345` | Reuse |
| Waits | Step timeout default 15 s (UI 1–120); `wait_seconds` max 60; `while_visible` loop, 200 iterations | `engine.py:429`, `playwright_driver.py:324-327`, `model.py:84-87` | Extend |
| **Polling / wait-until** | **None** | — | **Missing** |
| Retry | Inside the step timeout for non-mutating steps; no configurable count | `playwright_driver.py:390-414` | Reuse |
| Mutating steps | Never retried, never recovered by `try`, ignore `continue_on_failure` | `engine.py:301,440,474` | Reuse |
| Verdict | No PASS without a passing assertion; BLOCKED distinct from FAILED | `engine.py:166-180` | Reuse |
| Failure classes | Derived by regex from the message text; no `failure_type` column | `agents.py:34-95`, `intelligence.py:1367-1373` | Extend (two categories) |
| Cancel and scope check | Before every step | `engine.py:383-398`, `worker.py:150-154` | Reuse |
| Queue and leases | `studio_runs`; 90 s lease; an expired lease is BLOCKED, never re-run | `store.py:1090-1168`, `worker.py:34` | Reuse |
| Customer agent | HTTP only: claim, check, steps, evidence, finish; server re-derives the verdict | `routes.py:2616-2832` | Extend (capability version) |
| **API execution** | **None** in engine or worker. `httpx` is used only by the agent control channel and the connection check | `agent_cli.py:106-131`, `routes.py:603-674` | **Missing** |
| HTTP library | `httpx==0.28.1` in both requirement files | `requirements.txt:79`, `requirements-worker.txt:11` | Reuse |
| SOAP / XML / JSON path helper | None in product code | — | **Missing** |
| Outbound pinning | `resolve_pinned_target` returns a pinned IP with Host and SNI preserved | `core/url_safety.py:115-177` | Reuse |
| Traces, video, HAR | None | — | Out of scope |
| Fixture app | `tests/fixtures/studio_app/` (login, home, invoice). No popup, no iframe | — | Extend |

---

## 5. D — Existing integrations

| Topic | State today | Evidence | Status |
|---|---|---|---|
| Integration Status Dashboard (project **Integrations** tab, Health tile) | Demo data. 23 catalogue names padded to 86 rows; exactly 3 fixed failures; no check runs; `last_checked_at` is the call time | `core/integration_status.py:1-28,51-219`, `app.py:10347-10393`, `static/portal.js:11275-11400` | Extend (Phase 5) |
| Integration readiness (Config Studio **Integrations** tab) | Real. Records extracted from design documents | `core/integration_readiness.py`, `core/config_platform/store.py:96-120`, `static/pages/config-studio.js:231-270` | Reuse |
| Connectivity check | Unauthenticated HEAD, pinned, 8 s. Any HTTP answer counts as reachable | `integration_readiness.py:31-47` | Reuse |
| Transaction result | Typed by a person, with evidence text. The only route to CONFIGURED_AND_VERIFIED | `integration_readiness.py:110-137`, `config_platform/routes.py:418-433` | Extend (automated write) |
| Results store | `verification_checks`, `check_type` `integration_connectivity` / `integration_transaction` | `store.py:230-246`, `core/verification_status.py:19-51` | Reuse |
| Unused columns | `integration_requirements.connectivity_status` / `transaction_status` are never written | `store.py:113-114` | Note |
| OIC monitoring, ESS polling, BIP, FBDI, WSDL | None. Only labels, keyword lists and estimation inputs | `core/impact_analyzer.py:116-125`, `core/design_extraction.py:360-361` | **Missing** |
| Fusion REST client | Only FSCR's vendored scripts, reachable only inside an LLM session; token directory unreadable by design | `core/fscr/session.py:1-70`, `core/fscr/session_tools.py:415-460`, `core/fscr/paths.py:44-61` | Stays separate |
| Fusion auth available | OAuth 2 PKCE (FSCR only). Basic auth only in the legacy adapter's env vars | `core/fusion_environment.py:110-168`, `automation/fusion_playwright_adapter.py:53-56` | Missing for API steps |
| Environment models | Three, unlinked: `environment_profiles`, `fusion_connections`, `studio_environments` | `core/database.py:668-692`, `config_platform/store.py:30-54`, `automation_studio/store.py:37-61` | Extend (Studio connections) |
| Studio secrets | Fernet at rest, one decrypting read, masked in records | `automation_studio/store.py:63-73,592-599,729-733`, `engine.py:457-462` | Reuse |
| Capability gate L0–L4 | Exists; Studio does not call it | `core/capability_gate.py:78-169` | Note |
| Studio ↔ integrations | No foreign key or reference in either direction | — | **Missing** (Phase 5) |
| Studio ↔ config testing | `collect_results` reads legacy run tables only, not `studio_runs` | `core/config_testing.py:96-142` | Extend |
| Polling patterns to learn from | OUTCOME_UNKNOWN and reconcile; lease expiry; job stall reaper | `core/config_execution.py:163-280`, `store.py:1160-1167`, `app.py:2207-2295` | Reference |

---

## 6. Summary

**Reuse as it is.** Pairing, token and revocation. The claim throttle. The outbox and ordered,
idempotent sync. Per-host content-script registration. Redaction on both sides. Frame paths.
Server-side locators. The single normalise and edit path. The engine walk, the verdict rules and the
mutating rules. Approval. Runner leases. The customer agent protocol. Outbound pinning.
`host_allowed`. The secret store. `httpx`.

**Extend.** One tab becomes a set of tabs. The action table gains window, API and wait entries.
The driver gains a page registry. The engine gains a seam for steps it runs itself. Step records
gain a detail block. Recording edits gain an insert. The variable picker, the secret flag and the
agent's capability report are widened. The real integration view gains automated results.

**Genuinely missing.** Any API or SOAP step. Any XML or JSON-path helper. Polling. Tab and window
listeners. A link between Studio and integration records. Any direct OIC or scheduled-process
call. A fixture with a popup or a second host.

**Docs that do not match the code.** `04-technical-architecture.md:103,187,207` describes
`switch_window`, `target.window` and `qava.step/1`; none exist. `06-roadmap.md:112` names a
`fusion_like` fixture; what was built is `tests/fixtures/studio_app/`. `09-capability-matrix.md:23,44-45`
says healing and AI root-cause are not built; both are.
