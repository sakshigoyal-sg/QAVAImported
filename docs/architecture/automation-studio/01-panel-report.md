# 01 — Eight-Member Panel Report

Each panellist assessed the proposal independently against the same evidence:
- the brief
- the Stepwise source
- `origin/develop`
- public Opkey material

Stage 2 records the challenges between panellists. Stage 3 records what was decided, and what was explicitly *not* agreed.

---

## Stage 1 — Independent assessments

### P1 · Enterprise Product Director

**Assessment.** As described in the brief, this is a real product. As it exists today, it is a browser recorder (Stepwise) plus a governed authoring backend (Flow Builder) that nobody can feed with real recordings.

Opkey's public positioning hardly mentions recording. It leads with:
- a library of 7,000+ prebuilt Oracle tests
- self-healing
- impact analysis for quarterly updates
- process-mining "test discovery"

A recorder is table stakes. Customers buy *quarterly-update certification time*.

**What a customer expects on first open:**
- a test repository already showing their tests
- a big Record button
- a run history with evidence
- a statement of what the quarterly update will break

**Rejection triggers:**
1. Tests that break after every Oracle update, with no maintenance help.
2. No evidence pack an auditor accepts.
3. Credentials handled unsafely.
4. Execution that can't reach their pod, or needs a desktop app per tester.

**Essential for the first marketable release:**
- record, edit, assert, run with screenshots
- a project-scoped object repository
- sequential suites
- an evidence export

**Differentiation that is hard to copy.** QAVA's *existing* release-impact → regression-suite lineage (`core/regression_suite_lineage.py`, `core/regression_predictor.py`) wired to *recorded* tests. Opkey sells this outcome. We can show the chain from a release note → an impacted configuration → a recorded test → the run evidence, inside one project-isolated system.

**Defer:** a prebuilt test library. We cannot match 7,000 tests, and a thin library looks worse than none. Mobile, SAP and Workday are also deferred.

**MVP priority:** one end-to-end P2P flow (create requisition → submit → verify), demoable live on a customer's DEV pod.

### P2 · Oracle Fusion Functional Architect

**Assessment.** Generic recorders fail on Fusion for predictable reasons:
- ADF Faces ids (`pt1:_FOr1:1:_FONSr2:0:...`) are positional and regenerate.
- Redwood (Oracle JET `oj-*` custom elements) renders inputs inside custom elements, with labels via `aria-labelledby`.
- LOVs and autosuggest require per-key input and a popup pick.
- Partial page refresh (PPR) makes "page loaded" meaningless.
- Tables are virtualised: rows outside the viewport do not exist in the DOM.
- Many tasks open in new windows or popups, and some classic pages still use iframes.

**Stepwise** filters ids with 3+ digits, so ADF ids often fall back to `nth-of-type` CSS — the worst choice for Fusion. It never emits role locators for textbox/combobox, which are Fusion's most common inputs. It records only one tab.

**Fusion Test Studio** already handles `data-oj-subid`, row context (`tr, [role=row], [data-oj-subid]` ancestors) and drag/drop in `oj-list-view` (`fusion_test_studio/browser_extension/content.js:147-216`, `fusion_test_studio/locators.py:68-117`). Reuse that.

Studio *investigated and dropped* a general "ADF component library" (`docs/architecture/fusion-test-studio.md:364-378`), because no grounded Oracle component taxonomy exists in the repo. I accept that precedent. Fusion-specific strategies are added **per named component, only when the reliability pack shows a real failure**. They are never added speculatively.

**Fusion-specific essentials:**
- A Fusion locator *ordering* that prefers label → role+name inside a container region (e.g. "Requisition Lines" table, "Basic Information" section) → `data-oj-subid` → stable `id` suffix segments. Never full ADF ids.
- *Row-anchored* actions: "in row where Item = `{{item}}`, click Edit". The row key is a **test-data variable**, never recorded literal text. Studio rejects text-derived row keys because row text differs across environments (`fusion-test-studio.md:194-196`). Binding the key to a variable is what makes this safe; see challenge C17.
- A *wait-for-idle* that understands both the ADF busy state and Redwood network quiescence, not `networkidle` alone.
- LOV handling as one step: "Select Supplier = Acme" (type → wait for list → pick the exact option).
- Recording across popups and new tabs within the same Fusion host.
- Business context: capture the work area and task from the navigator or springboard path and the page title, then suggest P2P / O2C / R2R / H2R / Inventory / Projects / HCM tags.

**Can a consultant record a real E2E process?** For P2P requisition, AP invoice entry and HCM Hire, plausibly yes in MVP, if LOVs, tables and approvals work. Two kinds of flow are much harder and need multi-user handling, deferred to R2:
- O2C flows that cross Order Management → Shipping → AR
- Approvals that require a second user

**Defer:** BI Publisher and OTBI report validation, ESS job polling (R2 as a "wait for scheduled process" action), FBDI/HDL loads.

**MVP priority:** a reliability test pack of 6 real flows on a real 26D pod before any compatibility claim is made.

### P3 · Test Management and Functional Testing Leader

**Assessment.** The tester's question is "can I do this without calling an engineer?". Stepwise's step list is close, but it exposes locator internals (`t: css`, `v: ...`) as primary content. Testers need:
- **Action · Target (business name) · Value · Expected**, as four visually separate columns
- the locator one click away, never in the main row

**Essentials:**
- Edit, reorder, duplicate, delete and insert steps, plus "insert manual step".
- Variable chips (`{{supplier_name}}`) with a picker.
- An assertion builder that offers sensible choices from the picked element: is visible, has text, has value, row exists.
- Save as a draft, and submit for review.
- Map an existing manual or AI-generated test case step by step to recorded steps, with an explicit "not yet automated" state per manual step.

**Governance:**
- Every test belongs to a project.
- Every version is immutable once submitted. The existing lifecycle in `core/automation_flow_engine.py:51-75` already enforces this.
- Traceability to FDD, requirement and business process.

**Failure understanding:** a failed step must show four things together:
- the screenshot at failure
- what was expected
- what was found
- a plain-language cause class: "Element not found", "Value mismatch", "Page didn't load in time", "Access/role", "Environment unreachable". `automation/runner.py:29-32` already classifies TIMING and LOCATOR. The labels just need to be in business language.

**Missing:**
- Test-data management. No table exists.
- Execution cycles. Suites alone are not enough for a test manager — needed in R2.
- Bulk actions in the repository.
- Re-recording from step N.

**Defer:** defect-tool integration (Jira already exists via webhooks for inbound results; outbound defect creation is R2).

### P4 · Test Automation Architect

**Assessment.** The backend contract is sound but too thin for recorded tests:
- `ExecutableStep.target` is a single string (`automation/executable_step.py:33`), so multiple locator candidates cannot be expressed.
- The Playwright adapter calls `page.click(step.target)` with raw selectors. There is no candidate fallback, no uniqueness check and no Fusion wait (`automation/fusion_playwright_adapter.py:98-123`).
- Login is a hardcoded username/password form reading environment variables (`:54-56`, `:73-82`). That breaks SSO customers and puts a credential in process env.

**False passes.** `automation/runner.py:155-167` sets PASSED when all steps ran and none failed. A test with zero assertions passes. That violates Part G.

**Silent skipping.** The adapter `break`s on the first failure (`fusion_playwright_adapter.py:105-117`). The remaining steps never get a result row, so the UI cannot show "not run".

**The good news is in the wrong place.** Fusion Test Studio's playback driver (`fusion_test_studio/browser_agent.py:462-949`) already implements most of what the portal adapter lacks:
- ordered candidate resolution that never picks `.first()` and requires exactly one visible match (`:575-606`)
- bounded actionability retry that never changes candidate selection (`:627-658`)
- navigation host allowlisting through `context.route` (`:492-500`)
- `storage_state` injection for fresh authenticated contexts (`:463-480`)
- iframe depth up to 5
- drag-and-drop and multi-select
- healing *proposals*
- a governed `SENSITIVE_ACTIONS` set (`fusion_test_studio/contracts.py:16`)

**The runtime should be a port of this driver behind `AutomationAdapter`, not a rewrite.**

**Recommendations:**
1. **Versioned step schema `qava.step/1`**, independent of Playwright, derived from Studio's `SemanticStep` / `LocatorCandidate` / `ValueBinding` (`fusion_test_studio/contracts.py:64-226`) rather than invented:
   - an `object_ref` into the object repository
   - inline `locator_candidates`, ordered and scored
   - `value` as a literal, `{{var}}` or `{{secret:ref}}`
   - `assertion`
   - `timeout`
   - `on_failure` (stop | continue-soft)
   - `evidence` policy

   The closed vocabulary stays closed and is extended deliberately. See [04](04-technical-architecture.md).
2. **Runtime locator resolution.** Try candidates in order. A candidate wins only if it resolves to exactly one *visible* element. Record which candidate won, as evidence. If a fallback won, flag the object "needs review". Never auto-rewrite the repository: `automation_object_locator_versions` is append-only by design (`core/database.py:661-698`).
3. **Pass rule.** A run is PASSED only if every step passed *and* the test contains at least one assertion. Zero assertions → INCONCLUSIVE. Remaining steps after a failure get NOT_RUN rows.
4. **Idempotency guards.** State-changing steps (Submit, Approve, Post) are tagged `mutating: true`, mirroring Studio's `SENSITIVE_ACTIONS`. Retries never re-execute a mutating step: run-level retry is allowed only before the first step has executed, as in Studio (`fusion-test-studio.md:216-228`).
5. **Fresh sessions.** Each run gets a new browser context. Authentication comes from a per-environment storage-state produced by a login step that resolves `credential_ref` at runtime. The storage-state lives in the worker's ephemeral scratch area and is never persisted to the DB.
6. **Healing boundary.** Stepwise's fingerprint healing (`content.js:104-128`) is useful as a *suggestion* engine at review time. It is not acceptable as silent auto-heal during a certified run.

**Defer:** visual or AI healing, cross-browser beyond Chromium/Edge, and Playwright code export as a product feature (keep it as an engineer escape hatch only).

### P5 · Browser Extension and Browser Automation Engineer

**Assessment.** The Stepwise MV3 architecture is right: side panel + service worker + content script, frame-path handshake, open-shadow-root walking. The implementation needs hardening:

| Issue | Evidence | Fix |
|---|---|---|
| `<all_urls>` host permission + content script on every page/frame | `manifest.json` | `optional_host_permissions`; request the approved environment host at session start; inject via `chrome.scripting.registerContentScripts` only for that origin |
| Lost-update race on `draft` | `app.js:40` vs `background.js:6-15` | Single writer: the worker owns the session; the panel sends edit commands |
| Fill merge ignores frame | `background.js:11` | Key on `frame + loc[0]` |
| `postMessage(..., '*')` frame handshake | `content.js:277` | Target origin = approved Fusion origin |
| Single-tab recording | `content.js:281` | Session tracks the tab plus popups it opened (`chrome.tabs.onCreated` with `openerTabId`) on the same host |
| No SPA navigation steps | — | `webNavigation.onHistoryStateUpdated` → `navigate`/`assert_url` candidates (adds the `webNavigation` permission) |
| Synthetic playback (`isTrusted=false`) | `content.js:168-207` | Remove product playback; keep "highlight / check locator" only |
| Plain-text secrets in storage and exports | `README.md`, `app.js:256` | Redact at capture (Studio's `classify_value`), never persist values from `type=password`, `autocomplete=one-time-code`, or name-matched secret fields |

**Communication.** Pairing as in Studio (`fusion_test_studio/extension_bridge.py`):
1. The portal issues a short-lived single-project pairing code.
2. The extension exchanges it for a session token (hashed server-side).
3. Events stream to `POST /api/recorder/sessions/{id}/events`.
4. The local outbox is IndexedDB, encrypted with a per-session key, and deleted on acknowledgement.

**Start/stop.** Started from the QAVA "Record" screen: deep-link → the extension opens the side panel bound to that session. It can also be started from the panel after pairing.

**Tab switching:** recording pauses on other origins, with a visible "Paused — not a Fusion page" badge.

**Distribution:**
- MVP: enterprise policy install (`ExtensionInstallForcelist`) plus an unlisted Chrome Web Store / Edge Add-ons listing.
- Load-unpacked for development only.

**Defer:** Firefox, recording in closed shadow roots (impossible), video recording (use Playwright traces at playback instead).

### P6 · Enterprise UX and Product Design Director

**Assessment.** Today QAVA presents automation as two separate pages: "Automation Operations" under Release Intelligence and "Flow Builder" under Design & Build (`static/index.html:61,116`). That reads as an internal tool. The Studio must be **one workspace with its own navigation**, a persistent context bar (Project · Environment · Release), and a single primary action: **Record**.

**Screen-level recommendations** (full specs in [03](03-product-blueprint.md)):
1. **Context bar** fixed at the top of every Studio screen.
   - Project switcher, environment pill colour-coded by tier (DEV teal, TEST amber; PROD never selectable for recording).
   - A global "● Record" button.
2. **Test editor:**
   - Three-pane layout: step list (left, 60%) · step inspector (right, 40%) · run history drawer (bottom, collapsible).
   - Each step row has an action icon, a business sentence ("Enter **Description** = `{{req_desc}}`") and a status dot.
   - Assertions render as green-bordered "Verify" rows, so a tester can see at a glance whether a test actually verifies anything.
3. **Recorder side panel:**
   - Large red recording indicator, timer, step count, current page title.
   - The last 5 steps as plain sentences.
   - Pause / Stop / "Add verification" (an element picker).
   - No locator jargon.
4. **Execution Centre:**
   - Live step timeline with a thumbnail per step.
   - Failed step auto-expanded with a screenshot and the expected-vs-actual diff.
   - Status vocabulary with fixed colours and icons, so colour is never the only signal.
5. **Empty states** that teach. Repository empty → "Record your first Fusion process" plus a 3-step illustration. Never a blank table.

**Hide complexity:**
- Locators live behind an "Element" tab.
- The approval lifecycle shows as a single status chip with a "Submit for review" button.
- Capability levels L0–L4 are never shown to testers. They become "This environment allows: Record ✓ Run ✓".

**Visual direction.** Use the existing `--ib-*` tokens (`static/style.css:6-54`) with denser enterprise tables (36px rows), a 4/8px spacing scale, and one accent colour for primary actions. Do not invent a parallel design system.

**Defer:** dark-mode polish (tokens already support it), a drag-and-drop flow canvas (a list editor is faster for testers; a canvas is R3 at most).

### P7 · Enterprise Security and Privacy Architect

**Assessment.** The G1-1 model is now the strictest it has been: owner or explicit member, with same-org admins denied (`core/database.py:3250-3267`). The Studio must not weaken it.

**Findings:**
1. **Recording routes don't exist yet.** They must use `resolve_scope()` (`core/scope_context.py:77`), never trust a project id from the extension, and bind the session token to *(project, user, environment, expiry)*.
2. **`run_flow_execution_job` has no scope revalidation** (`app.py:1497-1530`), unlike generation and impact jobs (`app.py:721`, `:1119`). Long suite runs need a revalidation check before each test in a suite.
3. **Mutating routes use owner-only `get_project`.** The flow execute route uses it (`app.py:7637`), so explicit project members cannot run tests at all. The Studio needs a deliberate rule: member + `EXECUTE_AUTOMATION` permission. That is an approval decision ([08](08-decisions-for-approval.md)).
4. **Credentials.** The adapter reads `FUSION_TEST_PASSWORD` from env (`automation/fusion_playwright_adapter.py:56`). Replace this with `environment_profiles.credential_ref` resolved at run time through the Fernet secret store (`core/database.py:59-70`), and never log it. Secrets in steps are `{{secret:ref}}` only.
5. **Evidence.**
   - Screenshots must be masked. Use Playwright's `mask` option on every locator whose step value is classified SENSITIVE.
   - Traces contain DOM snapshots and network data, so they are opt-in per environment, and retention is enforced.
   - Today only Studio has pruning (`fusion_test_studio/browser_agent.py:35`).
6. **Extension:**
   - No `<all_urls>`.
   - Recording only on hosts registered in the project's environment profiles (`environment_profiles.oracle_base_url`, `core/database.py:532-555`).
   - No cookie or storage access.
   - Origin-checked messaging.
   - A CSP for the panel.
7. **Audit.** New `AuditEvent`s for recording started/finished, test version submitted/approved, run triggered, evidence viewed or downloaded, and evidence deleted.
8. **Retention and deletion.** Project-level retention on evidence, an enforced purge job, and a hard delete of evidence files when a project is deleted. Cascading FKs already remove the rows.

**Defer:** customer-held encryption keys for evidence (R3), SSO via SAML-delegated test identities (R2, with agents).

### P8 · Platform, DevOps and SRE Architect

**Assessment.** There is no execution infrastructure:
- Runs are FastAPI `BackgroundTasks` in the web process.
- Playwright runs via `asyncio.to_thread` (`app.py:1401`).
- `playwright` is not in root `requirements.txt` (only `fusion_test_studio/requirements.txt`).
- The job store is in memory (`JOB_STORE`).

A server restart loses running jobs. Parallel runs would contend for the web process's CPU.

**Recommendations:**
1. **MVP:** a DB-backed run queue in the AUTOMATION domain (`execution_queue` table), plus a separate worker process (`python -m automation.worker`) on the same host. Concurrency is configurable, default 1. The web process only enqueues. This removes browser load from the API, survives restarts, and is the same seam remote workers use later.
2. **R2:** remote workers.
   - **Cloud worker:** containerised Playwright, one browser context per run, pulled from the queue over HTTPS.
   - **Customer-managed agent:** the same worker binary, outbound-only HTTPS polling, authenticated with per-agent HMAC keys. That pattern already exists in `webhook_sources` (`core/database.py:954`). The agent is what reaches a private Fusion environment, without a desktop app per tester.
3. **Isolation:** one context per run, no shared storage state between projects, worker scratch directories per run, deleted after evidence upload.
4. **Evidence:** reuse `core/evidence_service.py` content addressing. Files under `outputs/execution_runs/{run_id}` today; object storage in R2.
5. **Monitoring:** queue depth, run duration, worker heartbeat, and failure classification counts on the existing platform dashboard.

**Parallelism:** the data model supports it from day one (queue rows are independent, suites fan out to runs). The MVP default is sequential per suite.

**Defer:** Kubernetes autoscaling, cross-region workers, Selenium grid compatibility.

---

## Stage 2 — Cross-panel challenges

| # | Challenger → Target | Challenge | Resolution |
|---|---|---|---|
| C1 | P6 UX → P4 Automation | "Tag mutating steps" and "on_failure policies" are engineer concepts. Testers won't set them. | **Agreed:** the system infers `mutating` (button labels Submit/Approve/Post/Save and Close, plus the URL/state change after a click) and shows it only as a lock icon. `on_failure` defaults to stop; soft-assert is a checkbox on Verify rows only. |
| C2 | P4 Automation → P1 Product | "Demo P2P live on a customer's DEV pod" implies reliability we haven't measured. | **Agreed:** no Fusion compatibility claim until the 6-flow reliability pack passes ≥ 95% over 20 runs on a real pod ([06](06-roadmap.md), gate G2). |
| C3 | P2 Fusion → P5 Extension | Restricting to `oracle_base_url` is too narrow. Fusion SSO bounces through an IdP host (Okta/Azure AD), and some pages load from different `*.oraclecloud.com` subdomains. | **Agreed:** an allowlist per environment = base host + declared related hosts. Recording pauses (it does not capture) on IdP hosts, so login is never recorded. |
| C4 | P7 Security → P8 Platform | The customer agent pulling jobs means QAVA sends credential refs to customer infrastructure. Who holds the secret? | **Agreed:** for agent-run environments the secret lives *on the agent* (customer vault or local keystore). QAVA sends only the ref name. Cloud-run environments use QAVA's Fernet store. |
| C5 | P1 Product → P3 Testing | Execution cycles, defect creation and bulk operations in MVP add cost without being needed to win a POC. | **Partly agreed:** bulk select/run and bulk tagging stay in MVP (cheap, and visible in demos). Cycles and outbound defects move to R2. |
| C6 | P3 Testing → P6 UX | A three-pane editor on a 1366px laptop (common for consultants) is cramped. | **Agreed:** below 1440px the inspector becomes a slide-over drawer, and the run history drawer is hidden by default. |
| C7 | P5 Extension → P4 Automation | Dropping in-extension playback loses Stepwise's fastest feedback loop. Testers want to replay immediately after recording. | **Disagreement — see D1.** |
| C8 | P8 Platform → P7 Security | Mandatory trace capture + masking per step + per-test scope revalidation all add latency. | **Agreed with limits:** masking is mandatory. Traces are opt-in per environment. Scope revalidation runs once per suite test (a cheap indexed query), not per step. |
| C9 | P2 Fusion → P1 Product | Deferring the prebuilt library is right, but a *starter* library of the 6 reliability-pack flows as templates is cheap and sells. | **Agreed for R2**, as "Starter flows", once the components exist. |
| C10 | P7 Security → P5 Extension | An encrypted IndexedDB outbox still holds captured business data on the laptop. | **Agreed:** outbox TTL 24h, purged on acknowledgement, plus "clear local data" in the panel. Values classified SENSITIVE are never written to the outbox at all. |
| C11 | P4 Automation → P2 Fusion | Business-process tagging from navigator paths will be wrong often. Don't present guesses as fact. | **Agreed:** process tags are *suggested* with a "Suggested" chip and need one click to confirm. Unconfirmed tags never drive regression selection. |
| C12 | P6 UX → P8 Platform | A separate worker process means "Run" can sit queued with no feedback. | **Agreed:** the UI shows the queue position and worker state ("Waiting for an available runner — 1 ahead"). If no worker heartbeat is seen within 60s, the run shows Blocked with the cause "No runner available", never a silent spinner. |
| C13 | P1 Product → P4 Automation | Making zero-assertion tests INCONCLUSIVE will frustrate early users. | **Upheld by P4 and P3.** It is a Part G requirement. Mitigation: the recorder suggests a "Verify confirmation" step automatically after a mutating step that produced a toast or a confirmation message. |
| C14 | P3 Testing → P7 Security | Masking `{{secret}}` fields in screenshots isn't enough. Testers also type personal data (employee names, bank accounts in HCM/AP). | **Agreed:** per-project masking rules (field label patterns, e.g. "Bank Account", "National Identifier") apply to both captured values and screenshots. |
| C15 | P8 Platform → P2 Fusion | The 6-flow reliability pack requires a persistent Fusion DEV pod we may not have. | **Open dependency** — a Fusion pod is a precondition and an approval item ([08](08-decisions-for-approval.md) D7). |
| C17 | P4 Automation → P2 Fusion | Row-anchored "where Item = X" reintroduces the text-derived row key Studio deliberately rejected. | **Agreed with a constraint:** a row anchor must reference a `{{variable}}` (environment- or dataset-bound). A literal recorded row text is converted to a suggested variable at review time, and the step cannot be approved while it is still a literal. Studio's attribute-based `row_cell` remains the first candidate when a stable row attribute exists. |
| C18 | P8 Platform → P4 Automation | Porting Studio's sync-Playwright driver into an async FastAPI process repeats today's `asyncio.to_thread` fragility. | **Agreed:** the ported driver runs only inside the worker process (R7), never in the web process. |
| C16 | P5 Extension → P6 UX | Opening the side panel from a portal deep-link needs a user gesture in MV3. A pure "click Record in QAVA → recording starts" flow isn't possible. | **Agreed:** QAVA shows "Click the QAVA icon in your toolbar to begin" with an animated pointer. The extension auto-claims the pending session on open. One click, honestly explained. |

### Explicit disagreements (not resolved by consensus)

**D1 — In-extension replay.**
- *For* (P5, P3): instant feedback, and it reuses the Stepwise engine.
- *Against* (P4, P7): synthetic events don't trigger ADF/JET handlers reliably, so a local replay could pass while the real run fails (or the reverse). Two playback engines also mean two sets of bugs.
- **Panel recommendation (majority):** MVP ships *"Check steps"*. It highlights each step's element live in the tester's tab and reports found / ambiguous / missing, without clicking. "Run now" sends the test to a Playwright worker and streams the result back into the panel.
- The minority position (keep synthetic replay behind a "Quick replay (unverified)" toggle) is recorded for your decision ([08](08-decisions-for-approval.md) D3).

**D2 — Where reusable components land.**
- P1 and P2 want them in MVP: Fusion login/navigation is repeated in every test.
- P4 and P8 want R2: component versioning, dependency impact and parameter binding are a large slice.
- **Compromise recommended:** MVP ships *one built-in system component*, "Sign in & open task" (environment-driven, not user-editable). User-defined components come in R2. You decide ([08](08-decisions-for-approval.md) D4).

**D3 — Cloud workers vs customer agent first.**
- P8 prefers a cloud/local worker first (simpler).
- P7 and P1 note that regulated customers will not hand Fusion credentials to a vendor cloud, which makes the agent a sales blocker.
- Not resolved — [08](08-decisions-for-approval.md) D2.

---

## Stage 3 — Consolidated decisions

Complexity: S ≤ 3 days · M ≤ 2 weeks · L ≤ 5 weeks · XL > 5 weeks (one experienced engineer).

| # | Recommendation | Why | Customer value | Cx | Priority | Depends on | Release |
|---|---|---|---|---|---|---|---|
| R1 | **QAVA Recorder** = Stepwise evolved: scoped hosts, pairing, redaction, single-writer session, popup/SPA capture | Stepwise UX + Studio trust model | Record real Fusion work safely | L | P0 | R3, R12 | MVP |
| R2 | Fusion locator profile (label/role-in-region, `data-oj-subid`, row anchors, ADF-id rejection) | Generic locators fail on ADF/Redwood | Tests survive re-renders | M | P0 | R1 | MVP |
| R3 | Portal recorder receiver (sessions, events, finish → DRAFT flow version + objects), implementing `PORTAL_RECEIVER_SPEC.md` | No ingestion path exists in the portal | Recording lands in the governed repository | M | P0 | ScopeContext | MVP |
| R4 | Step schema `qava.step/1` + extended closed vocabulary | `target` is a single string today | Multi-candidate, variables, assertions | M | P0 | — | MVP |
| R5 | Playwright runtime v2 = port of Studio's `_ManagedBrowserPlaybackDriver` behind `AutomationAdapter`, plus Fusion idle waits, credential_ref login, fresh context | Current adapter is raw-selector, env-password; Studio's driver is proven | Reliable replay | M | P0 | R4 | MVP |
| R6 | Honest verdicts: INCONCLUSIVE without assertions, NOT_RUN rows, BLOCKED/CANCELLED, mutating-step no-retry | False-pass and silent-skip risks | Trustworthy results | S | P0 | R5 | MVP |
| R7 | Run queue + separate worker process | Web-process execution is fragile | Runs survive restarts; parallel-ready | M | P0 | R5 | MVP |
| R8 | Automation Studio workspace UI (context bar, repository, editor, record, execution centre, objects, suites) | Two disconnected pages today | Product feel; no-code | XL | P0 | R3–R7 | MVP |
| R9 | Test variables + environment-specific values (no datasets yet) | No test data model | Parameterised tests | M | P1 | R4 | MVP |
| R10 | Suites over flow versions (sequential) | Suites reference only `executable_test_definitions` | Regression packs | S | P1 | R7 | MVP |
| R11 | Evidence masking + retention + purge + audit events | Privacy and compliance | Enterprise trust | M | P0 | R5 | MVP |
| R12 | Scope fixes: revalidation in flow/suite jobs; member-execute rule | G1-1 gaps | Isolation guarantee | S | P0 | — | MVP |
| R13 | Locator-repair *suggestions* (fingerprint), human-approved new locator version | Maintenance after Oracle updates | Lower upkeep | M | P1 | R5 | R2 |
| R14 | User-defined reusable components + dependency view | Reuse | Faster authoring | L | P1 | R4 | R2 |
| R15 | Datasets (data-driven iterations), masking, synthetic data | Data-driven testing | Coverage | M | P1 | R9 | R2 |
| R16 | Remote workers (cloud) + customer-managed agent | Private pods, scale | Deployment flexibility | L | P1 | R7 | R2 |
| R17 | Parallel suite execution, scheduling, CI trigger API | Throughput | Faster regression | M | P2 | R16 | R2 |
| R18 | Impact-driven regression over recorded tests | Differentiator | Quarterly update certification | M | P1 | R10, existing lineage | R2 |
| R19 | Reports: trends, flaky detection, module coverage, maintenance queue | Management | Visibility | M | P2 | data from R6 | R2 |
| R20 | FDD/manual test case → automation candidate mapping (AI-assisted) | Differentiator | Faster adoption | L | P2 | R8, R14 | R3 |
| R21 | AI failure root-cause + repair proposals, Fusion process libraries | Differentiator | Maintenance at scale | XL | P3 | R13, R19 | R3 |
