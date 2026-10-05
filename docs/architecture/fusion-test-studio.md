# Fusion Test Studio (`fusion_test_studio/`)

> Moved verbatim from CLAUDE.md on 2026-10-01 to cut per-session token load. CLAUDE.md keeps a condensed version; this file is the full reference — update it alongside the code.

**Undocumented here until 2026-09-05** — another real drift gap, same shape as
Platform Services Layer above: `fusion_test_studio/` is a substantial (29
files) standalone record-and-playback test-management module, built and
merged (`ba64823` "Merge standalone Fusion Test Studio" through later Packet
work), with zero prior mention in this file despite the Definition of Done
requiring architecture changes to be documented here.

**Deliberately isolated from the main portal** — its own `README.md` states
it explicitly: no imports from the Oracle AI Portal, no writes to
`data/portal.db` (`manager.py`/`sync_outbox.py` both hard-reject any DB path
ending in `portal.db`). Its own SQLite file defaults to
`<tempdir>/fusion-test-studio.db`, overridable via `FUSION_STUDIO_DB`. Its own
FastAPI app (`fusion_test_studio/api.py:app`) runs on a separate port (8090
by convention) via `uvicorn fusion_test_studio.api:app --port 8090` — no
watchdog/restart script exists for it (unlike the main portal's
`start_server.sh`), and it is never mounted into or imported by the main
`app.py`.

**Pipeline**: browser-extension or managed-Chromium recording
(`extension_bridge.py` / `browser_agent.py::ManagedRecorderAgent`) → semantic
normalization (`normalizer.py`, DOM events → `SemanticStep`s with ranked
`LocatorCandidate`s) → governed DRAFT→READY approval (`manager.py::TestManager`,
every step's `review_required` must be explicitly cleared before `approve_case()`
succeeds; `run_case()` refuses execution unless `READY`) → managed-browser
Playwright playback (`browser_agent.py::_ManagedBrowserPlaybackDriver`) →
suites/plans/immutable evidence reports (`reports` table has DB-level
`RAISE(ABORT,...)` triggers on UPDATE/DELETE).

**Locator resolution** (`_resolve_recorded_locator`, `browser_agent.py`) polls
a bounded timeout across the full ranked candidate bundle and succeeds only on
a unique match or exactly-one-currently-visible match — it never falls back to
`.first()` on genuine ambiguity (2+ simultaneously visible matches → fails
closed with a `RuntimeError` naming every candidate's match/visibility count).
Fixed (commit `c3ca33d`) for responsive UIs that keep duplicate desktop/mobile
DOM copies of the same element, revealing one after a menu animation.

**2026-09 hardening pass** (verified live against a real production defect,
RUN-1d81329f4306/step_005, and a real responsive site) added, all additive/
backward-compatible:
- **Action-retry hardening** (`_resolve_and_act`/`_perform_action`) — once a
  locator is uniquely resolved, the action itself (click/fill/etc.) is
  retried within the step's bounded timeout on a transient actionability
  failure (e.g. a menu-close backdrop/scrim still covering the target) — a
  distinct failure mode from locator ambiguity, found via live testing.
- **Frame identity** — `RecordingEvent`/`SemanticStep.frame_path` (ordered
  frame-index path, e.g. `"0/2"`), captured via `allFrames:true` extension
  injection, resolved at playback via chained `page.frame_locator(...)` up to
  depth 2 (fails closed with a clear error beyond that — never guessed).
- **Shadow-DOM-aware capture** — `event.composedPath()[0]` instead of
  `event.target` in both the extension's `content.js` and the managed
  recorder's `CAPTURE_SCRIPT`, fixing attribution for elements inside open
  shadow roots (closed roots remain a documented, platform-level limitation).
- **Ancestor-landmark context** (`RecordingEvent`/`SemanticStep.ancestor_context`,
  bounded to 3 entries) — used only as a deterministic, capped tie-break
  scoring bonus (`locators.py::locator_score_with_context`), never a
  standalone selector strategy; `locator_score()` itself is untouched.
- **Bounding-box/visibility snapshot** — captured but deliberately
  diagnostic-only (never fed into playback resolution or scoring — a
  different viewport at playback time makes recorded pixel positions
  incomparable to record time).
- **Normalized absolute-href candidate** — added alongside (never replacing)
  the raw recorded `href` literal, so relative/absolute drift between
  recording and playback doesn't break resolution.
- **Governed self-healing, now actually wired** — `healing.py::propose_healing()`
  previously existed but was never called anywhere outside its own tests.
  Now: when `_resolve_recorded_locator` exhausts its bounded wait and
  `ENABLE_LOCATOR_HEALING`/`FUSION_STUDIO_ENABLE_LOCATOR_HEALING` is on
  (off by default — zero behavior change unless opted in), one live-DOM
  rediscovery pass runs (`_attempt_healing`, simple deterministic text
  containment against the step's own `business_description`/`object_key` —
  no ML/fuzzy matching), and the result is handed to `propose_healing()`.
  `RUNTIME_RECOVERY` (confidence ≥0.95 and a live-unique match) may continue
  *that run only* — the step's stored candidates are never mutated by a
  runtime-only recovery. Every proposal (any disposition) is durably
  persisted to a new `locator_healing_events` table
  (`manager.py::record_healing_event()`/`pending_healing_events()`/
  `review_healing_event()`). A human approving a `REVIEW_REQUIRED` proposal
  (`POST /api/healing-events/{id}/review`, Studio UI: Healing Centre) causes
  the healed candidate to be **appended** (never replacing) the step's
  `locator_candidates` — preserving the original as locator history — and
  demotes the case `READY→DRAFT` if needed, re-arming `review_required` so a
  human must explicitly re-run `approve_case()`. A case can never silently
  return to `READY` after a healing approval. Rediscovery works within the
  step's own recorded frame too (`_frame_object()`/`_frame_scope()`, same
  depth-≤2 limit as ordinary resolution) — not main-frame-only.
- **Sensitive-action execution, previously entirely unreachable** — `SUBMIT`/
  `APPROVE`/`REJECT`/`DELETE`/`CANCEL` steps are correctly fail-closed-gated
  by `playback.py::readiness_errors()` behind an explicit
  `approved_for_sensitive_actions` flag, but that flag was never passed
  `True` anywhere in the codebase, and `_perform_action` had no handler for
  any of the five actions — so a governed, fully-approved sensitive-action
  test case could never actually execute even once. Fixed: `_perform_action`
  now treats them as a click on the recorded control (they are mechanically
  a click; the governance is the separate readiness gate, unchanged).
  `approved_for_sensitive_actions` is threaded end-to-end —
  `ManagedRecorderAgent.playback()` → `POST /api/cases/{id}/execute` and
  `POST /api/plans/{id}/runs`' new `confirm_sensitive_actions` query
  param/body field (default `False` — no behavior change unless the caller
  explicitly opts in per execution). `GET /api/cases/{id}/readiness` also
  gained `has_sensitive_actions` so a caller (UI) can decide whether to
  prompt for confirmation before executing.

`static/studio.js`'s run flow checks `GET .../readiness?confirm_sensitive_actions=true`'s
new `has_sensitive_actions` field before executing and prompts for an explicit
confirmation if the test contains one, only then passing
`confirm_sensitive_actions=true` to the execute call.

**Known limitations, this pass**: closed-shadow-DOM traversal beyond the
click-target fix itself; iframe nesting depth >2 (capture records the full
path, playback fails closed with a reviewable error, for both ordinary
resolution and healing rediscovery); no visual/pixel diffing; `page_url`/
ancestor-context never influence scoring outside the opt-in
healing-rediscovery path.

**2026-09 record & playback UX hardening pass** — a full 3-agent UX
evaluation (recording flow, review/playback flow, real-Oracle-Fusion locator
reliability) found the *engine* (above) had pulled ahead of the surrounding
*product experience*. Nine additive, backward-compatible units closed the
highest-leverage gaps:
- **Screenshot evidence, previously nonexistent** — the UI already claimed
  "Evidence policy: Recorded runs only," but `StepResult` had no screenshot/
  timing field at all. `StepResult` gained `screenshot_path`/`duration_ms`
  (both `Optional`, default `None`); every playback step (pass or fail) now
  gets a best-effort `page.screenshot()` into a per-driver-instance folder
  under `EVIDENCE_ROOT` (tempdir default, `FUSION_STUDIO_EVIDENCE_DIR`
  override), served via a new path-traversal-checked `GET
  /api/evidence/{relative_path}` route.
- **Review/run UX now uses data the backend already computed** —
  `static/studio.js`'s run results render a full per-step table (status/
  message/duration/screenshot) instead of only the first failure; the review
  screen shows a live readiness checklist computed from the in-memory draft
  as steps are checked off (not only a pre-run `confirm()` gate); a "Mark all
  steps reviewed" bulk action; Healing Centre shows a real before/after
  locator diff plus where it was found. This also surfaced a real gap:
  `HealingProposal.page_url`/`ancestor_context` existed on
  `record_healing_event()`'s signature but nothing ever populated them —
  fixed by adding them to `HealingProposal` itself (additive/defaulted) and
  threading them from `_attempt_healing`'s live rediscovery through to
  storage.
- **Actionable error hints** — `ExtensionBridgeError` gained an optional
  `hint` field for the small, enumerable set of recoverable causes (expired
  pairing code, unauthorized session, recording unavailable, event limit,
  empty recording). Wire-compatible: `HTTPException` detail stays a plain
  string unless a hint is attached, in which case it becomes
  `{message, hint}`; both frontend error paths (`studio.js`'s `apiJson`, the
  extension's `service-worker.js api()`) combine them into one string,
  unchanged when there's no hint.
- **Recording overlay: undo, drag, badge** — capture is now debounced 600ms
  before flushing to the server (was: flushed immediately), giving a real
  window for a new `DELETE_LAST_EVENT` message to pop a misclick before it's
  ever sent (only ever pops a still-buffered event — an already-flushed one
  is corrected via the existing post-hoc Studio review edit, never
  retroactively deleted). The overlay is now draggable, position persisted
  per-origin in `chrome.storage.local`. `chrome.action.setBadgeText` shows
  "REC" while recording, clearing on finish. All three verified against the
  real unpacked extension via Playwright (`launch_persistent_context` +
  `--load-extension`, the existing opt-in `RUN_EXTENSION_TESTS` harness) —
  including a real bug caught live: the drag listener was only bound on the
  overlay's first creation, but its `innerHTML` (and therefore its header
  element) is rebuilt on every re-render, so dragging silently stopped
  working after the very next captured action; fixed by rebinding every
  render, matching how every other overlay button handler already works.
- **Live action preview during recording** — the overlay shows the last 3
  captured actions in readable form ("Navigate to example.com", "Select
  Submit Order") instead of only a running count, using the same phrasing
  table as `normalizer.py::ACTION_DESCRIPTIONS`. Only the target's name/
  label is ever shown, never an entered value. This is the first place
  page-authored text is rendered into the overlay's `innerHTML`, so it's now
  HTML-escaped — a real XSS surface the count-only overlay never had,
  verified via a live element with markup in its accessible name.
- **Healing rediscovery survives routine label rewording** —
  `_attempt_healing`'s plausibility filter required a live element's ENTIRE
  name to appear as a literal substring of the recorded
  `business_description`/`object_key`; a one-word rewording ("Submit Order"
  → "Submit the Order") broke matching outright, with zero audit trail.
  `locators.py::text_similarity()` adds deterministic, bounded token-overlap
  (Jaccard) plausibility — explicitly **not** ML/embedding-based or fuzzy
  edit-distance — as an OR alongside (never replacing) exact substring
  containment. `propose_healing()`'s confidence thresholds are completely
  unchanged; this only widens what gets a chance to be scored.
- **Row/cell-aware locator strategy** — addresses the ADF/Redwood
  dynamic-row-id gap: a cell's own control (an inline Edit/Delete link) often
  has no stable identity, and every row repeats the same control with an
  identical accessible name, making role/text candidates genuinely
  ambiguous, not just low-confidence. A new `row_cell` candidate activates
  when the recorded element sits inside a row ancestor (`tr`,
  `[role="row"]`, or `[data-oj-subid]`) that itself carries a known stable
  attribute (`data-oj-subid`/`data-testid`/`data-test-id`/
  `data-automation-id`/`id`) — scoped to that attribute plus the target's
  position among the row's direct children. Fails closed by design: a
  text-derived row key (e.g. a customer name) is deliberately never used,
  since row text legitimately differs between recording and playback
  environments. `RecordingEvent`/`SemanticStep.row_context` (additive,
  validated, defaulted `None`) threaded identically through the extension,
  managed-recorder, and normalizer paths. Verified both via a Playwright
  fixture (three identically-named "Edit" buttons across three table rows,
  genuinely ambiguous via role/text alone, correctly disambiguated via
  `row_cell`) and live through the real extension end-to-end.
- **Data-driven (parameterized) execution, previously a name with no
  engine** — `ValueBinding.classification == "VARIABLE"` existed since the
  initial hardening pass but nothing resolved it. `playback.py::run_flow()`
  gained an optional `data_table` param: each `VARIABLE` step's value is
  looked up by its `reference` from the current row, and the flow runs once
  per row against the same browser session. A row missing a referenced
  variable fails that row closed (`status: "ERROR"`) without aborting the
  rest of the run. Every caller that omits `data_table` gets the exact same
  single-flat-result shape as before; the data-driven path returns a new
  top-level `rows` list instead, so the two shapes are never ambiguous.
  Wired into `POST /api/plans/{id}/runs`' `RunIn.data_table` (capped at 200
  rows) — deliberately not the single-case ad-hoc execute route, which takes
  query params only and has no natural home for a row-list body.
- **Bounded run-level retry, narrowly scoped** — extends the existing
  step-level action-retry (within `_resolve_and_act`) with a run-level retry
  for a Playwright `TimeoutError` on the run's **very first step only**,
  labeled `auto_retried` in the result. Deliberately narrow as a safety
  constraint: nothing else has executed yet at that point, so a retry can
  never double-execute a side-effecting step already completed further into
  the flow (a `SUBMIT` that already fired, a row already created) — a
  transient failure later in the flow is never retried at the run level.
  Classification is an ALLOWlist (`{"TimeoutError"}`), not a denylist:
  `RuntimeError` covers both a genuinely-ambiguous locator (retrying won't
  help) and structural/config errors that retrying would just repeat;
  `AssertionError`/`SecurityPolicyError` are real logic/policy failures,
  never retried at any position.

**Known limitations, this pass**: no drag-and-drop or multi-select step
type **(closed — see the 2026-09 drag-and-drop & multi-select pass below)**
(both common in Fusion — Kanban-style approval boards, multi-row bulk
actions — neither has an `ALLOWED_ACTIONS` entry); no visual/pixel
regression diffing (still, as above); closed-shadow-DOM traversal and
iframe depth >2 (still, as above); no cross-browser or parallel execution
(Playwright/Chromium only, single-threaded); no CI/scheduling integration
(standalone FastAPI app, no webhook/cron trigger); no environment-variable
substitution wired at the contract level (the `ENVIRONMENT_VALUE`
classification exists but nothing resolves it, unlike `VARIABLE` above); the
row-context attribute allowlist doesn't filter out a dynamic-looking row
`id` the way `locators.py::DYNAMIC_ID_RE` does for a plain element `id` — a
dynamic row key just wastes one candidate-resolution attempt rather than
causing incorrect behavior, but isn't as robust as it could be. All logged
as real gaps from the UX evaluation, not attempted in this pass to keep it
scoped — see `.claude/plans/crystalline-drifting-sloth.md` for the full
evaluation and the explicit backlog.

**2026-09 drag-and-drop & multi-select step-type pass** — the first backlog
item from the UX hardening pass above. Both step types were previously
impossible to record or play back at all (`ALLOWED_ACTIONS` had no entry for
either). Seven additive units:

- **Schema** — `SemanticStep` gains `target_locator_candidates` (the
  `DRAG_AND_DROP` drop target; `locator_candidates` continues to mean the
  drag source) and `additional_targets` (a list of locator-candidate bundles,
  one per `MULTI_SELECT` element after the first). `RecordingEvent` gains a
  `target_role`/`target_name`/`target_label`/`target_attributes` quartet used
  only by `DRAG_AND_DROP` capture. Every field defaults empty, so existing
  single-target steps and stored flows round-trip unchanged; a fail-closed
  cross-check rejects the new fields being populated on the wrong action.
- **Extension capture** (`content.js`) — new `dragstart`/`drop`/`dragend`
  listeners paired via a single module-scoped slot (HTML5 drag is
  one-at-a-time per spec). A cancelled drag (`dragstart` → `dragend`, no
  `drop`) sends nothing — fail-closed. Captures **native HTML5
  drag-and-drop only** (a `draggable` element plus native events); Oracle
  Redwood's `oj-list-view`/table row-reorder generally use native DnD, but a
  custom pointer/mousedown-based drag simulation is not captured — a known,
  documented gap, not attempted via pointer-event simulation. `MULTI_SELECT`
  has no dedicated capture: it's synthesized post-hoc (see below), so
  `content.js` needed no new listener for it.
- **Playback** (`browser_agent.py`) — `_resolve_and_drag()` resolves source
  then target within one shared step timeout (not doubled), naming which
  side failed on error, and never calls Playwright's native `drag_to()`
  unless both resolved. `_resolve_and_multi_select()` resolves **all** N
  locators in a read-only first pass before clicking any of them — a
  resolution failure partway through means zero clicks happened, never a
  partial selection (worse than none for a caller about to fire a bulk
  DELETE/APPROVE on whatever ended up selected).
- **Healing, both sides of a drag** — `HealingProposal`/`propose_healing()`
  gain a `side` param (`"source"` default, `"target"` for a drop-target
  failure) — audit/routing metadata only, never affects confidence or
  disposition. `_resolve_and_drag()` owns its own healing fallback for
  either side; `manager.py`'s `locator_healing_events` table gains a `side`
  column (migrated, defaulted `'source'`) and `review_healing_event()`
  branches on it to append an approved candidate into the correct locator
  field (`locator_candidates` vs. `target_locator_candidates`), never the
  wrong one. `MULTI_SELECT` gets no healing wrapping at all — a larger,
  separate scope decision not attempted here (see backlog below).
- **Multi-select is a post-hoc Studio merge, not live-captured** — during
  recording, each checkbox click is an ordinary `CLICK` step (zero
  extension changes for capture). In Studio review, selecting 2+ contiguous
  `CLICK` steps and clicking "Combine into multi-select"
  (`TestManager.combine_into_multi_select()`, `POST
  /api/cases/{case_id}/combine-multi-select`) merges them into one
  `MULTI_SELECT` step, demoting `READY`→`DRAFT` the same way healing
  approval already does. Deliberately **terminal**: a selection containing
  any non-`CLICK` step — including an existing `MULTI_SELECT` step — is
  rejected outright; to change a selection, delete and re-combine from
  scratch rather than adding a second, incremental-mutation code path. The
  Studio checkbox/button gating is convenience only; the manager call is
  the actual enforcement, same principle `readiness_errors()` already
  applies to the Run button.

**Known limitations, this pass**: multi-select healing is out of scope
(drag-and-drop healing covers both sides, but a multi-select's several
independent targets are not — logged, not attempted); drag-and-drop capture
is native-HTML5-only, a custom pointer-based drag simulation is not
captured; a `MULTI_SELECT` merge cannot be extended or un-merged in place
(delete and re-combine instead); every other backlog item from the 2026-09
UX hardening pass above **(iframe depth and cross-browser playback closed —
see the pass immediately below; closed-shadow-DOM and the ADF locator
library backlog items were investigated and dropped — see the same pass)**
(visual/pixel regression diffing, parallel execution, CI integration,
environment-variable substitution) remains open and unattempted.

**2026-09 iframe depth, closed-shadow investigation, and cross-browser
playback pass** — three of four originally-requested backlog items; the
fourth (full ADF component-aware locator library) was investigated and
dropped before any code was written — see below.

- **Iframe depth cap raised, 2 → `MAX_FRAME_DEPTH = 5`** — the "2" turned
  out to be an arbitrary constant on the *playback side only*
  (`browser_agent.py`'s `_frame_scope()`/`_frame_object()`); capture
  (`content.js`, `CAPTURE_SCRIPT`) and `contracts.py`'s `FRAME_PATH_RE`
  already recorded/accepted arbitrary depth, and nothing in Playwright's
  `FrameLocator` structurally breaks past depth 2 — confirmed by raising the
  cap and resolving a real 3-level-nested-iframe fixture that previously
  failed. `MAX_FRAME_DEPTH` is a named module constant now, not a bare
  literal, kept bounded (not unbounded) to preserve the existing
  fail-closed behavior for a pathological or malformed `frame_path`.
- **Closed-shadow-DOM: investigated, corrected, and dropped — not just
  "hard," genuinely undetectable.** The original plan for this item assumed
  `composedPath()[0]` still exposes the true element inside a *closed*
  shadow root (only `.shadowRoot` being access-restricted). Direct testing
  against real Chromium disproved this: for a closed root, **both**
  `event.target` and `composedPath()[0]` retarget to the shadow host —
  identical to how a plain element with no shadow root at all looks from
  outside. There is no standard DOM API that distinguishes "this host just
  silently ate a click meant for its closed-shadow internals" from "this
  was an ordinary non-interactive click" — closed mode is designed to make
  exactly that distinction unavailable. A heuristic (e.g. custom-element-tag
  detection) was considered and explicitly rejected — it would produce
  false positives on ordinary non-interactive clicks, conflicting with this
  tool's consistent no-fuzzy-matching standard for anything user-facing.
  Today's actual behavior (the host usually doesn't match capture selectors,
  so nothing is captured, silently) is already the least-bad available
  outcome; no code change was made. Do not re-attempt a
  `composedPath()`/`getRootNode()`-based detection approach in a future
  pass — it has been tried and conclusively disproven, not merely
  deprioritized.
- **Cross-browser playback (Firefox/WebKit), scoped to execution only** —
  `_ManagedBrowserPlaybackDriver` gained a `browser_type` param
  (`"chromium"` default) launching via `getattr(runtime, browser_type)`;
  nothing in the driver relied on a Chromium-only API, confirmed by running
  real recorded-click playback against all three engines. Deliberately
  **not** applied to `ManagedRecorderAgent`'s own recording path (still
  Chromium-only, matching the also-Chrome-only extension recording path) —
  recording is about building good locators against one reference browser,
  not exercising cross-browser compatibility. Threaded through as an
  execution-time parameter (`POST .../execute`'s `browser` query param,
  `RunIn.browser`), the same pattern `headless` already uses — not a new
  `contracts.py` schema field, since browser choice is a property of one
  run, not of the recorded test itself.
- **Full ADF component-aware locator library — dropped before
  implementation.** Research found no real Oracle ADF/Redwood/OJET
  component taxonomy anywhere in this repo (`data/oracle_taxonomy.json` is
  a business-process taxonomy, not a UI-component one), and no
  currently-documented locator pain point left unaddressed beyond what
  `row_cell` (dynamic rows) and the drag-and-drop pass (native-only
  capture) already cover — no LOV-popup/tab-strip/accordion/date-picker gap
  is named anywhere in code comments or this file. Building a "library"
  without a real Oracle document to ground new component types in would
  mean inventing behavior — the opposite of how every existing locator
  strategy here was built. If a real, named Oracle Redwood component starts
  causing locator failures, scope a strategy for that specific component
  the same way `row_cell` was built (a new candidate in
  `build_locator_candidates()`, scored to fit the existing stability/
  uniqueness/readability weighting) — not a speculative general "library."

**Known limitations, this pass**: parallel execution (today every run
funnels through one single-threaded background `RecorderWorker` holding
one shared `ManagedRecorderAgent` instance, fully serialized — a
worker-pool restructure, not a small change, deliberately deferred to its
own future pass rather than bundled here) and a Studio UI browser-select
control (cross-browser playback is API/engine-only this pass) both remain
open. Closed-shadow-DOM and the ADF locator library are not "open" in the
usual sense — see above, both were actively investigated and found not
worth attempting, not merely skipped for time.

**2026-09 enterprise hardening pass** — three parallel research passes
(reliability/concurrency, security/multi-tenancy, observability/UX) audited
the whole record/playback pipeline against what a real QA/engineering org
running this daily against production Oracle Fusion environments actually
needs, cross-checked against every prior pass above so nothing already
fixed was re-flagged. Found: **zero authentication anywhere** (`project`
was a client-supplied free-text string with no tenant binding — anyone
reaching port 8090 could read/execute/approve/publish anything), no audit
trail, a plaintext-credential gap unique to the managed-recorder's capture
path, an unbounded worker queue with no backpressure, a genuinely-hung
Playwright call capable of wedging the single shared worker forever with no
recovery, zero logging in any production code path, a hardcoded `/health`
stub, unbounded evidence-screenshot growth, and no cap on `flow.steps`.
Closed with ten additive units:

- **Auth & RBAC** (`fusion_test_studio/auth.py`, new) — a self-contained
  API-key + 3-tier role model (`viewer < operator < admin`), deliberately
  *not* JWT/session-based: this standalone module has no user directory of
  its own, and `DESIGN.md` already names bridging to the main portal's
  `core/auth.py`/`core/rbac.py` as deliberate future integration work, not
  something to improvise here. `FUSION_STUDIO_API_KEYS` (`key:role:actor_name`
  triples, comma-separated) is parsed once at import; **fails closed** — every
  gated route returns 401 if the variable is unset, matching the existing
  `if not ALLOWED_RECORDING_HOSTS: raise HTTPException(503,...)` philosophy
  rather than silently allowing everything through. `require_role(min_role)`
  is a FastAPI dependency on every route in `api.py` except `GET /health`
  and the extension's own pairing-derived bearer-token routes (`claim`/
  `append_events`/`finish` — already single-use/expiring/scoped, a different,
  already-reasonable device-auth mechanism, not a human operator).
  `POST /api/extension/pairings` (creating a pairing code, a human/Studio
  action) is now operator-gated, closing the "anyone can mint a pairing for
  any project" hole. `ReportIn.approved_by`/`HealingReviewIn.reviewer` stay
  in the request models for wire compatibility, but the value actually
  **stored** is always the authenticated actor's name, never the
  client-supplied string.
- **Audit trail** (`manager.py`) — new append-only `audit_log` table (same
  `RAISE(ABORT,...)` immutability-trigger pattern as `reports`):
  `record_audit_event()`/`audit_events()`, called from `api.py` after every
  state-changing route (case create/update/approve/combine, execute/run,
  healing review, publish, evidence prune). `GET /api/audit?project=...`
  (admin-only) lists a project's trail.
- **Credential-capture parity fix** (`browser_agent.py`'s `CAPTURE_SCRIPT`)
  — the managed-recorder's own `change` listener now nulls an
  `input[type="password"]`'s value at the source, exactly matching the
  browser extension's `content.js`, which already did this. `_capture()`
  still classifies the field `SENSITIVE_REDACTED` from `field_type` even
  though no value was ever sent, so the audit signal survives — only the
  plaintext leak is closed, not the reviewability of "this step touched a
  secret."
- **Worker resilience** (`agent_runtime.py`, rewritten) — `RecorderWorker`
  gains a **generation** concept. Python threads can't be forcibly killed,
  so a genuinely wedged Playwright call can never be interrupted; the fix
  stops routing new work to a worker that has proven itself stuck rather
  than trying to un-stick it. Bounded `queue.Queue(maxsize=25)`; `call()`
  raises `WorkerBusyError` (→ 503) on `queue.Full` instead of an unbounded
  wait. On a `concurrent.futures.TimeoutError`, the worker checks whether
  the generation that call was queued against is still active and, if so,
  atomically swaps in a fresh queue/thread/`ManagedRecorderAgent` — every
  *subsequent* call is served immediately by the new generation. The old,
  stuck thread (and its now-orphaned browser instance) is abandoned rather
  than allowed to block the whole app forever. Not true parallelism — a
  single wedged call now costs one abandoned thread, not a permanent
  outage. `status_snapshot()` (`{generation, queue_depth, last_error,
  last_error_at}`) backs the real `/health` below.
- **Clean state on a partial recording-start failure** (`browser_agent.py`)
  — `ManagedRecorderAgent.start()` now resets fully (via the existing
  `close()`) on any setup-time exception; previously a partial failure left
  `self._session_id` set, and the existing "another recording is already
  active" guard then permanently locked out all future recording for the
  life of the process.
- **Structured logging + real health** (`fusion_test_studio/logging_config.py`,
  new) — a self-contained JSON logger (deliberately not importing
  `core.logging_config`, matching this module's existing intentional
  isolation from the main portal), same `ts/level/logger/msg` line shape as
  the portal's production format. Logged at recording start/finish/error,
  playback start/finish/error, and every busy/timeout path below. `GET
  /health` now returns `{"status": "ok"|"degraded", "db": bool, "worker":
  {...}}` — a real DB reachability check plus the worker's
  `status_snapshot()` — instead of a hardcoded literal. A global
  `@app.exception_handler(Exception)` guarantees every unanticipated
  exception still returns `{"detail": {"message": "internal error",
  "error_id": "..."}}`, never a raw traceback, logged with the same
  `error_id` for correlation.
- **Evidence retention & payload limits** — `browser_agent.py::prune_evidence()`
  deletes per-run screenshot directories older than
  `FUSION_STUDIO_EVIDENCE_RETENTION_DAYS` (default 30); `POST
  /api/admin/evidence/prune` (admin-only) triggers it on demand, audited.
  `contracts.py`'s `FlowDefinition.validate()` gained `MAX_STEPS_PER_FLOW =
  500` — a named, generous bound (no real Fusion flow approaches this),
  fail-closed the same way every other bound in that module already works.
- **Rate limiting** (`fusion_test_studio/ratelimit.py`, new) — a small
  in-memory token-bucket (no shared Redis — this is correctly a
  single-process app, since `RecorderWorker` itself only makes sense with
  exactly one), keyed by the authenticated actor's key (IP for the few
  pre-auth routes). `FUSION_STUDIO_RATE_LIMIT_RPM` (default 120); exceeding
  it returns 429.
- **SQLite concurrency tuning** (`manager.py`) — `PRAGMA journal_mode=WAL`
  (set once at `__init__`) and `PRAGMA busy_timeout=15000` (up from the 5s
  driver default) reduce (not eliminate) `database is locked` risk under
  concurrent writers hitting `combine_into_multi_select`/
  `review_healing_event`'s `BEGIN IMMEDIATE` sections;
  `sqlite3.OperationalError` is now also caught at the specific routes that
  can raise it, alongside `WorkerBusyError`/`concurrent.futures.TimeoutError`
  (a `_BUSY_EXCEPTIONS` tuple in `api.py`) → a clear 503, not an
  unstructured 500.
- **Studio UI carries the new auth requirement** — `static/studio.js` gates
  app bootstrap on `ensureApiKey()`, a real `<dialog>` (reusing the same
  pattern every other Studio dialog already uses, never a blocking native
  `prompt()`) that stores the entered key in `localStorage` and attaches
  `Authorization: Bearer <key>` to every request via a `fetchApi()` wrapper.
  `dev_server.sh` exports its own clearly-labeled local dev key so local
  iteration needs no extra setup; a real deployment always sets its own
  `FUSION_STUDIO_API_KEYS`. The opt-in real-extension test harness
  (`test_extension_runtime.py`) pre-seeds `localStorage` via
  `context.add_init_script()` so it never hits the sign-in dialog, and its
  raw `urllib.request` calls to `/api/extension/pairings` now carry the
  same dev key.

**Known limitations, this pass**: still one process / one `RecorderWorker`
— hardened against a single stuck call, not immune to genuine load (a real
capacity ceiling remains; true horizontal/multi-process execution is
unchanged from the prior pass's own backlog). No portal SSO/JWT bridge —
this pass's API-key/role model is this module's own boundary, a deliberate
scope decision (see `DESIGN.md`), not a shortcut around building real
shared identity. No frontend pagination/search UI for 500+ cases (the
backend already supports `q`/`tag` search — wiring it into the UI, plus
list pagination, is a separate frontend effort). No case export/import
wiring (`package.py`/`integration.py` already have signed export primitives
with zero routes/UI calling them) and no case version history/diff
(`revision` remains optimistic-concurrency-only, no prior-revision
storage) — both real, separately-scoped features, not attempted here.
