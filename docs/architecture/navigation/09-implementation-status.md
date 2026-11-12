# 09 — Navigation roadmap: implementation status (as built)

> Written 2026-11-12. Records what Stages B, C and D of `06-implementation-roadmap.md` shipped, and
> what was deliberately held back. Stage A (shared breadcrumb, project-context contract) shipped
> earlier in commit `f6d82782`. Conventions implemented here are the ones in
> `08-routing-and-return-conventions.md`; where the build differs from that document it is said so.
> Frontend only: no route, schema or permission on the server was changed for this work.

## Summary

| Stage | Status | Held back |
|---|---|---|
| A — foundation | Shipped (`f6d82782`) | — |
| B — broken journeys | Shipped | Nothing |
| C — legacy consolidation | Safe part shipped: port, redirects, rename, duplicate entries removed | Deleting `static/pages/flow-builder.js`; removing the earlier suite-run pipeline; removing the legacy backend routes |
| D — consistent experience | Shipped for routing, breadcrumbs, active state, dialogs | Drill-down from Feature Adoption / Configuration Review to a test (gap F9): no test or execution id exists in those pages' data |

## Stage B — what shipped

**Studio URLs (doc 08 §0).** `/app/automation-studio/<area>` for every rail area,
`/tests/<id>`, `/components/<id>`, `/runs/<id>` and `/tests/<id>/training-guide` for records. Only
area words and integer ids appear in a path; search text, filters, project id and tokens never do.
The portal router writes the address (`portal.js`: `_buildAppPath`, `_syncUrl({replace})`,
`_applyRoute` → `stRouteApply`); Studio only reports its sub-path (`studio.js`: `stRoutePath`,
`stComputeRoute`, `stParseRoute`). A bare `/app/automation-studio` still lands on Overview. A bad
path (unknown area, non-integer id) and a record that is gone or belongs to another project resolve
to the parent list with the address replaced and the message "That test is not available in this
project."

**Return to origin (doc 08 §3).** `st.trail` remembers the screens a record was opened from.
Every record view (Flow Builder, run detail, training guide) has one labelled control,
`← Back to <origin>` (`← All runs` when the origin is the Execution Centre list). With no origin
(deep link, reload, after a rail click) it names the record's own list. When the origin is the
history entry directly beneath, the control uses the browser's Back, so Forward returns to the
record. The breadcrumb grew a segment: `Automation Studio / Test Repository / TC-0042`. On return,
the row of the record you came from is scrolled into view and marked. **Save version** is unchanged:
it stays in the editor and adds no history entry. Deleting the open test replaces its address with
the list.

**Unsaved changes (doc 08 §4).** One predicate (`stHasUnsavedChanges`) and one dialog
(`stConfirmLeave`, ui-kit `uiConfirm`: "Leave without saving?" / Stay / Leave) guard every way out
of a Flow Builder with unsaved edits: rail click, back control, breadcrumb link, browser Back and
Forward, links that leave the Studio (`navigateTo`), the command palette, and a project switch.
Reload and tab close use the browser's own prompt (`beforeunload`). Browser Back with a Studio modal
open closes the modal and navigates; modals never own a history entry.

**The four broken journeys.**

1. *Business Process Coverage → generated flows* (`_taxCovPollJob`): the finished job now offers
   "Review queued items", "Build automated tests in Automation Studio" (opens Test Discovery →
   Scenario library) and "Open in job history", each only when the account can open that page.
2. *Flow Builder return*: as above.
3. *Suite creation → execution*: the suite inspector's Actions tab now leads with "Open test suites
   in Automation Studio"; its link to the retired Flow Builder is replaced by a link to the Studio's
   Test Repository.
4. *Failed and impacted tests*: every row opens the execution record for its release
   (`automationImpactedOpen`), the test id looks the test up in the Studio's Test Repository, and the
   "release assurance" pointer in the empty state is a real link.

**Difference from doc 08.** The global Back bar is hidden only on Studio *record* views (they have
their own control). When another page opens a Studio *list* (for example Test Discovery from
Business Process Coverage) the portal's Back bar is what returns the user.

## Stage C — what shipped, and what was held back

**Shipped**

- **Scenario library in Test Discovery** (`studio.js`: `stScenarioLibrary`, `stScenarioCreate`). It
  reads the same governed library (`/api/copilot/projects/{id}/otm-scenario-library`), applies the
  same readiness rule for the button, runs the same grounded generation
  (`.../flow-versions/{id}/generate-from-otm-scenario`), then imports the result into the Test
  Repository as a draft with the existing "import older tests" conversion
  (`/api/studio/projects/{id}/migration/import`) and opens it in the Studio Flow Builder. No new
  server route was needed.
- **Legacy Flow Builder entry points redirect.** `navigateTo('flow-builder')` and
  `/app/flow-builder` land on Test Discovery (address replaced). The command-palette row is removed.
  The page opens only through `legacyFlowBuilderOpen()`, used by the labelled link "open the earlier
  Flow Builder (kept as a fallback)" in the Scenario library tab; there it is titled "Flow Builder
  (earlier version)" under an `Automation Studio /` breadcrumb.
- **Legacy `automation` page renamed "Release coverage and comparison"** (sidebar, page title, tab
  title, command palette, journey step "Coverage and comparison"). The page id and the
  `/app/automation` address are unchanged, so bookmarks keep working. Its duplicate Test Repository
  tab is removed and `/app/automation/repository` redirects to the Studio's Test Repository. It
  reads the topbar project context first (`QavaProjectContext.get()`), links to and from the
  Studio's Reports & Analytics, and the stale "no backend endpoints" comment is corrected.
- **Suite run demoted.** The per-suite "Run Suite" buttons are gone from the list; the suite
  inspector leads with Automation Studio and keeps the run as "Run with the earlier pipeline",
  labelled as a fallback.

**Held back, and why**

| Not done | Why | What unblocks it |
|---|---|---|
| Delete `static/pages/flow-builder.js`, its page container and script tag | Roadmap gate: the port must be validated against real project OTM data and observed for a period first. The port is verified here only with the three routes answered by the test; no project with the governed library registered was available. The legacy page is also still the only editor for the project journey draft and the environment-mapping overlay. | Run the Scenario library hand-off against a project with the library registered; port or retire the journey-draft and overlay editors; then remove the fallback link, then the file. |
| Remove the earlier suite-run pipeline from the page | The suites listed there were created by the earlier pipeline and do not exist in the Studio, so removing the control would remove the only way to run them. No usage data was available. | Decide whether those suites are migrated into Studio suites or retired. |
| Delete the legacy backend routes (`/automation-suites*`, legacy `/flows`) | Out of scope by the roadmap's own rule; the fallback and the scenario generation still call them. | A separate, explicit decision. |
| Move the page to a new "Analyse" sidebar section | No such section exists and the roadmap adds none; the page stays in Release intelligence with cross-links to the Studio's Reports & Analytics. | — |

## Stage D — what shipped

- Area URLs for the whole rail; Back and Forward walk the rail history; reload keeps the area.
- Test Repository and Components keep their filters separately (`st.repo.test` /
  `st.repo.component`), including search text.
- Project switch on a record closes it and shows that area's list for the new project, address
  replaced. Legacy aliases (`/app/test-mgmt`, `/app/run-history`, `/app/flow-builder`,
  `/app/automation/repository`) are corrected with a replace.
- Training guide no longer highlights "Test Repository" unconditionally: nothing is highlighted
  while it loads, then the list the test belongs to.
- **One breadcrumb for pages that are not in the sidebar** (`portal.js`: `_PAGE_NAV_PARENT`,
  `_renderPageCrumbs`, mount `#qv-page-crumbs`): Analysis detail, Regression suite review, Execution
  evidence, Configuration review results, Release cycle and the earlier Flow Builder show
  `Parent / This page` from the shared component, and their parent keeps its sidebar highlight
  (with `aria-current`) however the page was reached. A parent the account cannot open is shown
  inert, not hidden.
- The two drifted `.assurance-journey` CSS blocks are removed; the journey bar is styled only by
  `.qv-steps`.
- Blocked environment removal or deactivation shows an itemised dialog of what still uses the
  environment (runs, recordings, suites, schedules, agents) from the server's 409 body (gap F6).
- No native `confirm()`, `alert()` or `prompt()` remains in `studio.js`: confirmations use the
  portal dialog, form errors are shown inside the open dialog.

**Held back.** Gap F9 (drill-down from Feature Adoption and Configuration Review to a test or
execution): neither page's data carries a test or execution id, so there is no real destination to
link to. It needs a server-side link between a feature or mismatch and a test first.

## Tests

- `tests/test_navigation_stages.py` — static and Node-level: route parsing and path building,
  guards on every exit, hand-offs, redirects, rename, breadcrumbs, and the three security items
  shipped alongside (webhook URL per user, inline-handler lint, booth idle reset).
- `tests/test_navigation_studio_ui.py` — real browser against an isolated server: URLs, Back /
  Forward / reload, back-control labels per origin, per-kind filters, unknown ids, Save version,
  the unsaved-changes dialog on six exit paths, modal and history, delete, legacy redirects, the
  Scenario library hand-off, the renamed page.
- `tests/playwright/navigation.spec.ts` — six added specs for the same behaviours against a running
  dev server (written and compiled; not run in this pass, they sign in to the shared dev server).
- Updated for the rename and the CSS consolidation: `tests/test_shared_breadcrumb.py`,
  `tests/test_ux1_assurance_shell.py`, `tests/playwright/breadcrumb.spec.ts`.
