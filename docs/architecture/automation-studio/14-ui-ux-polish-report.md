# 14 — Enterprise UI/UX polish: report

**Date:** 2026-11-05.

**Branch:** `feature/automation-studio`. The base is `7c3f0dc`, which equals `origin/develop`
and includes `25f6c81` (my earlier Studio work) and `316cc4b` (another workstream's merge).

**Working tree:** all changes are uncommitted and listed below. Nothing was committed, pushed,
merged or deployed.

**Scope:** the Automation Studio product (`static/pages/studio.js`, `static/studio.css`) plus
small, read-only API additions. The shared QAVA shell (`style.css`, `portal.js`,
`index.html` markup) is untouched. Its global top bar and sidebar adapt only while the Studio
is open, through rules scoped to `body.studio-fullwidth`, so other QAVA pages look exactly as
before.

## 1. What changed, in brief

The Studio used to sit inside the portal as an inset card: a cream frame, two project
pickers, a context bar that wrapped onto two rows, ungrouped navigation and ad-hoc colours.
It now behaves as one full-height product workspace on a single design system. Every screen
uses the same header, cards, tables, status chips, empty states, loading skeletons, toasts
and dialogs. All numbers on screen still come from the API; no data is invented or decorative.

## 2. Design system (`static/studio.css`)

| Area | Implementation |
|---|---|
| **Tokens** | Defined on the Studio page and on its dialogs and lightbox, which are attached to `<body>`. Surfaces, lines, three text levels, status colours (ok / warn / bad / info / violet / orange), radii (8 / 6 / 4 px), three shadow levels and a focus ring. The primary colour follows the portal brand variable (`--ib-red`), so QAVA's identity stays consistent; no Opkey branding is used. |
| **Typography** | Portal font (Lexend) at 13 px base; page title 19 px / 600; card title 14 px / 600; captions 12 px. Sentence case only, following the portal's `text-transform: none` house rule. |
| **Controls** | Buttons: primary, dark, default, ghost, small, danger. Inputs, selects and textareas share one height (34 px). Every control has hover, active, `:focus-visible` (ring) and disabled states. Checkboxes and radios use the brand accent. |
| **Status chips** | A dot plus a label, so state is never shown by colour alone. One mapping for every run, step, test, review, adapter, recording and tier status. Tier chips are colour-coded (PROD in red). The fixture marker is a dashed outline. |
| **Tables** | Sticky header, row hover, keyboard-focusable clickable rows. A left-edge marker for failed or blocked rows. Tabular numerals. Wide tables scroll inside their card, never the page. |
| **States** | `stEmpty()`: icon, title, explanation and a real next action. Skeleton loading (accessible "Loading…" text). Toast feedback: success and info fade out, errors stay until dismissed. Inline notices for page context. |
| **Dialogs** | Title, close button, Esc to close, click outside to close. Focus is trapped (portal `F2UI.trapFocus`) and returned to the opener. Footer actions are right-aligned. |
| **Charts (inline SVG, real data)** | Stacked daily runs with gridlines and an axis. Pass-rate line over volume bars. Result-mix donut. Run-step mini bars. Each chart has an accessible description. |
| **Motion** | Only a pulse on "running" dots and the skeleton shimmer. Both are off under `prefers-reduced-motion`. |

## 3. Shell, navigation and header

- **Full-height workspace.** While the Studio is open, the portal's global top bar is hidden and the main area uses the whole width. The global sidebar was already hidden by `316cc4b`.
- **Menu.**
  - Grouped as Plan, Build, Run and Configure.
  - Active-page marker and `aria-current`.
  - **Collapsible** to an icon rail, remembered per browser, with tooltips.
  - **Live badges:** runs active or queued, open healing suggestions.
  - "All QAVA modules" returns to the portal.
- **Header (one row).**
  - Breadcrumb: *Automation Studio / area*. The prefix is hidden below 1600 px.
  - Project and environment pickers. The project **follows the portal's global project selector and keeps it in step**, so the user sees one project context, not two.
  - A compact honesty badge: *Live check pending* for adapters awaiting live validation, *Fixture* for the local test app, with full text in a tooltip.
  - Runner status. It pulses while runs execute and links to Environments.
  - Search, which opens the portal command palette (Ctrl+K).
  - An **alerts bell** with a count of items needing attention; it links to the Overview list.
  - **Record**.
  - An **account menu**: name and e-mail, what the role allows, Settings & governance, another QAVA page, QAVA home, Sign out.
- **New read-only endpoint** `GET /api/studio/projects/{id}/pulse`: runners online, active and queued runs, open healing count and attention count. It drives the badges and the runner pill.

## 4. Screens

| Screen | Improvements (all on real data) |
|---|---|
| **Overview** | Six KPI tiles: tests, suites, 14-day runs, pass rate, components and objects, needs attention. A **Get started** checklist that ticks itself off from project state. Execution activity chart. Result mix. **Needs attention** list (new `attention` in `/overview`: last run failed or blocked, verified nothing, runs waiting with no runner, healing suggestions, unreachable environments), where each item opens the relevant screen. Recent runs. Automation coverage by process. **Recent activity** timeline (new `activity`). |
| **Test Discovery** | Summary strip: documents, processes, reviewed, steps, steps with no test. Shared empty state. Process cards keep source-line quotes and coverage gaps. |
| **Record & Create** | A four-step journey: *Start, Connect the recorder, Record, Save*. It is driven by the real session status (waiting for the extension, recording, paused, saved, discarded, access removed). Pairing code with instructions. Numbered live step list with *check*, *changes data* and *secret* badges. Save and Discard, or "Open the saved test". An install guide dialog. "Import older tests" is reachable here. An open recording is surfaced if the user navigates away. With no environment, a guided empty state replaces the dead button. |
| **Flow Builder** | See section 5. |
| **Test Repository** | Folders with counts. State filter as a segmented control. Search with an icon. Failed-last-run rows are marked. Folder and origin under each name. Issues-to-fix hint. Distinct empty states for "no tests" and "nothing matches". |
| **Components** | Same list. The **"Used by" count now shows**: it was always blank because the list API did not return it, and `used_by_count` was added. |
| **Object Repository** | Shared table and chip styles. Locator health chips. Empty state with an "Add object" action. Locators are shown as strategy and value only (no captured data). |
| **Test Data** | Tabs with counts. Data-set cards. Secrets table, where values are never shown; the input is a password field. Guided empty state. |
| **Test Suites** | Cards show the ordered members with **"runs after X passes"** dependencies, chips for browsers, parallelism and stop-on-failure, and the last run result and time. Schedules list with an explanation of when schedules fire. |
| **Execution Centre** | A **runners strip** (QAVA runners and customer agents: idle, busy with run number, offline). **Status filters with counts** (all, running & queued, passed, failed, not verified, blocked, cancelled). Search. Per-run mini bar of step outcomes. Runner column. Live refresh while runs are active. |
| **Run detail** | Banner with a summary strip of step counts per status, *checks passed X of Y* and screenshot count. The runner is named (QAVA runner or customer-hosted agent). Fixture notice. Failure-analysis card. Step table with *All / Problems only / Checks only* filters. An **evidence gallery** with captions and lightbox. Runner log. |
| **Reports & Analytics** | Period picker. Five KPIs, including Not verified and Blocked. **Pass rate over time** (new `trend` in `/reports`: daily up to 31 days, weekly beyond) with run volume. Result mix. Failure causes. **Results by browser** (new `by_browser`). Tests table with flaky marking. By application. Impact analysis. Locator health. |
| **Environments** | Cards with colour-coded tier and fixture marker. A key-value layout for URL, hosts, sign-in and credential handling ("password stored (encrypted)" or "credentials stay on the agent"; never the value), runner, **reachability** and last run. Runners table with agent version, host and **assigned environments**. Application-support capabilities as a compact grid. |
| **Settings & Governance** | Tabs: **Access & roles**, **Rules**, **Audit trail** and **Recorder & retention**. The audit trail is filterable and shows readable event names alongside the raw ones. Your role is highlighted in the permission matrix. |

## 5. Flow Builder

- **Toolbar:**
  - Canvas, Step list and Technical view.
  - **Undo and Redo**: toolbar buttons, Ctrl+Z, Ctrl+Y and Ctrl+Shift+Z. Typing in one field within a moment collapses into a single step, and undoing back to the saved state clears "Unsaved".
  - **Ctrl+S** saves.
  - Live counts of steps, checks and data-changing steps; the checks count is amber when zero.
  - A Saved / Unsaved chip.
- **Action library:** a search box that filters as you type, and collapsible groups whose open state is remembered. Every item is focusable and Enter adds it. Adapter actions awaiting live validation carry a *Live check pending* note. Components are listed with a hint on how to make one.
- **Canvas:**
  - Cleaner step cards with icons, numbers and badges (check, changes data, continue on failure).
  - Stage, loop and try blocks get header glyphs.
  - Decision branches are colour-labelled Then / Else and stack when the canvas is narrow.
  - While dragging, every drop zone is highlighted, and the active one reads "Drop here".
  - An empty test shows a "Start building" guide.
  - Steps are keyboard-selectable (Enter, Space), and Esc deselects.
- **Properties panel with no step selected: "Test overview".** It is computed from the definition:
  - steps, verifications, data-changing steps, blocks, placeholders still to replace;
  - components used, repository objects, data sets, secrets (flagged *missing* when not defined in Test Data › Secrets) and variables;
  - parameters, with *Edit parameters* and *Turn typed values into test data*;
  - application, "Used by" and source requirements.
- **Properties panel with a step selected:** the same editor as before, with a clear action row (Up, Down, Duplicate, Delete) and **Done**.
- **Unchanged:** real HTML5 drag and drop (palette to canvas, move between blocks), the canonical `qava.flow/1` definition, versioning, approval rules and save behaviour.

## 6. Journeys and interaction quality

The intended journey runs without dead ends. Open a project, register an environment, record
or create a test, edit it in the Flow Builder, save a version, add it to a suite, run it, and
review the results and evidence. On the way:

- **Every empty state offers the next real action.** Each Needs-attention item opens the place to fix it.
- **The run detail links back to its test.** A saved recording opens in the Flow Builder.
- **No decorative controls were added.** Every new button is wired to an existing, working function or route: undo/redo, filters, search, collapse, menu, bell, tabs, gallery.

### Functional issues found and fixed during this pass

1. **Transparent dialogs.** Dialogs are attached to `<body>`, outside the element that defined the tokens, so the panel had no background. The tokens are now also defined on `.st-modal-back` and `.st-lightbox`, and there is a regression assertion in the UI test.
2. **Dark band on phones.** The full-height rail background painted a 224 px dark band behind the content at phone width. The portal's mobile menu button also overlapped the first menu item.
3. **Components "Used by" always blank.** The API did not return the count; `used_by_count` was added.
4. **Header truncation.** Project and environment names and the fixture badge were clipped at 1440 px.
5. **Wrong recording stage.** "Record" showed *Done* while still waiting for the extension.
6. **Text bugs.** "qAVA runner" appeared from lower-casing the first letter; the last two axis labels collided on the trend chart; the Test Repository ID column wrapped.
7. **Long tables.** Adapter capability lists and the runs table were cramped next to side panels and were re-laid out.

## 7. Responsive results

Checked at 1440 × 900 and 1280 × 900 in screenshots, and at 375 px in the automated test.

- **Large monitors:** the body is capped at 1680 px.
- **1600 px and below:** the side panels slim down.
- **1500 px and below:** picker captions are hidden; the pickers keep `aria-label`s.
- **1250 px and below:** the Flow Builder properties panel moves below the canvas.
- **1100 px and below:** multi-column grids drop to two columns.
- **760 px and below:** single column; the menu becomes a horizontal bar.

The automated journey test asserts no horizontal page scroll at 375 px on nine screens, and
every screenshot run reported `scrollWidth` equal to the viewport.

## 8. Automated test results (this pass)

| Suite | Result |
|---|---|
| `tests/test_automation_studio_ui.py` | **3 passed** (run twice; the second run includes the dialog regression check). Real Chromium through the SPA. Covers: shell breadcrumb and collapse, getting-started state, environment registration through the dialog, data set, secret, object, Flow Builder (drag and drop, decision, loop, reorder, **undo/redo**, **library search**, save, reopen, step list, technical view, versions, approve), run with evidence, suite, reports, **governance tabs and audit filter**, 375 px. Also permissions (analyst, viewer, non-member org admin) and error states. |
| All other Automation Studio suites: `engine`, `e2e`, `recorder` (real extension), `agent`, `isolation`, `migration`, `browsers`, `locators`, `legacy_execution_scope_revocation` | **57 passed, 1 skipped.** The skip is Firefox, whose binary the workstation OS refuses to start (`spawn EPERM`). |
| Shared security, scope and portal suites: `security_hardening`, `project_membership`, `scope_context`, `scope_context_routes`, `job_scope_revalidation` | **All passed.** |
| `tests/test_portal_ui_review.py` (from another workstream, merged in `316cc4b`) | **9 errors, not caused by this work.** Its Node helper looks for `"\n\n"` markers in `static/portal.js`, which this Windows checkout (`core.autocrlf=true`) has with CRLF endings. `portal.js` is unchanged here. A separate task was suggested to make the helper line-ending independent. |

After these runs, `git status` shows no change under the real `knowledge_base/` or `data/`.
The demo server used for screenshots now has the copilot ingestion scheduler disabled, so it
cannot write to `chroma_db/` or `knowledge_base/`.

## 9. Screenshots

All are under `docs/architecture/automation-studio/screenshots/ui-polish/`.

- `before/` (27): the state at the start of this pass, after `316cc4b`.
- `after/` (32): the same 27 screens and states, so pairs compare directly (`01-overview` … `16-mobile-*`). Plus five interaction states:
  - `s1-recording-waiting-for-extension`
  - `s2-flow-builder-step-selected-library-filtered`
  - `s3-register-environment-modal`
  - `s4-execution-centre-collapsed-menu`
  - `s5-account-menu`

All screens use the isolated demo data: a temp DB and the local fixture app, labelled
*Fixture* throughout. None of it is customer or Oracle Fusion data.

## 10. Files changed (uncommitted)

| File | Change |
|---|---|
| `static/studio.css` | Rewritten as the Studio design system; all existing class names kept. |
| `static/pages/studio.js` | Shell, header, menu, shared helpers (`stSvg`, `stEmpty`, `stKpi`, skeleton, toast, dialog), and all 13 screens plus run detail and Flow Builder as described. |
| `static/index.html` | Asset cache versions only. |
| `core/automation_studio/routes.py` | Read-only additions: `/pulse`; `attention`, `activity` and `running` in `/overview`; `trend`, `bucket` and `by_browser` in `/reports`; `used_by_count`, `folder_counts` and `total` in `GET /tests`. |
| `core/automation_studio/store.py` | `recent_test_events()`, used by the activity feed. |
| `tests/test_automation_studio_ui.py` | Updated for the intentional wording and structure changes; new assertions for collapse, breadcrumb, undo/redo, library search, governance tabs and audit filter, and dialog background. |
| `docs/architecture/automation-studio/14-ui-ux-polish-report.md`, `PROGRESS.md`, `screenshots/ui-polish/**` | This report, the progress record, screenshots. |

## 11. Remaining limitations

- **Drag and drop:**
  - It is mouse-based, using HTML5 drag events; touch devices cannot drag.
  - The keyboard and touch alternatives are double-click or Enter to add at the end, then Up and Down to reorder.
  - There is no zoom or minimap for very large flows.
- **Recorder side panel:** its style is QAVA-consistent but separate (`extension/qava-recorder/panel.css`). It was not restyled in this pass.
- **The portal's own shell is untouched.**
  - On phones the portal's menu button still floats over the Studio's top-left; space is now reserved for it.
  - The portal-wide `text-transform: none` rule means no small-caps labels.
- **Firefox:** not validated on this workstation, because the OS blocks the binary.
- **Live data:** all screenshots and tests use the fixture app; nothing here has been seen against a live Oracle Fusion pod.
- **Documentation:** the Studio API additions are not yet in `docs/architecture/api-routes.md` or CLAUDE.md. That is part of the pending Completion Mandate WS5.
