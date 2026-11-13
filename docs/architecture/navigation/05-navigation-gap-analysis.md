# QAVA — Navigation Gap Analysis

> Part 5 of the IA & Navigation Blueprint. Assessment only — no code was changed to produce this
> document. This deliverable compares the as-built navigation (`01-current-state-sitemap.md`,
> `03-user-journeys.md`) against the approved future-state architecture
> (`02-proposed-information-architecture.md`'s Discover → Author → Manage → Execute → Analyse →
> Govern lifecycle and its 5 decisions) and classifies every confirmed gap. Every finding below is
> grounded in a real `file:line` read this session — nothing is inferred from the planning docs
> alone.

## Severity definitions (used exactly as given, no deviation)

| Severity | Definition |
|---|---|
| **Critical** | Broken navigation, inaccessible destinations, or loss of user context. |
| **High** | Duplicate entry points, missing return paths, or broken workflow transitions. |
| **Medium** | Inconsistent navigation patterns, breadcrumbs, page orientation. |
| **Low** | Visual polish and minor usability improvements. |

## Finding summary

| # | Finding | Severity | Lifecycle stage(s) | Addressed by (Deliverable 2) |
|---|---|---|---|---|
| F1 | Journey 4 — Suite creation and execution split across two non-interoperating API namespaces | **Critical** | Manage ↔ Execute | Decision 1 |
| F2 | Journey 7 — Impacted-tests rows have no links; "Release Assurance" pointer is unlinked text | **Critical** | Analyse | Decision 1 (+ Decision 4 fix separately needed) |
| F3 | Journey 1 — OTM scenario-to-flow hand-off has no coded path from Discover into Author | **Critical** | Discover → Author | Decision 2 |
| F4 | Journey 3 — Flow Builder has no return control after save or at any time | **High** | Author | (not explicitly covered by Decisions 1–5; see Gaps Not Covered) |
| F5 | Legacy Flow Builder is a second, orphaned entry point still reachable 3 ways after its sidebar retirement | **High** | Author | Decision 2 |
| F6 | Environments blocked-delete collapses a structured backend reason into a plain-text toast | **Medium** | Govern (Studio Configure) | Not explicitly covered — recommend folding into Decision 5's dialog work |
| F7 | Training Guide hidden pseudo-area mis-highlights the rail as "Test Repository" | **Low** | Author | Trivial fix, not currently scheduled |
| F8 | Stale "frontend/demo-only, no backend" comment on the legacy automation page | **Low** | Analyse | Decision 1 (explicitly calls this out) |
| F9 | `feature-adoption.js` / `config-review.js` never call `navigateTo()` — no drill-down from either report to a test/execution | **Medium** | Analyse | Not explicitly covered — recommend scoping into the Decision 1 rename |

---

## F1 — Suite creation → execution split across two unrelated API namespaces

**Severity: Critical** (loss of user context / inaccessible destination — a suite created in one
system is invisible in the other, which the user has no way to know).

**Evidence:**
- Legacy `automation` page's suite list/run calls: `app.py:8279` (`GET
  /api/copilot/projects/{project_id}/automation-suites`), `app.py:8295` (`POST
  .../automation-suites`), `app.py:8310` (`POST .../automation-suites/{suite_id}/run`). Frontend
  caller: `static/portal.js:5753`, `:8134`, `:9826` (`_automationRunSuiteReal`).
- Automation Studio's own suite model, a completely separate router prefix: `core/automation_studio/
  routes.py:49` (`_P = "/api/studio/projects/{project_id}"`), `:1110-1113` (`GET {_P}/suites`),
  `:1116` (`POST {_P}/suites`), `:1122` (`PUT {_P}/suites/{suite_id}`), `:1141` (`POST
  {_P}/suites/{suite_id}/run`).
- No creation UI exists in the legacy page: `static/portal.js:8561` renders only a **Run Suite**
  button (`_automationRunSuiteReal`) per listed suite; no `createSuite`/"New Suite" string exists
  anywhere in `portal.js`'s automation section (confirmed by grep across the file).
- The one cross-link between the two systems points at the wrong editor, not at suite
  interoperability: the legacy suite inspector's Actions tab (`static/portal.js:8765-8771`) renders
  *"Flow-level approval exists separately in Flow Builder"* and links
  `onclick="navigateTo('flow-builder');fbInit();automationInspectorClose();return false"` — i.e. the
  **legacy, sidebar-retired** Flow Builder (`static/pages/flow-builder.js`), not Automation Studio's
  own `builder` area.

**Affected screens/files:** `automation` (legacy, portal.js `automationInit` at `portal.js:8016`),
Automation Studio's Test Suites (`static/pages/studio.js`, `stSuites`/`stSuiteEdit`), `app.py`
(legacy routes), `core/automation_studio/routes.py` (Studio routes).

**User impact:** A user who creates a suite in Studio and later opens the legacy `automation` page
(reachable from the same sidebar, described in `01-current-state-sitemap.md` §3 as "two unrelated
products sharing a sidebar") will not find it — and vice versa. There is no error, no redirect, no
indication that a second suite system exists; the suite silently appears to not exist in whichever
surface the user didn't create it from.

**Recommended correction:** Implements Decision 1 exactly as scoped — retire the legacy page's suite
list/run surface, keep only Coverage KPIs + Release Comparison (renamed "Release Coverage &
Comparison," moved to Analyse), and route all suite creation/execution exclusively through Studio's
`/api/studio/.../suites` namespace. Any "Run Suite" action remaining anywhere outside Studio must
deep-link into Studio's Execution Centre rather than call the legacy endpoint.

**Dependencies:** Must land together with F2 (same legacy page) and the Decision 1 rename; the stale
`index.html:2537-2540` comment (F8) should be corrected in the same change since it documents the
surface being retired.

**Acceptance criteria:**
- The legacy `automation` page's suite list, "Run Suite" button, and the `/api/copilot/.../
  automation-suites*` frontend calls are removed; Coverage/Comparison tabs remain, fed from their
  existing data sources.
- The suite-inspector Actions-tab link is removed (or repointed at Studio's `builder`, consistent with
  Decision 2) since the legacy Flow Builder it names is also being retired.
- A single suite, created once in Studio, is the only suite a user can find or run anywhere in the
  product.

---

## F2 — Reports → failure → test/execution: dead links in the legacy "Failed & Impacted Tests" tab

**Severity: Critical** (inaccessible destination from a reporting view the product explicitly
surfaces as the place to investigate failures).

**Evidence:**
- `static/portal.js:9080-9099` (`_automationRenderImpacted`): every `<tr>` (`:9088`) is rendered with
  no `onclick`/`href` of any kind — confirmed by reading the full render function, which only
  interpolates text cells (`test_id`, `name`, `module`, `release`, `failure_type`, `severity`,
  `status`, `action`).
- Directly contrasted by the adjacent Runs tab's renderer in the same file,
  `_automationRenderRuns` (`portal.js:9101-9120`): its `<tr>` (`:9108`) **does** carry
  `onclick="automationRunDetailOpen(${jsArg(r.run_id)})"` — i.e. the same page is internally
  inconsistent, not just missing one feature uniformly.
- Empty-state text at `portal.js:9085`: *"No impacted tests are listed here. Release-impacted tests
  for a project are on the Release Assurance page."* — rendered as plain `<td>` text, not a link (no
  `onclick`/`href` in that string).
- Confirmed by `03-user-journeys.md` Journey 7 that the Release Assurance page it points to is itself
  "fed from 3 unrelated sources" (see `portal.js:9317` comment, "Phase 9 — Release Assurance. Four
  panels fed by THREE unrelated sources") and is not a drill-down target for a specific test/run.
- `feature-adoption.js` and `config-review.js` never call `navigateTo()` at all (zero matches by
  grep in either file) — confirmed separately as F9 below since it's a distinct root cause (no
  drill-down capability exists in those pages at all, vs. impacted-tests rows that are simply
  unlinked).

**Affected screens/files:** legacy `automation` page's Impacted tab (`portal.js:9080-9099`), its Runs
tab (`portal.js:9101-9120`, used here as the working-pattern reference), Release Assurance panel
(`portal.js:9317` onward).

**User impact:** A user investigating a release-impacted test failure reaches a table that looks
identical in style to the clickable Runs table next to it, but nothing responds to a click. The
product's own pointer text ("...are on the Release Assurance page") requires the user to
self-navigate with no link, and arriving there does not even complete the drill-down — it's a
one-way reference, not a destination.

**Recommended correction:** Either (a) as part of Decision 1's retirement of this page's test/suite
surfaces, drop the Impacted tab entirely and surface release-impacted tests only from the Analyse
stage's renamed report with real row links into Studio's Execution Centre / Test Repository, or (b)
if kept pending the full retirement, add `onclick` row handlers mirroring `_automationRenderRuns`'s
pattern (`automationRunDetailOpen`-equivalent for impacted tests) and convert the empty-state
sentence into an actual link.

**Dependencies:** Same migration window as F1 (same page, same retirement decision).

**Acceptance criteria:**
- Every row in whatever replaces/retains the impacted-tests view is clickable and lands on the
  specific test or run record, consistent with the Runs tab's existing pattern.
- The "Release Assurance" pointer, if it still exists in any form, is a real link, not plain text.

---

## F3 — Discover → scenario generation → automation: no coded hand-off from the OTM/taxonomy path

**Severity: Critical** (inaccessible destination — the generation result has literally nowhere to
go).

**Evidence:**
- Taxonomy Coverage's "Generate E2E Flows" button: `static/portal.js:10247` (`onclick="_taxCovStartJob(this)"` with `data-mode="e2e_flows"`).
- Backend call: `static/portal.js:10314` `POST /api/taxonomy/coverage/close-gaps`, matching
  `app.py:2394` (route pattern registration) and `app.py:12531` (`@app.post("/api/taxonomy/coverage/
  close-gaps")`).
- Completion handling, `static/portal.js:10332-10349` (`_taxCovPollJob`): on `job.status === 'complete'`
  (`:10338-10346`), the only UI update is a checkmark count plus an Excel download link
  (`data-dl="/download/${jobId}?format=excel"`, `:10344`). There is no `stGo`, `navigateTo`, or any
  other hand-off call anywhere in this function — confirmed by reading the full function body.
- The only real OTM-scenario-to-flow pipeline lives in the legacy, already-orphaned
  `static/pages/flow-builder.js:658-662` (own comment: *"Talks only to
  `/api/copilot/projects/{id}/otm-scenario-library`..."*), and its generate-from-scenario call at
  `flow-builder.js:971` (`POST .../flow-versions/{id}/generate-from-otm-scenario`). Confirmed by grep
  that **zero** references to `otm` exist in `static/pages/studio.js` — Automation Studio's own
  Discovery area has no knowledge of the OTM scenario library at all.
- By contrast, Studio's own document-driven Discovery path (a *different* kind of "discovery," from
  uploaded functional documents rather than the OTM taxonomy) does correctly hand off:
  `static/pages/studio.js:518-529` (`stGenerateFlow`/`stDoGenerate`) calls `POST .../processes/{id}/
  generate-flow` and then `stGo('builder', t.id)` at `:528` — this one path works end-to-end. The
  broken path is specifically the OTM/taxonomy-coverage → scenario library route, not Studio's
  Discovery area in general.

**Affected screens/files:** `taxonomy-coverage` section of `static/portal.js` (`:10075-10349`),
legacy `static/pages/flow-builder.js` (the only reachable OTM path), Studio's `discovery` area
(`static/pages/studio.js`, does not yet host this capability).

**User impact:** A user who runs "Generate E2E Flows" from Taxonomy Coverage gets a completed job and
a spreadsheet, with no way to turn that into an editable test or automation from the page they're on.
The only working OTM-scenario path requires separately discovering and opening the legacy,
sidebar-retired Flow Builder — effectively invisible to a new user following the sidebar.

**Recommended correction:** Implements Decision 2 exactly as scoped — port the OTM-scenario-to-flow
hand-off (`/api/copilot/projects/{id}/otm-scenario-library`, scenario picker, `generate-from-otm-
scenario`) into Studio's `discovery` area, reusing the same `stGo('builder', id)` hand-off pattern
already proven at `studio.js:528`. Until that port lands, at minimum add a hand-off link from
Taxonomy Coverage's completion state into either Studio Discovery or the legacy Flow Builder (whichever
exists at time of the fix) so the dead end is closed immediately.

**Dependencies:** Must happen before the legacy `flow-builder.js` is deleted (Decision 2 explicitly
orders this: port first, then remove the Ctrl+K entry, then remove the suite-inspector deep link,
then delete the file) — deleting it first would delete the only working capability outright.

**Acceptance criteria:**
- Completing "Generate E2E Flows" (or an equivalent OTM-scenario path moved into Studio Discovery)
  lands the user in an editable test in Studio's Flow Builder, with no intermediate dead end.
- The legacy `flow-builder.js`'s OTM capability has an equivalent, reachable replacement before the
  file is deleted.

---

## F4 — Flow Builder: no return control after save

**Severity: High** (missing return path — matches the High definition precisely; this is not a loss
of context in the sense of Critical, since the user stays oriented inside the same test, but there is
no workflow transition back to where they came from).

**Evidence:**
- `static/pages/studio.js:1179-1187` (`fbSave`): after `POST .../tests/{id}/versions`, it calls
  `await stBuilder(t.id)` (`:1184`) — re-opens the **same** editor for the **same** test. No branch
  returns to Repository, Components, or wherever the test was opened from.
- The editor header (`static/pages/studio.js:834-845`, `fbRender`) renders exactly three action
  controls: **▶ Run** (`:838`), **Save version** (`:839`), and a **More…** dropdown (`:840-844`,
  `fbMore`). No back/return control exists in this header — confirmed by reading the full header
  markup.
- `fbMore` (`studio.js:1188-1216`) handles `submit/approve/reject/retire/restore`, `versions`,
  `guide`, `history`, `params`, `extract`, `duplicate`, `delete`, `parameterise`, `variants` — the
  **only** branch that calls `stGo()` to a list view is `delete` (`:1201-1206`, `stGo(t.kind ===
  'component' ? 'components' : 'tests')`), and it does so only because the test no longer exists to
  stay open on.
- The one `← Back to test` control that does exist in this file belongs to a different sub-screen
  (Training Guide, `studio.js:1570`, `onclick="stGo('builder', ${testId})"`), not to the editor
  itself, and it returns *into* the editor, which is the opposite direction from what this finding
  needs.
- The breadcrumb (`studio.js:180`, `.st-crumbs`) is single-level and names only "Automation Studio /
  {current screen label}" — it never grows a second segment for "Test Repository / {test name}", so
  it cannot serve as an implicit way back either.

**Affected screens/files:** `static/pages/studio.js:1179-1187` (`fbSave`), `:834-845` (`fbRender`
header), `:1188-1216` (`fbMore`), `:180` (breadcrumb).

**User impact:** A user who opens a test from the Repository to make one change has no single-click
way back to that list — confirmed exactly matching `03-user-journeys.md` Journey 3. The only exits
are the rail (loses the open test with no "are you sure" other than the unrelated unsaved-changes
check at `studio.js:311`) or deleting the test.

**Recommended correction:** Not explicitly one of Decisions 1–5, but a natural extension of Decision
5 (shared breadcrumb component) — give the breadcrumb a second segment for the open test
(`Automation Studio / Test Repository / {test_key}`) that is itself a clickable return control, and/or
add an explicit "← Back to Repository" (or Components) button in the editor header next to Save,
remembering which list the editor was opened from.

**Dependencies:** Should land together with Decision 5's breadcrumb work since the correct fix is the
breadcrumb growing a segment, not a one-off button; needs the originating list type (`tests` vs.
`components`) threaded through `stBuilder`'s open call.

**Acceptance criteria:**
- From any entry point into Flow Builder (Repository row, Components row, Reports row, recording
  hand-off), a single click returns the user to that originating list without losing filters/scroll
  position, both before and after a save.
- Save no longer silently reopens the same editor as its only possible next state.

---

## F5 — Legacy Flow Builder: orphaned entry point still reachable 3 ways

**Severity: High** (duplicate entry point — two "Flow Builder" destinations with the same name,
confirmed still reachable despite the 2026-11-04 sidebar retirement).

**Evidence:**
- Sidebar entry commented out: `static/index.html:127-133` — the comment itself states *"RETIRED from
  the sidebar (2026-11-04, Automation Studio decision D9)... The legacy page stays reachable via
  `navigateTo('flow-builder')` for existing flows"* — i.e. the retirement was deliberately partial,
  not a full removal.
- Still reachable via the command palette: `static/pages/product-shell.js:21` (`PRODUCT_PAGE_META`
  entry `"flow-builder": ["Design & build", "Flow Builder"]`) and `:53` (`PRODUCT_COMMANDS` row
  `["Flow Builder", "Design governed automation flows", "flow-builder", "fbInit"]`) — both still
  present, confirmed by reading the file; this is exactly what `02-proposed-information-
  architecture.md` Decision 2 names as the thing to remove ("`product-shell.js`'s
  `PRODUCT_COMMANDS`/`PRODUCT_PAGE_META` rows").
- Still reachable via the legacy automation page's suite inspector: `static/portal.js:8770`
  (`onclick="navigateTo('flow-builder');fbInit();...">Flow Builder</a>`), same evidence as F1.
- The page container itself remains mounted: `static/index.html:2899-2900` (`<div id="page-flow-
  builder" class="page hidden">`) and its script is still loaded unconditionally:
  `static/index.html:3923` (`<script src="/pages/flow-builder.js?v=20260826b"></script>`).

**Affected screens/files:** `static/index.html:127-133`, `:2899-2938`, `:3923`;
`static/pages/product-shell.js:21,53`; `static/portal.js:8770`; `static/pages/flow-builder.js`
(1,129 lines, unchanged).

**User impact:** A user has no reliable way to know which "Flow Builder" they are in — the name is
identical in both the command palette and Studio's rail, but they are different data models with no
migration path between an edit started in one and continued in the other (per `01-current-state-
sitemap.md` §4).

**Recommended correction:** Exactly Decision 2's ordered sequence: port the OTM capability (F3) first,
then remove the `PRODUCT_COMMANDS`/`PRODUCT_PAGE_META` rows, then remove the suite-inspector deep
link (made moot by F1's fix anyway), then delete `flow-builder.js` and its container/script tag only
once nothing references it.

**Dependencies:** Strictly depends on F3 landing first (porting the OTM capability) — this is already
stated as an ordering constraint in Deliverable 2 and is repeated here because it is the one finding
in this document where sequencing, not just scope, matters.

**Acceptance criteria:**
- No command palette entry, sidebar entry, or in-app link reaches `static/pages/flow-builder.js`
  after the change.
- `flow-builder.js`, its container div, and its script tag are deleted from `index.html` only after
  the above is verified true (not before, to avoid a dangling reference per Decision 2's own caution).

---

## F6 — Environments: blocked-delete collapses a structured reason into a plain-text toast

**Severity: Medium** (inconsistent navigation/feedback pattern — the data to do this right already
exists server-side; this is a presentation gap, not a lost destination or workflow break).

**Evidence:**
- Backend already returns a structured reason: `core/automation_studio/routes.py:384-396`
  (`delete_env`) — on a blocking dependency, returns `JSONResponse(status_code=409, content={"detail":
  "...", "dependencies": deps})` where `deps` is built by `_dependency_text`
  (`routes.py:369-382`), itemizing active runs, recordings, suites, schedules, and agents by name.
- Frontend discards all of that structure: `static/pages/studio.js:1717-1721` (`stEnvDelete`) — uses
  a native `confirm()` dialog (`:1718`) before the call, and on failure only does `stMsg(e.message,
  'bad')` (`:1720`), a one-line toast carrying at best the `detail` string, never the `dependencies`
  object's per-category breakdown.
- Same pattern for deactivate: `studio.js:1711-1715` (`stEnvToggle`) also uses a plain `confirm()`
  (`:1712`) rather than a structured dialog.
- `01-current-state-sitemap.md` §7 and `03-user-journeys.md` Journey 6 both already note that
  `ui-kit.js`'s focus-trap/dialog manager (`ui-kit.js:493-584`) auto-applies to any
  `.modal-overlay`-class element, so a structured dialog here needs no new plumbing — only a new
  modal markup consuming the already-returned `dependencies` object.

**Affected screens/files:** `core/automation_studio/routes.py:369-396` (backend, correct and
unchanged), `static/pages/studio.js:1711-1721` (`stEnvToggle`/`stEnvDelete`, the gap).

**User impact:** A user blocked from removing an environment sees only a generic toast (e.g. "This
environment is still in use: 2 run(s) queued...; suite(s) that run here: ...") rather than a
readable, structured list — usable but less orienting than the backend already supports.

**Recommended correction:** Replace the native `confirm()` + toast-on-409 pattern in `stEnvDelete`/
`stEnvToggle` with a `stModal` consuming the 409 response's `dependencies` object directly (itemized
by category, matching `_dependency_text`'s own grouping), reusing the existing auto-applied dialog
plumbing.

**Dependencies:** None blocking; can ship independently of the other findings. Natural fit alongside
Decision 5's dialog/breadcrumb polish pass.

**Acceptance criteria:**
- A blocked environment delete/deactivate shows a structured, itemized list (active runs, recordings,
  suites, schedules, agents) in a dialog, not a single-line toast.
- The existing backend contract (`detail` + `dependencies`) is unchanged — this is frontend-only.

---

## F7 — Training Guide hidden pseudo-area mis-highlights the rail

**Severity: Low** (visual/orientation polish — the correct screen loads and the breadcrumb is
accurate; only the rail highlight is wrong).

**Evidence:**
- `static/pages/studio.js:315`: `const navArea = area === 'guide' ? 'tests' : area;` — an explicit,
  intentional-looking mapping that highlights "Test Repository" in the rail whenever the hidden
  `guide` pseudo-area is open.
- Contrast with the breadcrumb on the same line's neighbor, `studio.js:317`, which correctly shows
  `'Training guide'` as the crumb text — so only the rail, not the crumb, is wrong.
- The Training Guide screen itself (`stGuide`, `studio.js:1568-1575`) has its own `← Back to test`
  control (`:1570`), confirming it is reachable and functions as a sub-screen of a test, consistent
  with `01-current-state-sitemap.md`'s description of it as a hidden pseudo-area.

**Affected screens/files:** `static/pages/studio.js:315` (`stGo`), `:1568-1575` (`stGuide`).

**User impact:** Minor — a user reading a Training Guide sees "Test Repository" highlighted in the
rail even though they aren't on that screen and didn't navigate there; the breadcrumb (correct) and
the content (correct) are the stronger orientation signals, so this is not disorienting enough to be
High, but it is a real, confirmed inconsistency.

**Recommended correction:** Either give `guide` its own (still rail-hidden) highlight state that
clears all rail items, or explicitly document in a comment that `tests`/`components` is the
intentional fallback highlight depending on which list the test came from (today it always picks
`tests` regardless of `t.kind === 'component'`, which is itself an additional small inaccuracy for
component guides).

**Dependencies:** None.

**Acceptance criteria:** Opening a Training Guide for a test highlights the correct originating rail
item (or no item, if that's the chosen fix) instead of unconditionally highlighting "Test Repository."

---

## F8 — Stale "frontend/demo-only, no backend endpoints" comment on the legacy automation page

**Severity: Low** (documentation drift — no user-facing navigation impact, but a confirmed,
code-contradicted claim worth fixing regardless of the IA decision, as `01-current-state-sitemap.md`
§3 already flags).

**Evidence:**
- `static/index.html:2537-2540`: *"Frontend/demo-only. Data source: static/automation_data.js
  (AutomationDataProvider — mock data, no backend endpoints exist yet)."*
- Directly contradicted by real, callable backend routes used throughout the same page: `app.py:8279,
  8295, 8310, 8388` (automation-suites family), and by a later, accurate comment acknowledging the
  drift: `static/portal.js:7971-7978` ("Phase 5" swap to real per-project data, referenced in
  `01-current-state-sitemap.md:126`).

**Affected screens/files:** `static/index.html:2537-2540`.

**User impact:** None directly (a code comment, not UI), but it is a confirmed maintenance-confusion
risk — a future engineer reading this comment would wrongly conclude the page has no real backend
and could duplicate work or make unsafe assumptions when touching it.

**Recommended correction:** Update or delete the comment to reflect the page's real, partially-wired
state, ideally as part of the Decision 1 rename (since the whole page is being restructured anyway).

**Dependencies:** None; trivially bundleable with F1/F2's change.

**Acceptance criteria:** The comment at this location accurately describes the page's real data
sources once the Decision 1 rename lands (or is removed if the page's new, narrower scope makes it
moot).

---

## F9 — `feature-adoption.js` / `config-review.js`: no drill-down from a reported issue to a test/execution

**Severity: Medium** (inconsistent navigation pattern across Analyse-stage reporting pages — two
other reports share the same shape of gap as F2 but via a different mechanism: total absence of
cross-navigation rather than unlinked rows).

**Evidence:**
- Confirmed by grep (already recorded in `03-user-journeys.md` Journey 7): zero matches for
  `navigateTo(` in either `static/pages/feature-adoption.js` or `static/pages/config-review.js`.
- This is a distinct root cause from F2: F2's impacted-tests table renders rows that look clickable
  (same table styling as the adjacent Runs tab) but have no handler; these two pages never attempt
  row-level navigation anywhere in their code, so there's no inconsistent-looking affordance, just an
  absent capability.

**Affected screens/files:** `static/pages/feature-adoption.js`, `static/pages/config-review.js`
(entire files, no specific drill-down function to cite since none exists).

**User impact:** A user reviewing feature-adoption relevance/effort findings or a configuration-review
mismatch has no way to jump from a flagged row to the test or execution that would verify or address
it — every investigation must be done by manually renavigating and re-searching.

**Recommended correction:** Not one of Decisions 1–5 explicitly, but a natural companion to Decision
1's Analyse-stage consolidation: once the renamed "Release Coverage & Comparison" report and Reports &
Analytics both support real row-level navigation (per F1/F2's fixes), extend the same pattern to
Feature Adoption and Configuration Review so every Analyse-stage screen has consistent drill-down
behavior.

**Dependencies:** Best sequenced after F1/F2 establish the reference pattern, to avoid inventing a
third different drill-down mechanism.

**Acceptance criteria:** Both pages support navigating from a specific flagged item to its related
test/execution record, using the same navigation primitive the fixed Reports & Analytics / Release
Coverage pages use.

---

## Gaps not explicitly covered by Decisions 1–5

Two confirmed findings (F4, F6) don't map cleanly onto one of the five named decisions in
`02-proposed-information-architecture.md`. Both are natural extensions of Decision 5 (shared
breadcrumb/dialog primitives) rather than contradictions of it, and are called out explicitly here so
they aren't silently dropped between the IA proposal and implementation:
- F4 (no return control) needs the breadcrumb to grow a second segment for an open record — Decision
  5 names growing a segment as a goal ("Neither grows a segment for an open record" is listed as a
  problem in `01-current-state-sitemap.md` §6) but doesn't itemize Flow Builder specifically as the
  implementation target. This document makes that target explicit.
- F6 (blocked-delete toast) needs a new structured dialog, not a new mechanism — `01`'s §7 already
  notes the dialog manager auto-applies to any new modal, so this is small, scoped, and should not be
  deferred past the breadcrumb work just because it isn't named in Deliverable 2.

## What was checked and found NOT to be a navigation defect

- Journey 2 (Record → edit → save) and Journey 5 (Execution Centre drill-down) were re-verified
  against `01`/`03` and the code read in this pass (`studio.js:1101-1120`, run-detail flow) and are
  confirmed coherent — not included above as findings, consistent with the existing user-journeys
  document.
- Journey 6's connection-check-in-card behavior (`stEnvSignIn`, `studio.js:1716`) is a deliberate,
  consistent pattern, not a defect — only the blocked-delete toast (F6) within that journey is a real
  gap.
