# QAVA — Navigation Standards

> Part 4 of the IA & Navigation Blueprint. This is a specification for implementers, not a
> rationale document — `01-current-state-sitemap.md` has the evidence, `02-proposed-information-
> architecture.md` has the decisions, `03-user-journeys.md` has the broken flows. Every rule below
> traces to one of those three or to code cited inline. Rules written as **PROPOSED** describe
> behavior that does not exist yet and must be built; everything else states today's real,
> already-shipped behavior that must be preserved or is the baseline a PROPOSED rule changes.
>
> No application code is touched by this document.

---

## 0. Foundations this spec builds on (do not re-derive)

- Routing: `static/portal.js:762-809` (`_PAGE_URL_SEGMENT`, `_routeFromPath`, `_applyRoute`),
  `static/portal.js:875-886` (`navigateTo`), `static/portal.js:944-1005` (`_doNavigate`).
- Back stack: `static/portal.js:888-930` (`_pdNavStack`, `navigateBack`, `_pdUpdateGlobalBackBar`),
  markup `static/index.html:320-322` (`#pd-global-back-bar`).
- Project context: shared topbar switcher `#product-project-context`
  (`static/index.html:293`, init `static/pages/product-shell.js:377-444`).
- Design tokens: `static/style.css:8-17` (`--ib-red`, `--ib-red-dark`, `--ib-red-text`,
  `--ib-charcoal`, `--ib-red-soft`, `--ib-action`/`--ib-action-hover`), `static/style.css:49`
  (`--sidebar-w: 228px`), `static/style.css:571-572` (`body.studio-fullwidth` collapses it to `0px`
  for Automation Studio).
- Shared primitives already in `static/ui-kit.js`: `showToast` (:230), `uiConfirm`/`uiPrompt`
  (:392-419), `errorState`/`emptyState`/`loadingState` (:171-189), `fieldError` (:426), the global
  focus-trap/Esc manager over `DIALOG_SEL` (:495-584), `enhanceClickable`/keyboard activation
  (:591-610, :660-667), `setupNavDrawer` (:671-712). **No breadcrumb primitive exists today** — this
  is the gap Decision 5 (`02-proposed-information-architecture.md`) closes; §2 below specifies it.

---

## 1. Global navigation

1.1. **One persistent sidebar, one exception.** The global sidebar (`nav.sidebar`,
`--sidebar-w: 228px`) stays mounted on every page except Automation Studio, which replaces it with
its own full-height rail (`st-rail`, `studio.js:170`) and collapses the global one via
`body.studio-fullwidth` (`portal.js:986`, `style.css:571-572`). This is the one approved exception
to "one sidebar" (Decision 3) — do not add a second page-owned rail anywhere else; any future
full-area module reuses the global sidebar.

1.2. **Active-section highlighting is mandatory and automatic.** `.nav-item.active` is set by
`_doNavigate` (`portal.js:979-980`) for every page reachable from the sidebar — no page may bypass
`navigateTo`/`_doNavigate` to swap content, or the sidebar highlight silently desyncs from what's
on screen. Inside Automation Studio, the rail's own area highlighting (`st.area`, `studio.js:314`)
is the equivalent mechanism and must stay in sync with `stGo`.

1.3. **Known highlight bug to fix as part of this work (not a new rule, a confirmed defect):**
Studio's Training Guide area mis-highlights "Test Repository" in the rail
(`01-current-state-sitemap.md` §2, Training Guide row). **PROPOSED:** the rail highlight must match
`st.area === 'guide'` exactly — add a `guide` case to whatever keys the rail's active-item lookup
(currently falling through to `tests`), it must not silently inherit another area's highlight.

1.4. **Section labels follow their contents.** Sidebar group labels (`sidebar-section-label`) and
their preceding divider are hidden automatically when every item under them is feature-scoped away
(`portal.js:452-472`, `_applyFeatureScope`). Any new sidebar section must have its items carry
`data-page` so this logic continues to apply — do not hand-hide a label in a one-off way.

1.5. **Expand/collapse:** the sidebar itself does not collapse/expand on desktop today — it is
always full-width or (Studio only) hidden. Below 820px it becomes a slide-in drawer via
`setupNavDrawer` (`ui-kit.js:671-712`, `nav-open` body class, scrim, Esc-to-close, focus returns to
the toggle button). **PROPOSED:** no new desktop collapse behavior is introduced by this pass —
out of scope per `02`'s "What does NOT change."

1.6. **Page titles and section orientation.** Every top-level page has an `h1.page-title` in its
own header (e.g. `static/index.html:328`, "Generate Test Cases") and `productShellPageChanged`
(`product-shell.js:377`-area) keeps the product-shell topbar in sync with `_currentPage`. **Rule:**
a page title must name the screen, not the action last taken on it (e.g. "Test Suites", not "Suite
saved") — the title is orientation, not a status line; status goes through `showToast`.

1.7. **Project and environment context sit in the topbar, always visible.** The project switcher
(`#product-project-context`) and the environment pill (`productShellSetEnvironment`,
`product-shell.js:360-375`) are both topbar-level, not page-level — no page may duplicate a
project-picker control in its own header. See §5 for the full project-context contract.

1.8. **Consistent navigation between the main portal and Automation Studio.** Today the only
portal→Studio entry point is the sidebar `AUTOMATION` item and the only Studio→portal exits are the
rail's own "Go to Projects"/"QAVA home" links (`01` §2, Automation Studio row) — there is no
contextual deep-link from a portal page into a specific Studio test/run/suite yet (e.g. Reports &
Analytics does link a row into `stGo('builder', test_id)`, `studio.js:98` of `02`'s table — that
one case already works and is the pattern to copy). **PROPOSED rule:** any future portal page that
references a Studio-owned object (a test, run, suite, environment) must link directly into that
object's Studio area with its id (`stGo(area, id)` semantics), never just to Studio's Overview —
landing on Overview and making the user re-find the object is the same dead-end class as Journey 7's
unlinked "Release Assurance" pointer (`03-user-journeys.md` Journey 7).

---

## 2. Breadcrumbs

**Current state, confirmed (`01-current-state-sitemap.md` §6):** exactly two real breadcrumbs exist
in the whole portal — `.assurance-journey` (a 3-step bar, `index.html:2542-2546`, gating logic
`_gateAssuranceJourneySteps`, `portal.js:408-428`) and Studio's own single-level `st-crumbs`
(`studio.js:180`, `317`). No other page has one. Both are bespoke and independently styled
(`style.css:181-234` and a drifted duplicate at `:6593-6602`). Neither ever grows a segment for an
open record — `studio.js:317` only ever sets one `<b id="st-crumb">` text node to the area label
(`ST_AREA_LABEL[area]`), never the open test's key/name, run id, or object name.

### 2.1 Shared component — **PROPOSED**, lives in `static/ui-kit.js`

Add a `renderBreadcrumb(segments, opts)` function to `ui-kit.js`, next to the other state-markup
helpers (`errorState`/`emptyState`, :171-189), following the same contract those use (pure function,
returns an HTML string, caller inserts it):

```
QavaUI.renderBreadcrumb(segments, opts) -> HTML string

segments: Array<{
  label: string,            // required, plain text (escaped internally, like errorState)
  onclick?: string,         // raw onclick JS, e.g. "stGo('tests');return false" — omit on the
                             // last segment, which is never a link (matches st-crumbs's own
                             // <b id="st-crumb"> non-link final segment, studio.js:180)
  disabled?: boolean,       // renders inert, same visual treatment as
                             // .assurance-journey button[disabled] (style.css:232-234) — reuse,
                             // don't reinvent, since _gateAssuranceJourneySteps already proved
                             // out "disable, don't hide" as the right pattern for scoped accounts
}>

opts: {
  ariaLabel?: string        // default 'Breadcrumb' (matches st-crumbs's existing aria-label)
}
```

Markup it must emit: a `<nav aria-label="...">` wrapping an ordered sequence of `<a href="#"
onclick="...">` (or plain `<b>`/`<span>` for the non-link last segment and any `disabled` segment),
with a separator between each (reuse `<i>/</i>` exactly as `st-crumbs` already does,
`studio.js:180`) so existing `.st-crumbs i` CSS keeps working unchanged. Register one shared CSS
block for it in `style.css` and delete the drifted duplicate (`:181-234` vs `:6593-6602`) as part of
adopting this component — do not leave three breadcrumb stylesheets (old-assurance, old-Studio,
new-shared) live at once.

Callers: `studio.js` must replace its hand-built `st-crumbs` markup (`:180`) and its hand-set
`st-crumb` text (`:317`) with `QavaUI.renderBreadcrumb(...)`. `.assurance-journey` **keeps its
existing gating behavior** (`_gateAssuranceJourneySteps`, disable-not-hide, the "drop the whole bar
below 2 live steps" rule, `portal.js:420-427`) — when it is ported to the shared component, that
gating logic must be preserved exactly, not simplified away, since it's the one piece of
breadcrumb-adjacent code already handling scoped/demo accounts correctly.

### 2.2 Parent-child relationships and record names — rules

2.2.1. A breadcrumb segment must reflect the **real navigation hierarchy** the user actually
traversed to reach the screen, not just the current area's static label. Minimum hierarchy per
screen type:
- Studio list screens (Tests, Components, Objects, Suites, Environments, etc.): `Automation Studio
  / <Area name>` (2 segments — this is what exists today and is sufficient, no record is open).
- Studio editor/detail screens (Flow Builder on an open test, a run detail, an object edit): `Automation
  Studio / <Area name> / <Record name or id>` (3 segments). **PROPOSED — this is the gap**: today
  Flow Builder shows only `Automation Studio / Overview` regardless of which test is open
  (`st-crumb` only ever holds `ST_AREA_LABEL[area]`, never `t.test_key`/`t.name`). The third segment
  must read the real open record — `st.ed.test.test_key + ' ' + st.ed.test.name` for Flow Builder
  (data already loaded into `st.ed.test` by `stBuilder`, `studio.js:781`), the run's own id/suite
  name for run detail (data already available to `stRunDetail`, referenced in Journey 5's "Suite run
  #N" heading, `03` Journey 5).
- Suite run detail specifically closes a named gap: Journey 5 confirms "a suite run's detail page
  shows '↑ Suite run #N'... but there is no breadcrumb segment naming the suite — only the button
  label hints at the hierarchy" (`03-user-journeys.md` Journey 5). **PROPOSED:** the breadcrumb's
  middle segment for a suite-run detail must read the suite's own name, not just "Execution Centre".

2.2.2. Never fabricate a parent segment. If the real parent is ambiguous (e.g. a test that belongs
to multiple suites), the breadcrumb shows only the confirmed, unambiguous parent chain (Area →
Record); do not guess one suite to display.

2.2.3. The final (current-screen) segment is always plain text, never a link — matches
`st-crumbs`'s existing `<b id="st-crumb">` convention (`studio.js:180`) and should not change.

### 2.3 No breadcrumb case

2.3.1. A screen with only one level of real hierarchy under its top-level area (e.g. Studio's
Overview, or any list screen that is itself the area's landing view) shows the 2-segment
`Automation Studio / <Area>` form — this is not "no breadcrumb," it's the minimum form, and must
still render (consistent orientation beats omitting it).

2.3.2. A screen with **no meaningful hierarchy at all** (e.g. a modal's own content, or a page that
is not part of any area-based structure) must not force a breadcrumb — `renderBreadcrumb` returns
`''` when called with a single segment and no parent context worth showing, mirroring
`emptyState`/`errorState`'s existing pattern of callers deciding whether to call them at all. Do not
pad a 1-segment screen with a fake "Home / X" chain just to have two segments.

2.3.3. `.assurance-journey`'s existing "drop the whole bar when fewer than 2 steps are reachable"
rule (`portal.js:424-427`) is the precedent for this: an unreachable or meaningless breadcrumb is
worse than no breadcrumb.

---

## 3. Contextual back navigation

**Current state, confirmed:** two independent, correctly-scoped back mechanisms already exist and
must be preserved as-is:
- The global back bar (`#pd-global-back-bar`, `index.html:320-322`) driven by `_pdNavStack`
  (`portal.js:896-930`): pushed only when leaving a non-sidebar page (`_isSidebarPage` check,
  `portal.js:961-969`), popped by `navigateBack()`, hidden on pages in `_PD_PAGES_WITHOUT_GLOBAL_BACK`
  (`portal.js:904-907`: `testgen`, `impact-detail`, `regression-suite-review`,
  `automation-run-detail`, `release-cycle` — these have their own page-specific back buttons and
  must never show two back controls at once, per the comment at `portal.js:892-895`).
- Execution Centre's own `← All runs` (`stRuns`-adjacent control) which restores filters/segment/
  search from module state (`st.runStatus`/`st.runQ`/`st.runFilter`) without needing pagination
  restore, since the run list is unpaginated (`03-user-journeys.md` Journey 5) — this is the
  reference-quality pattern, confirmed the best-functioning journey in the product (`02`'s "What
  does NOT change").

3.1. **Every editor and nested workflow must have a single-click return control naming its
destination**, not a bare arrow. `← All runs` (Journey 5) is the house style for the label: `←
<Destination name>`, never a bare `←` or generic "Back".

3.2. **Confirmed Critical gap to close — Flow Builder has none.** `fbSave()` (`studio.js:1179-1186`)
POSTs the new version and then calls `stBuilder(t.id)` again — it reopens the **same test**, never
returning to Test Repository/Components/Reports, wherever the user actually came from
(`03-user-journeys.md` Journey 3). The only two ways out of Flow Builder today are the rail (loses
the open test, no confirmation beyond the generic unsaved-changes `confirm()` at `studio.js:311`)
and `fbMore('delete')` (which does correctly call `stGo('tests')`/`stGo('components')` afterward,
but only because the test no longer exists). **PROPOSED:**
- Flow Builder must track which list it was opened from (Test Repository vs. Components vs. Reports
  — the three confirmed entry points, `01` §2 Flow Builder row) at the same point it receives
  `testId` in `stBuilder(testId)` (`studio.js:781`).
- Add an explicit `← Back to <Test Repository|Components|Reports>` control in the Flow Builder
  header, next to (not replacing) the existing Save action.
- `fbSave()` keeps its current "stay in the editor" behavior for Save specifically (saving and
  continuing to edit is a legitimate, common case — do not force a return-to-list on every save),
  but the new explicit back control must exist for the user who saved once and wants to leave.

3.3. **Preserve search/filter/pagination/selection on every return**, not only in Execution Centre.
Any list screen a detail/editor screen returns to must restore its last filter/search/sort/selected
row state the same way `st.runStatus`/`st.runQ`/`st.runFilter` already do for Execution Centre — this
is a portability of an existing pattern, not a new mechanism to invent.

3.4. **Modal/drawer dismissal returns to the originating context** — already correct by
construction: ui-kit.js's focus-trap/Esc manager (`:523-549`) records `__qvReturnFocus` on open and
restores it on close for every element matching `DIALOG_SEL` (`.modal-overlay, .tc-modal-overlay,
.product-command-overlay, .crv-drawer, .fa-drawer, [role="dialog"]`, `ui-kit.js:495`). Any new modal
or drawer need only match that selector (or carry `role="dialog"`) to inherit this for free — do not
hand-roll focus-return logic in a new page module.

3.5. **Suite-run-detail's missing hierarchy cue (Journey 5) is a breadcrumb gap (§2.2.1), not a
back-navigation gap** — its back button already works correctly; only the breadcrumb segment naming
the suite is missing.

---

## 4. Browser history

**Current state, confirmed working correctly and must not regress:**
- `_PAGE_URL_SEGMENT`/`_urlSegmentToPage` (`portal.js:762-783`) give every top-level page (and the
  Projects workspace's tabs, and the legacy Automation page's tabs) a real, spelled-out URL segment
  — per the standing "no URL shortforms" rule, confirmed enforced here (`testmgmt` →
  `test-management`, `runhistory` → `run-history`, `portal.js:776`).
- `_routeFromPath`/`_applyRoute` (`portal.js:805-869`) replay a deep link or a reload correctly,
  including straight into a specific project+tab (`portal.js:836-853`) without the double-fetch race
  the surrounding comment documents having already fixed.
- `popstate` is wired once (`portal.js:871-873`) and re-runs `_applyRoute` with `isPopstate: true`,
  which **refuses to navigate away from a page with a running job** and instead pushes the current
  URL back (`portal.js:823-830`) — browser back/forward can't silently abandon an in-flight job.
- `_routingSilent` suppresses `pushState` while a route is being replayed (`portal.js:787, 799-802,
  832, 863, 868`), which is how deep-link replay avoids creating a second, duplicate history entry
  for the same navigation.

4.1. **No page may call `history.pushState`/`replaceState` directly** — all URL changes go through
`_syncUrl()`/`_buildAppPath()` so the spelled-out-segment rule and `_routingSilent` suppression stay
centralized. A new page module registers its URL shape (if it needs sub-path state, like Projects'
`<id>/<tab>`) by extending `_buildAppPath`/`_routeFromPath`, not by adding its own history calls.

4.2. **Automation Studio does not currently have its own URL segment below `/app/automation-studio`**
(`01-current-state-sitemap.md` §1, Automation Studio row: "not deep-linkable below
/app/automation-studio"). **PROPOSED, scoped deliberately small:** a reload or shared link into
Studio always lands on Overview; this document does not mandate fixing that in this pass (no
decision in `02` requires it), but any future work that does must follow the same
`_PAGE_URL_SEGMENT`-style spelled-out mapping (e.g. `/app/automation-studio/tests/123`, never an
abbreviation), reusing `stGo(area, id)` as the replay target the way `_applyRoute` already reuses
`pdOpenDetail` for Projects.

4.3. **Unsaved-change protection exists today and must be preserved verbatim in two places**, not
merged into one generic mechanism (they protect different things):
- `_pageHasRunningJob` gates sidebar navigation (`navigateTo`, `portal.js:879-883`, shows
  `#nav-warn-modal`) and popstate (`portal.js:823-830`).
- Studio's own `confirm('You have unsaved changes in the Flow Builder. Leave without saving?')`
  (`studio.js:311`) gates leaving the Flow Builder area specifically for dirty-edit state, which
  `_pageHasRunningJob` does not know about. **PROPOSED, small, consistent with Decision 5's spirit
  of reusing shared primitives:** replace this raw `confirm()` with `uiConfirm(...)`
  (`ui-kit.js:392`) for the same structured-dialog, non-native-popup reason the rest of the portal
  already left `alert/confirm/prompt` behind (per `CLAUDE.md`'s UI section) — behavior (the
  leave/stay decision) is unchanged, only the dialog implementation.

---

## 5. Project context

**Authoritative source (Decision 4, `02-proposed-information-architecture.md`): the topbar switcher
`#product-project-context` (`index.html:293`, init `product-shell.js:377-444`) is the one project
context for the whole portal.** `taxonomy-coverage` and Automation Studio (`studio.js:207-208`
already reads `product-project-context` as its first-priority source) already consume it correctly
and need no change. `config-review.js`'s independent `crv.projectId` and the legacy
`window._pdCurrentProjectId`/`window._automationProjectId` globals (`01` §5) are the two confirmed
drift points this decision retires.

5.1. **Every module must read project context from `#product-project-context`'s value first.**
Follow Studio's existing precedence exactly (`studio.js:207-211`): topbar value, if valid and in the
account's visible project list, wins; otherwise fall back to a per-module remembered value (Studio
uses `localStorage['st.pid']`); otherwise the first visible project. **PROPOSED:** `config-review.js`
must adopt this same precedence instead of its standalone `crv.projectId`, and any code still reading
`window._pdCurrentProjectId`/`window._automationProjectId` directly (legacy `automation` page,
`taxonomy-coverage`'s per-project section, `portal.js:3521` and surrounding call sites) must be
repointed at the topbar value as part of retiring those globals — per Decision 1/2, the legacy
`automation` page itself is being retired/renamed, so this repointing happens naturally as part of
that move, not as separate cleanup work.

5.2. **Switching projects while a record is open (editor, detail, run):** **PROPOSED** — the topbar
`change` handler (`product-shell.js:416-426`) today only triggers `navigateTo('projects')` +
`pdOpenDetail`; it does not account for "the user is mid-edit in Flow Builder when they switch the
topbar." Rule: switching the topbar project while an editor has unsaved changes must trigger the
same `uiConfirm` leave-protection as §4.3 before the switch is allowed to proceed; on confirmed
leave, the open editor/detail view closes and the destination screen (whatever area was active)
re-renders scoped to the newly selected project — it must not silently keep showing the old
project's now-stale open record.

5.3. **Switching projects while editing unsaved work** is the same case as 5.2 — one rule, not two:
unsaved-edit protection is keyed off "is there dirty state," not off which specific navigation
action triggered the switch (topbar select vs. sidebar click vs. browser back already share
`_pageHasRunningJob`/Studio's dirty check; the topbar switcher must be wired into the same check,
not a separate one).

5.4. **Records that don't belong to the newly selected project:** any open detail/editor view whose
record's `project_id` no longer matches the topbar's selected project must close rather than
continue showing foreign-project data — this is a tenancy-adjacent correctness rule as much as a
navigation one (see `CLAUDE.md`'s Tenant-Scope Enforcement section for the server-side half of this
guarantee; the client must not even attempt to keep rendering a now-out-of-scope record while the
server would reject further calls for it).

5.5. **Invalid/unavailable project references:** `_applyRoute`'s existing pattern for a deep link
into a project the current account can't see — falling back silently rather than granting access or
breaking the layout (`portal.js:817-821`'s sibling check for `allowed_features`) — is the model.
**PROPOSED:** a topbar reference to a project id no longer visible to the signed-in account (deleted,
membership revoked — see `CLAUDE.md`'s Tenant-Scope Enforcement §Step 3) must fall back to the first
visible project (or "All projects" if none), the same fallback `productShellInit` already applies
when `select.value` can't be set (`product-shell.js:413-415`), never leaving the switcher showing a
stale, now-inaccessible name.

5.6. **Refreshing and restoring project context:** on reload, `productShellInit` re-fetches the
visible project list fresh (`product-shell.js:381-399`) and pre-selects the sole project for a
single-project account (`:413-415`); for a multi-project account, **PROPOSED:** the last-selected
project should be restored the same way Studio already restores `st.pid` from `localStorage`
(`studio.js:210`) — promote that one localStorage key (or an equivalent topbar-scoped key) to cover
the topbar switcher itself, so a multi-project account doesn't land back on "All projects" after
every reload. This is additive to 5.1's precedence order, not a new source of truth: topbar's own
current DOM value (mid-session) still wins over anything restored from storage.

5.7. **Login/account switch already resets this correctly and must stay as-is:** `_onAuthSuccess`
(`product-shell.js` call site, `portal.js`'s auth flow) clears `_pdProjectsCache` and resets
`#product-project-context` to its default `<option value="">All projects</option>` before reloading
the new account's project list (comment block cites exactly this previous-account-leak risk) — do
not change this reset path when wiring in 5.6's persistence, or a second account signing in in the
same tab will inherit the first account's remembered project.

---

## 6. Navigation rules by screen type

**Landing pages** (e.g. `testgen`, Studio Overview):
6.1. No global back bar (`testgen` is explicitly in `_PD_PAGES_WITHOUT_GLOBAL_BACK`,
`portal.js:905`) — a landing page is never "back" from anywhere.
6.2. Breadcrumb is the 2-segment minimum form (§2.3.1) or omitted per §2.3.2 if the page has no
area concept at all.

**List pages** (Test Repository, Components, Object Repository, Test Suites, etc.):
6.3. Row click navigates into the detail/editor carrying the row's id (`stGo('builder', t.id)`
pattern, `studio.js:93,690`) — never open a record without its id in the resulting breadcrumb/back
state (§2.2.1, §3.3).
6.4. Filter/search/sort state must survive a round trip to a detail screen and back (§3.3); it does
not need to survive a full page navigation away via the sidebar (consistent with `_isSidebarPage`
clearing the back stack, `portal.js:961-969` — a sidebar-level navigation is a deliberate "start
over," not a drill-in).

**Detail pages** (run detail, suite-run detail):
6.5. Breadcrumb's middle segment names the real parent object (the suite, for a suite-run — §2.2.1)
rather than only the area label.
6.6. A single, named back control is mandatory (`← All runs` pattern, §3.1) — no bare arrow.

**Editors** (Flow Builder, Object Repository edit, Test Data edit):
6.7. Breadcrumb's final segment names the open record (`test_key` + name — §2.2.1), updated
immediately after a rename/save, since `fbSave()` already re-fetches the record (`studio.js:1184`).
6.8. An explicit, labeled return control to the real entry list is mandatory (§3.2) — Save does not
implicitly mean "and leave."
6.9. Unsaved-change protection via `uiConfirm` (§4.3) gates every exit path: rail click, topbar
project switch (§5.2), browser back/forward, and the new explicit return control from 6.8 alike —
one dirty-check, applied consistently at every exit, not reimplemented per exit path.

**Flow Builder specifically** (in addition to 6.7-6.9, since it's the editor with the confirmed
Critical gap):
6.10. Its 3 internal tabs (canvas/steps/code) are peers of one open record, not separate
breadcrumb levels — the breadcrumb's final segment names the test, not the tab; the tab itself is
shown via the existing in-page tab control, unchanged.
6.11. Entry-point memory (§3.2's "which list did I come from") must survive all three internal tab
switches — switching from Canvas to Code must not forget that the user arrived from Components
rather than Test Repository.

**Tabs and subtabs** (Automation Studio's Test Data datasets|secrets, Governance's 4 sub-tabs,
Projects workspace's 5 tabs):
6.12. A subtab selection is in-page state, not a back-stack entry — consistent with how Projects'
tabs already work (`_PROJECT_TAB_URL_SEGMENT`, carried in the URL's trailing path segment,
`portal.js:776`, not pushed onto `_pdNavStack`). New tabbed screens follow the same rule: tab
selection updates the URL via `_syncUrl`/`_buildAppPath` extension (§4.1), never the back stack.

**Modals and drawers:**
6.13. Must match `DIALOG_SEL` (or carry `role="dialog"`/`role="alertdialog"`) to get focus-trap/Esc/
return-focus for free (§3.4) — this is a hard requirement, not an optimization, since it's the only
mechanism providing keyboard-accessible dismissal portal-wide.
6.14. A destructive confirm (delete, retire) uses `uiConfirm(..., {danger: true})`, which defaults
focus to Cancel (`ui-kit.js:342`) — never roll a custom confirm for a destructive action.
6.15. **Confirmed gap to close (Journey 6, Medium):** Environment deactivate/remove uses a plain
`confirm()` today even though the backend's 409 response already carries a structured "blocked by: N
queued runs, M enabled schedules" reason that is currently collapsed into a single toast line
(`stMsg(e.message, 'bad')`, `03-user-journeys.md` Journey 6). **PROPOSED:** replace that `confirm()`
with a structured `uiConfirm`-based dialog (or a small purpose-built modal using the same
`DIALOG_SEL`-compatible markup) that renders the backend's blocker list as actual list items, not a
flattened sentence — ui-kit.js's focus-trap plumbing needs no changes to support this (§6.13).

**Execution details:**
6.16. Follow the Execution Centre reference pattern exactly (§3, Journey 5) — inline timeline +
lightbox for evidence, not a further nested page; named `← All runs` return; filters preserved. Any
new execution-detail-style screen (e.g. a future config-execution run view) copies this pattern
rather than inventing a new one.

**Reports and analytics:**
6.17. **Confirmed Critical gap (Journey 7):** rows that represent a concrete failure (not just a
test) must be clickable into that failure's test/execution — mirroring the adjacent, already-correct
Runs-tab pattern (`automationRunDetailOpen`) rather than the Impacted-tests tab's current zero-link
behavior (`_automationRenderImpacted`, confirmed by reading the function, `03` Journey 7).
**PROPOSED, applies post-Decision-1 rename ("Release Coverage & Comparison"):** every row in the
renamed surface that names a specific test or run must link to it; a row that only names an
aggregate (a KPI count) does not need a link, but must not claim drill-down capability it doesn't
have (no fake chevron/hover-affordance on a non-clickable row).
6.18. Any pointer text to another page (the "Release Assurance" dead-end text, Journey 7) must be a
real link, never plain unlinked prose — if the destination itself has no further drill-down (the
Impact Analysis page's "Release Assurance" card, which its own code comment admits has nothing
sequencing it), that is a separate, already-flagged gap (see `docs/REVIEW_2026-11-04.md`), but the
pointer itself must still be clickable.
6.19. `feature-adoption.js` and `config-review.js` currently never call `navigateTo()` at all
(confirmed by grep, `03` Journey 7) — **PROPOSED:** any reported issue surfaced on these pages that
names a specific test/execution must link to it the same way 6.17 requires, once these pages are
touched for the project-context unification in §5.1.

---

## Summary of PROPOSED (not-yet-built) items introduced by this document

For implementation tracking — every other rule above states already-shipped behavior to preserve:

| # | Item | Section |
|---|---|---|
| 1 | Fix Studio rail mis-highlighting Training Guide as Test Repository | 1.3 |
| 2 | Deep-link from portal pages into a specific Studio object by id | 1.8 |
| 3 | `QavaUI.renderBreadcrumb()` shared component in ui-kit.js | 2.1 |
| 4 | Flow Builder / run-detail breadcrumb grows a record-name segment | 2.2.1 |
| 5 | Suite-run-detail breadcrumb names the suite | 2.2.1 |
| 6 | Flow Builder gets an explicit `← Back to <list>` control | 3.2 |
| 7 | Replace Flow Builder's raw `confirm()` with `uiConfirm` | 4.3 |
| 8 | `config-review.js` adopts topbar project-context precedence | 5.1 |
| 9 | Topbar project switch gated by unsaved-edit protection | 5.2, 5.3 |
| 10 | Foreign-project open records close on project switch | 5.4 |
| 11 | Topbar falls back cleanly on an invalid/unavailable project reference | 5.5 |
| 12 | Topbar remembers last-selected project across reload (multi-project accounts) | 5.6 |
| 13 | Environment deactivate/remove gets a structured blocked-by dialog | 6.15 |
| 14 | Reports/Impacted-tests rows become clickable into test/execution | 6.17 |
| 15 | "Release Assurance" and similar pointer text become real links | 6.18 |
| 16 | `feature-adoption.js`/`config-review.js` gain navigate-to-issue links | 6.19 |

Items 1, 3-7, 13-16 directly close Critical/Medium gaps already confirmed in `01`/`03`. Items 2,
8-12 implement Decisions 4 and 5 from `02`. None of these are implemented by this document — it is
the specification a developer implements against.
