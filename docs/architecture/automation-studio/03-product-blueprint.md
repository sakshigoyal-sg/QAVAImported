# 03 — Product Blueprint

## 1. Positioning

**QAVA Automation Studio** is the no-code automation workspace for Oracle Fusion. Testers record real business processes, edit them as plain business steps, and run them in clean browser sessions with evidence an auditor accepts. Every test stays tied to the project, the environment, and the releases that can break it.

## 2. Information architecture

The Studio replaces today's two disconnected entries, "Automation Operations" (`static/index.html:61`) and "Flow Builder" (`static/index.html:116`). It becomes a single sidebar group, **AUTOMATION STUDIO**, with its own sub-navigation. The existing page tests on sidebar group names (`tests/test_ux1_assurance_shell.py:56`) will be updated deliberately.

| Nav item | Purpose | Release |
|---|---|---|
| **Overview** | Operational dashboard for the project and environment | MVP |
| **Tests** | Test repository: automated and manual, with filters and bulk actions | MVP |
| **Record** | Start a recording or automate an existing test case | MVP |
| **Suites** | Group tests and run them as a regression pack | MVP |
| **Executions** | Execution Centre: live and historical runs, evidence | MVP |
| **Objects** | Object repository | MVP (basic) |
| **Test Data** | Variables and environment values (MVP); datasets (R2) | MVP |
| **Components** | Reusable business flows | R2 (one system component in MVP) |
| **Reports** | Trends, flaky tests, coverage, maintenance queue | R2 (the run report itself is MVP, inside Executions) |
| **Settings** | Environments, recorder pairing, masking rules, retention | MVP |

The brief proposed "Record & Create" and "Environments" as separate items. The panel changed this:
- **Record** stays a nav item *and* a global button in the context bar.
- **Environments** lives under Settings. It edits the existing `environment_profiles` (`core/database.py:532`), and testers rarely change it.

### Persistent context bar (every Studio screen)

```
┌────────────────────────────────────────────────────────────────────────────────┐
│ Project: Acme P2P Rollout ▾ │ Environment: ● TEST-2 (26C) ▾ │ ● Record │ ⓘ │
└────────────────────────────────────────────────────────────────────────────────┘
```

- The project list comes from `GET /api/copilot/projects`, which applies the G1-1 visibility rule.
- The environment pill is coloured by tier: DEV teal, TEST amber.
- PROD environments appear disabled, with the tooltip "Recording and runs are not permitted on production".
- The selection persists per user. Every query on every Studio screen is filtered by it.
- **Record** is disabled, with the reason shown, when the selected environment does not allow recording (capability level < L3, or no approved host).

## 3. Screens

Global table conventions:
- 36px rows and a sticky header
- a checkbox column for bulk actions
- a right-aligned row action menu
- status shown as icon + label (never colour alone)
- row click opens the detail page

### 3.1 Overview

**Row 1 — five metric tiles.** Every number is computed from real rows. A tile with no data says "No runs yet", never 0%.

| Tile | Source |
|---|---|
| Automated tests (ACTIVE versions) | `automation_flow_versions` where status=ACTIVE |
| Drafts awaiting review | status IN (DRAFT, IN_REVIEW) |
| Runs, last 7 days, passed / failed / other | `execution_runs` |
| Tests needing maintenance | objects or steps flagged by fallback-locator wins or repair suggestions (R2 shows suggestions; MVP shows "fallback locator used" flags) |
| Manual test cases not yet automated | KG `TEST_CASE` entities with no linked flow |

**Row 2:** "Recent executions" (the last 10 runs, with status, test, environment, duration and a link) and "Recent recordings" (the last 5 recording sessions, with status and the resulting draft).

**Row 3:** a pass/fail trend over 30 days (bar per day). It is hidden until there are ≥ 5 runs, with the text "Trend appears after 5 runs".

**Empty state:** a three-step illustration (Record → Review → Run) and the primary button "Record your first Fusion process".

### 3.2 Tests (repository)

**Columns:**
- ID (`AT-0042`)
- Name
- Module
- Business process
- Status chip (Draft / In review / Approved / Active / Retired)
- Automation (Automated / Partially automated / Manual)
- Version
- Owner
- Last run (status icon + relative time)
- Updated
- Linked requirement / FDD (icon with count)

**Filters** (left rail, collapsible): Module, Process, Status, Automation status, Owner, Last run result, Has failures in last N runs, Tag. Search covers name, ID and step text.

**Bulk actions:** Run (creates one batch run, sequential), Add to suite, Tag, Submit for review, Retire.

**Detail:** opens the Test Editor (3.4).

**Automation status rules:**
- **Manual:** a KG test case with no flow.
- **Partially automated:** a flow exists, but some mapped manual steps are marked "not yet automated".
- **Automated:** the ACTIVE version covers every mapped step and has at least one assertion.

Importing a test case never sets Automated.

### 3.3 Record

Two cards side by side.

**A. Record a new test**
1. Name, Module (from `data/oracle_taxonomy.json`), Process (optional).
2. The environment is preselected from the context bar.
3. Browser: Chrome / Edge, detected. A "Recorder not installed" state links to the install instructions.
4. **Start recording.** The portal creates the recorder session and shows a waiting state: "Open Fusion in this browser and click the QAVA icon in the toolbar." An animated pointer shows the icon. The status polls until the extension claims the session.
5. While recording, this page shows a live mirror of the captured steps (read-only), the recording duration and a Stop button.
6. On Stop, the recording opens in the Test Editor as a DRAFT, with a "Review recording" banner.

**B. Automate an existing test case**
1. Pick a test case: search across KG test cases and generated or uploaded manual tests.
2. A split view shows the manual steps (left) and an empty automation column (right).
3. **Record** works as in A, but each captured step is suggested against the next unmapped manual step. Matching is by text similarity, the same deterministic token-overlap approach as `fusion_test_studio/locators.py:19`. The tester confirms or reassigns each match.
4. Unmapped manual steps stay visible, labelled "Not yet automated". They can be kept as *manual checkpoints* (the run pauses as Blocked, with the reason "Manual step"), or the test is saved as Partially automated.

### 3.4 Test Editor (core screen)

```
┌ Test: Create and submit a purchase requisition   AT-0042 · v3 Draft ▾   [Check steps] [Run ▶] [Submit for review] ┐
├───────────────────────────────────────────────────────────────┬──────────────────────────────────────────┤
│ STEPS                                       + Add ▾  Re-record│ STEP 5 · Enter                           │
│ ⋮ 1  ↗ Open    Procurement › Purchase Requisitions            │ Action  [Enter value ▾]                  │
│ ⋮ 2  ▢ Click   Create Requisition                       🔒    │ Target  Description  (Requisition Header)│
│ ⋮ 3  ⌨ Enter   Description = {{req_desc}}                     │         ✓ Unique · found by Label        │
│ ⋮ 4  ☰ Select  Requester = {{requester}}                      │         [Pick again] [View locators]     │
│ ⋮ 5  ⌨ Enter   Quantity    = {{quantity}}                ●    │ Value   ( ) Text  (•) Variable ( ) Secret│
│ ⋮ 6  ▢ Click   Submit                                   🔒    │         {{quantity}}  ▾  → 10 in TEST-2  │
│ ┃ 7  ✓ Verify  Confirmation message contains "submitted"      │ On failure  (•) Stop  ( ) Continue (soft)│
│                                                               │ Timeout  30 s                            │
│                                                               │ Notes ...                                │
├───────────────────────────────────────────────────────────────┴──────────────────────────────────────────┤
│ Run history ▴   ✓ #118 2h ago TEST-2 1m42s   ✕ #117 yesterday step 6 "Element not found"                  │
└──────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

**Visual rules:**
- Columns are Action (icon + verb) · Target (the business name, bold) · Value (a variable chip or literal) · Status indicator.
- **Verify** rows have a green left border (`┃`), so a test that verifies nothing is visibly "flat".
- 🔒 marks a mutating step, inferred automatically (C1). Tooltip: "This step changes data. It is never retried automatically."
- ● marks a step that needs review: an ambiguous locator, a literal row key, or a fallback locator used in the last run.
- Drag handle (⋮) to reorder. Context menu: duplicate, delete, insert above/below, convert value to variable, re-record from here.
- **+ Add ▾:**
  - Step (picker of business actions)
  - Verification (opens the extension's element picker, or a manual assertion form)
  - Manual checkpoint
  - Component ("Sign in & open task" in MVP)
- The inspector tabs are **Step** (shown above), **Element** (locator candidates with strategy, uniqueness and confidence, plus a "Validate in browser" button), and **Evidence** (the last run's screenshot for this step).

**Lifecycle:** a single status chip.
- Editing an APPROVED or ACTIVE version creates a new DRAFT automatically (existing `new-draft` route, `app.py:7509`).
- The banner reads "Editing creates v4 Draft — v3 stays active until v4 is approved."

**Pre-submit checks** (blocking, listed in a panel):
- at least one Verify step
- no literal row keys
- no unresolved variables
- no SENSITIVE values stored as literals
- every target has at least one unique candidate

**Check steps:** highlights each step's target live in the paired browser tab and marks it found / ambiguous / missing. Nothing is clicked (D1 majority).

**Run ▶:** opens the run-options popover (environment, browser, trace on/off if permitted) and then the Execution Centre detail.

At widths below 1440px, the inspector becomes a slide-over drawer (C6).

### 3.5 Recorder side panel (browser extension)

Built from Stepwise's panel (`app.html`, `app.js`), re-skinned with QAVA tokens. Stepwise's local test library, exports and local reports are removed from the tester-facing UI.

```
┌ QAVA Recorder ─────────────── TEST-2 ┐
│ ● REC  04:12        18 steps          │
│ Page: Manage Requisitions             │
│───────────────────────────────────────│
│ 14 Enter  Description = "Laptops…"    │
│ 15 Select Requester = Pat Lee         │
│ 16 Click  Add                         │
│ 17 Enter  Quantity = 10               │
│ 18 Click  Submit              🔒      │
│───────────────────────────────────────│
│ [ + Add verification ]                │
│ [ ❚❚ Pause ]        [ ■ Stop & review]│
│ Paused automatically on non-Fusion    │
│ pages. Passwords are never captured.  │
└───────────────────────────────────────┘
```

**States:**
- *Not paired.* "Open QAVA → Record to begin." A pairing-code field is the fallback.
- *Waiting for Fusion page.*
- *Recording.*
- *Paused (manual).*
- *Paused (non-approved site).* Amber, showing the host name.
- *Sync issue.* "3 steps waiting to upload — retrying", with a Retry button.
- *Stopped.* "Opened in QAVA for review", with a link.

A pulsing red badge on the toolbar icon shows the recording state at all times, even when the panel is closed.

Value display in the panel: masked values appear as `••••• (secret)`, and personal-data matches as `[masked]`.

### 3.6 Suites

**List:** Name, Tests (count), Last run (status + passed/failed counts), Duration, Owner, Schedule (R2).

**Detail has three tabs:**
- **Tests:** ordered list, drag to reorder, add from the repository. Each entry pins a specific ACTIVE version, or "always latest active", chosen per suite.
- **Runs:** a history of suite runs, each expandable to per-test results.
- **Settings:** stop on first failure vs. continue (default continue), environment default.

Runs are sequential in MVP. The data model fans out one queue item per test (see 04), so R2 parallelism is a setting, not a redesign.

### 3.7 Execution Centre

**List:**
- Run ID
- Test or Suite
- Environment
- Browser
- Triggered by
- Started
- Duration
- Status
- Progress (`7/9`)
- Failure cause (business label)

**Live updates:** polling every 2s while any run is Running or Queued.

**Run detail:**
- **Header:** status badge, test name and version, environment, browser, run ID, start/end, duration, triggered by, runner (cloud/local, name).
- **Left: step timeline.** Each step shows its status icon, business sentence and duration. For locator steps, it also shows which candidate won, e.g. "found by Label" or, amber, "found by fallback CSS — review".
- **Right: evidence for the selected step.** Screenshot (masked), expected vs actual (for assertions), error in plain language with a "Technical details" expander (the raw Playwright message, sanitized), and page URL.
- **Footer:** download the evidence pack (ZIP: report PDF + screenshots + trace if enabled), using the short-lived download token pattern. Open the trace viewer (if enabled).

**Status vocabulary** (fixed icon and colour):

| Status | Meaning |
|---|---|
| **Queued** | Waiting for a runner. Shows the queue position. |
| **Running** | In progress. Live step counter. |
| **Passed** | All steps passed and at least one verification passed. |
| **Failed** | A step or a verification failed. |
| **Blocked** | Could not start or continue for an environmental reason: no runner, environment unreachable, login failed, capability gate, manual checkpoint. |
| **Cancelled** | Stopped by a user. |
| **Inconclusive** | All steps completed but the test has no verification, or a soft verification failed. Never counted as a pass. |

**Step statuses:** Passed, Failed, Skipped-by-design (a soft-failure continuation), **Not run** (after a stop), Blocked (manual checkpoint).

**Failure cause labels**, mapped from `automation/runner.py` classifications:

| Classification | Label |
|---|---|
| AUTOMATION_LOCATOR | "Element not found or not unique" |
| AUTOMATION_TIMING | "Page did not respond in time" |
| Assertion | "Value didn't match" / "Expected element not shown" |
| ACCESS_OR_ROLE | "Sign-in or role problem" |
| CONFIGURATION | "Environment not configured" |
| Other | "Unexpected error" |

### 3.8 Objects

**List:**
- Name ("Create Requisition button")
- Module / Page
- Type (button, field, list, table, link)
- Used by (count of tests)
- Verification (Verified / Unverified / Needs review)
- Last verified release
- Latest locator version

**Detail:**
- the candidate list (strategy, value, confidence, last time it won)
- version history (append-only, showing who and when)
- "Used by" tests
- a "Validate in browser" action (through the extension)

**Duplicate detection** runs at recording finish. When the same page plus a matching primary candidate already exists, the recorder reuses the existing object instead of creating a new one, and shows "Matched existing object".

**Edits:**
- "Add locator" creates a new locator version, as the existing route does (`app.py:7715`).
- Edits never mutate history.

Objects are project-scoped only. There is no cross-project sharing.

### 3.9 Test Data

MVP has three tabs:
- **Variables:** name, description, type (text / number / date / reference), default value, sensitivity flag.
- **Environment values:** a grid of variables × environments, so a value can differ in TEST-2 and DEV-1.
- **Secrets:** `credential_ref` entries. Values are write-only and shown as `•••• set on 2026-11-03`, with Replace.

Masking rules (a Settings link) apply to captured values and screenshots.

R2 adds **Datasets**: tables of rows bound to variables, with data-driven iterations and synthetic generators.

### 3.10 Settings

- **Environments:** the existing environment profiles plus a recorder host allowlist (base host + related hosts) and "Trace capture allowed".
- **Recorder:** install instructions per browser, paired devices (revoke), local data policy.
- **Masking rules:** field label patterns, with prebuilt suggestions for HCM and Payables.
- **Retention:** evidence retention days per project, and trace retention.
- **Members and permissions:** read-only view of project members until membership routes exist (G1-1 follow-up).

## 4. Key user journeys

**Functional tester — "record and replay a requisition"** (this is the success criterion):
1. Context bar: project, then TEST-2.
2. Record → name it → Start.
3. Click the toolbar icon. The panel shows Recording. Perform the process in Fusion.
4. "+ Add verification" → pick the confirmation message → "contains text".
5. Stop & review. The editor opens with 9 steps. Two are flagged ●: a literal requester name becomes `{{requester}}`.
6. Check steps (all found) → Run ▶ → Execution Centre → Passed in 1m 40s, with a screenshot per step.
7. Submit for review.

**Test manager — "regression for this quarter":**
1. Suites → New "Procurement regression" → add 12 active tests.
2. Run → watch progress in Executions → 11 Passed, 1 Failed.
3. Open the failed run → step 6 "Element not found" → screenshot shows a renamed button.
4. Assign it to the owner (R2: create a defect).

**Automation engineer — "fix after Oracle update":**
1. Objects → filter Needs review.
2. "Submit button (Requisition)": the last 3 runs won on fallback.
3. Validate in browser → add the new label locator → new locator version.
4. Every dependent test is listed under "Used by". Re-run them in bulk.

## 5. Visual design direction

- Use the existing InfoBeans tokens (`static/style.css:6-54`): `--ib-red` for the primary action only (Record, Run), and `--ib-charcoal` for headers. Status colours come from a dedicated status token set, added to `style.css` once.
- Typography: the existing portal stack; 13px tables, 15px section titles, 20px page titles.
- Spacing: a 4/8px scale; 24px page gutters; cards with 12px radius and a 1px border, no heavy shadows.
- Density: enterprise-dense tables, but the step editor uses 44px rows for touch and readability.
- Motion: 150ms transitions for drawers and expansions only. No decorative animation.
- **Every** screen defines loading (skeleton rows), empty (instructional) and error (cause plus a retry action) states. No decorative buttons: an action that is unavailable is disabled with a reason tooltip.
- Responsive: ≥ 1440px three-pane; 1024–1439px drawer inspector; < 1024px read-only views (testers author on laptops, managers review on tablets).
- Not a pixel imitation of Opkey: an original layout built on QAVA's own design system.
