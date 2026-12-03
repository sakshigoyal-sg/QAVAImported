# 17 — Eight-role design review

**Date:** 2026-11-15.

**Branch:** `studio-unified-automation`.

**Scope:** a structured review of the unified UI + API + multi-tab + integration work from the
eight specialist perspectives named in the assignment. Each section gives findings from the
repository inspection ([`16`](16-unified-automation-architecture-map.md)), the decisions the
approved plan takes, the risks, and the questions only the product owner can answer.

**Headcount, to confirm.** The assignment says "six-member team" and then names eight roles. This
review covers all eight. Whether the team is six people covering eight roles, or eight people, needs
confirming by the product owner.

**How to read it.** "Exists" means it is in the code today. "Planned" means it is in the approved
plan and not built. Nothing here claims a capability that is not built.

---

## Role 1 — QA Architect

**Findings**
- The engine's quality rules are sound and worth keeping: no pass without a passing check, no
  silent skip, no retry of a data-changing step, recovery never upgrades a verdict
  (`engine.py:7-24`).
- The step model has no window, API or polling action (`model.py:55-83`). A popup is lost at
  playback because the driver holds one page (`playwright_driver.py:148`).
- There is no configurable retry count and no wait longer than a step timeout (`engine.py:429`).
- A secret loses its secret flag when it passes through `${}` or `set_variable`
  (`engine.py:328,342-348`). That matters once tokens flow between API steps.

**Decisions**
- One canonical model. Window, API and wait steps are entries in the same action table and run in
  the same engine walk. Schema stays `qava.flow/1`.
- `assert_response` is a real assertion, so an API-only test can pass and a UI test with only an
  API check is verified.
- Non-read HTTP methods are mutating by default and inherit every existing mutating rule.
- A new `until` loop for waiting, bounded by time and by the existing 200-iteration cap.
- Request and response evidence stored per step, masked.

**Risks**
- Record and playback can drift on window order: aliases are assigned by opening order. A page that
  opens two popups in a different order on replay would mis-bind. Mitigation: optional URL or title
  hint on `wait_for_window`.
- Long polls hold a runner slot for up to 30 minutes.

**Open questions**
- Should an API response with status 4xx or 5xx fail the request step by default, or only when an
  `assert_response` says so? The plan chooses the second; some teams expect the first.
- Is 30 minutes the right ceiling for one wait?

---

## Role 2 — Product Manager

**Findings**
- The existing competitive documents have no row for API or integration testing and do not
  mention Panaya (`02-competitive-matrix.md`, `10-opkey-mapping.md`).
- Vendor material reviewed for this pass is in [`19-competitive-scope.md`](19-competitive-scope.md).
  Opkey documents REST and SOAP testing and window-switch keywords. Panaya's and Winfo's public
  pages describe UI recording; API-level steps are not confirmed from official sources.
- QAVA's distinct strength remains the release-impact → regression lineage
  (`10-opkey-mapping.md:24`). Integration-aware tests extend that story rather than replace it.

**Decisions**
- Scope is the smallest set that makes an Oracle end-to-end process testable: follow a popup, call
  an API between UI steps, wait for a background process, show the result on the integration view.
- Explicitly out: load testing, traces and video, a network-sniffing recorder, a second repository
  for API tests, a hosted multi-customer Fusion OAuth model.
- Phases, each with tests and a report: model → windows → API → waiting → integration view →
  recorder completeness.

**Risks**
- Feature duplication with the legacy `automation` page and the demo Integrations tab confuses the
  story. Phase 5 makes the tab real where real records exist.
- Oracle helper actions cannot be proven without a pod. They ship labelled NOT VERIFIED.

**Open questions**
- Which process is the reference demo: P2P or O2C?
- Is the demo Integrations data still wanted for demo accounts, or should it be retired?
- Acceptance criteria were not in the pasted brief (it stops at Role 8). The plan proposes them;
  please confirm or replace.

---

## Role 3 — Oracle Fusion Technical Architect

**Findings**
- Fusion opens popups and new tabs for reports, attachments, approvals and some Redwood drill-downs.
  The recorder ignores every tab but the first (`background.js:167,171`).
- Frames are handled by index path (`content.js:89-96`, `playwright_driver.py:206-215`). The two
  sides index slightly differently; this is a known fragility, not changed here.
- Closed shadow roots are not recordable (extension README:94-95).
- No sign-in mode other than a form login is implemented in the driver, although `sso_oidc` and
  `manual_session` are accepted as settings (`routes.py:423`, `playwright_driver.py:481-523`).
- QAVA has no directly callable Fusion REST client. FSCR's client runs only inside an LLM session,
  with its token directory deliberately unreadable (`core/fscr/session_tools.py:415-460`).
- Nothing calls OIC monitoring or a scheduled-process status service today.

**Decisions**
- API steps use their own connections, defined per Studio environment, with basic, bearer, API-key
  or OAuth client-credentials authentication. FSCR tokens are not reused.
- Scheduled-process and OIC waits are adapter actions that expand into ordinary request and poll
  steps. Endpoint paths come from Oracle's REST documentation at build time. **To verify against
  Oracle documentation and a real pod; none are asserted here.**
- SOAP is an envelope template with variables, parsed safely. No SOAP framework.

**Risks**
- Many Fusion pods sit behind single sign-on with multi-factor authentication. API basic auth may
  be disabled by customer policy; OAuth client credentials then need an identity-domain application
  that the customer must create.
- Session timeouts during a long wait can sign the browser out. The step after the wait may need a
  fresh sign-in.
- Redwood pages re-render; a popup can be replaced by an in-page drawer between releases, which
  breaks a recorded `wait_for_window`.

**Open questions**
- Which authentication will the first real pod allow for REST: basic, or OAuth only?
- Is there an OIC instance available for verification, and with what role?

---

## Role 4 — Oracle Functional Architect

**Findings**
- Studio already models requirements of kind `integration` and test types `integration` and
  `end_to_end` (`intelligence.py:60-61`), and marks coverage PARTIAL when an integration test is
  not linked (`intelligence.py:1188-1189`). It cannot yet run one.
- Real integration records exist per project, extracted from design documents
  (`integration_requirements`). Their transaction result is typed in by a person.

**Where each kind of check belongs.** UI = what the user does and sees. API = confirm the record
the system holds. Integration = confirm the hand-off to another system or a background process
completed. Any specific Oracle REST resource is **to verify against Oracle documentation**; none
is named here.

| Process | UI checks | API checks | Integration and wait checks |
|---|---|---|---|
| **Order to Cash** | Create order, submit, see confirmation; later open the invoice and the receipt screens | Read the order back: status, lines, holds. Read the invoice: amount, status | Wait until fulfilment and invoicing background processes finish. Confirm the order reached the warehouse or shipping system and the shipment came back. Confirm the receipt posting to the ledger |
| **Procure to Pay** | Raise requisition, approve (often a second window), create receipt, enter or match invoice | Read requisition, purchase order and invoice: numbers, status, match status | Wait until the purchase order is generated after approval. Confirm the order was communicated to the supplier system. Wait for payment process completion. Confirm the bank or payment file hand-off |
| **Record to Report** | Enter and post a journal, open the inquiry or report (frequently a new tab) | Read journal status and balances | Wait until posting and any import process finishes. Confirm inbound file-based loads were accepted and outbound extracts produced |
| **Hire to Retire** | Hire a worker, change assignment, terminate; view the person record | Read the worker, assignment and status back | Wait until data loads or extracts finish. Confirm downstream payroll, benefits or identity systems received the change |

**Meaningful end-to-end assertions**
- The business document number created in the UI is found through the API with the expected status.
- A background process reached a final state, and that state is success.
- An amount or quantity survives the hand-off unchanged.
- A negative path: a rejected or held document does **not** reach the next system.

**Decisions**
- The `until` loop stops on any final state; the check after it decides pass or fail. A process
  that errors fails fast.
- A test can be linked to an integration record, so a passing run updates the real integration
  view (Phase 5).

**Risks**
- Shared test pods: another tester's data or a scheduled job can change status between steps.
- Some processes are approval-driven and need a second user; that needs a second sign-in in the
  same test.

**Open questions**
- Which two processes should be the first verified examples?
- Are test users with the needed roles (requester, approver, payables) available on the pod?

---

## Role 5 — Business Analyst

**Findings**
- A tester cannot add any step during recording except a picker check (`normalizer.py:175-227`).
- The variable picker offers only test parameters, not values captured earlier in the test
  (`studio.js:1668,1672`).
- Failure reasons are derived from message wording (`agents.py:34-95`), so new step types need
  messages written in plain terms.

**Decisions**
- "Add step" in the recorder panel and the portal Record view: API request, Wait until, Check.
- The API step form is the same in the recorder and in the Flow Builder.
- "Send test request" runs the call against a DEV or TEST environment and shows the response. The
  tester clicks a field in that response to create a check or a variable. No path syntax to learn.
- Variables captured earlier in the test appear in every value picker, with where they came from.
- Messages in business terms: "The API answered 404 Not Found", "The process did not finish within
  15 minutes", "The new window did not open".

**Risks**
- An API step asks for things a business tester may not know: connection, method, path. Mitigation:
  connections are set up once by an administrator; the tester picks one by name.
- Clicking a field in one sample response can produce a path that does not hold for other data
  (for example, the first item in a list).

**Open questions**
- Who owns connections: the project administrator or a platform administrator?
- Should testers be allowed to send a test request that changes data, or only read requests?

---

## Role 6 — Development Architect

**Findings**
- Extension-to-server transport is solid: ordered, idempotent, restart-safe for data
  (`background.js:46-97`, `store.py:1494-1508`). Its retry timer is not restart-safe
  (`background.js:92`).
- The engine has a single clean seam where a step can run without the browser
  (`engine.py:435-440`).
- Outbound requests elsewhere in QAVA all use address pinning and no redirects
  (`core/url_safety.py:127-177`).
- `httpx` is in both requirement files, so an API step can run on the customer agent
  (`requirements-worker.txt:11`).
- Three environment models exist and are not linked (`environment_profiles`, `fusion_connections`,
  `studio_environments`).
- Two real bugs found: the wildcard-host mismatch in the worker (`background.js:110-112`), and
  component secrets missing from preflight and the agent payload (`service.py:159-163`).

**Decisions**
- API steps execute in the engine (new `api_step.py`), not in the driver. ADR-093.
- One model and one context for all step kinds. ADR-092.
- One new dependency, `defusedxml`, for parsing untrusted XML. ADR-094. JSON paths use a small
  in-repo resolver.
- `studio_connections` holds endpoints; secrets stay in `studio_secrets` and are referenced by name.
- `studio_run_steps.detail_json` for request and response evidence.
- Runners report a capability version; preflight blocks a test the runner cannot run.
- Extension: tab set, `tabs.onCreated` / `onRemoved` / `onActivated`, `chrome.alarms` for retry.
  One new permission, `alarms`.
- Vanilla JavaScript stays. The React Flow canvas stays an isolated, read-only island; it only
  learns new labels.

**Risks**
- Concurrency: a long poll occupies one of at most eight worker threads (`worker.py:348`).
- Evidence size: response bodies must be capped or the run table grows quickly.
- A server-side HTTP step is a new outbound surface. It is bounded by connection hosts, pinning,
  no redirects, and size caps; the customer agent is exempt from the private-network block by the
  same reasoning as its browser.
- The capability gate (L0–L4) is not applied to Studio. This work does not change that; PROD
  refusal and approval remain the controls.

**Open questions**
- Should Studio environments eventually be linked to `environment_profiles` so one approval covers
  both? Not in this plan.
- Is one new extension permission (`alarms`) acceptable to roll out? It does not re-prompt for host
  access.

---

## Role 7 — UX Lead

**Findings**
- The recorder experience is good and should not be redesigned: pairing code, side panel, live step
  list, inline edits (`panel.js`, `studio.js:1165-1286`).
- Nothing tells the tester which tab a step happened in, because only one tab is recorded.
- If the recorded tab is closed, the panel keeps saying "recording".
- The run timeline shows one row per step with a thumbnail (`studio.js:2240-2247`); a step with no
  screen has nothing to show.

**Decisions**
- A small window chip on each step in the panel, the portal recorder, the Flow Builder and the run
  timeline. `main` shows no chip, so single-window tests look exactly as today.
- When a tab joins, the panel says so in one line: "Now also recording: Approvals window".
- When the last recorded tab closes, the session pauses with a notice instead of hanging.
- "Add step" sits where "Add check" already is.
- API steps in the timeline show method, address, status and time on the row; request and response
  open on demand.
- A wait shows its progress while running: attempt count and elapsed time.

**Risks**
- Two windows and an API call in one list can read as noise. Chips and icons must stay quiet.
- Naming windows is extra work; default names must be good enough to leave alone.

**Open questions**
- Should the tester be asked to name a new window, or only be able to rename it afterwards? The
  plan chooses rename afterwards.

---

## Role 8 — Frontend Designer

**Findings**
- Studio styling is scoped (`static/studio.css`), with tokens already lifted in the polish pass
  (`14-ui-ux-polish-report.md`). Dialogs, chips and badges exist and should be reused.
- Step icons, palette, templates, descriptions and the inspector are five separate lists in
  `studio.js` (`:62-70`, `:1382-1388`, `:1397-1404`, `:1412-1425`, `:1767-1777`). Each must learn a
  new action.
- The canvas renders every step through one generic node (`flow-canvas-react.js:43-64`).

**Decisions**
- Reusable pieces, plain JavaScript, built once and used in the recorder insert dialog, the Flow
  Builder inspector and the run timeline:
  - request editor (method, address, tabs for headers, query and body);
  - response viewer (status, time, headers, formatted body, with a clickable field picker);
  - variable selector (parameters, data columns, values captured earlier);
  - window chip.
- Existing tokens, chips, badges and the existing dialog are used. No new library.
- Inline handlers follow the repository rule (`jsArg`), and data-built links use `safeHref`.
- Canvas: new icons and a warning border for an unknown action. No new node type.

**Risks**
- A formatted JSON or XML viewer for large bodies can be slow; bodies are capped and shown
  collapsed.
- The side panel is narrow; the request editor must work at that width.

**Open questions**
- None blocking. Visual review after Phase 3 with real screens.

---

## Decisions taken across roles

| Decision | Roles | Record |
|---|---|---|
| One model and one execution context | 1, 6 | ADR-092 |
| API steps run in the engine | 1, 3, 6 | ADR-093 |
| `defusedxml` is the only new dependency | 3, 6 | ADR-094 |
| Non-read methods are mutating by default | 1, 4, 6 | `18-unified-workflow-model.md` §6 |
| Recorder kept; one new permission | 6, 7 | plan, Phase 2 |
| Oracle helpers ship NOT VERIFIED | 2, 3, 4 | plan, Phase 4 |
| Integration view becomes real where records exist | 2, 4 | plan, Phase 5 |

## Questions for the product owner, in one place

1. Team headcount: six or eight?
2. Acceptance criteria and deliverables: the pasted brief stops at Role 8. Confirm the plan's.
3. Reference process for the first verified example: P2P or O2C?
4. Demo Integrations data: keep for demo accounts, or retire?
5. REST authentication the first real pod will allow, and whether an OIC instance is available.
6. May a tester send a data-changing test request from the editor?
7. Ceiling for a single wait: is 30 minutes right?
