# 08 — Routing, browser history and return-to-origin conventions

> Stage A, part 3 of the navigation roadmap (`06-implementation-roadmap.md` lines 32-114, acceptance
> criterion 3, lines 90-93). **Documentation only.** Nothing here is built in Stage A. Every new
> behaviour is marked **PROPOSED** with the stage that **SCHEDULES** it (Stage B = broken-journey fixes,
> Stage D = portal-wide pass). Current behaviour is cited file:line as of 2026-11-07. Each question
> has one convention. Stage B and Stage D implement these conventions as written and do not decide
> the policy again for each page.
>
> Builds on, and does not repeat: `04-navigation-standards.md` §3 (contextual back) and §4 (browser
> history), `05-navigation-gap-analysis.md` F4 (Flow Builder has no return control).

---

## 0. Decision: Automation Studio areas get real URL segments

**Decided (coordinator, not reopened here).** Automation Studio areas and record views get real URL
paths:

```
/app/automation-studio                         → Overview (unchanged; existing bookmarks keep working)
/app/automation-studio/<area>                  → that rail area
/app/automation-studio/<area>/<recordId>       → a record view owned by that area
```

**Rationale.** Today the URL stops at `/app/automation-studio`. `_buildAppPath` only adds sub-paths
for `automation` and `projects` (`static/portal.js:789-797`). `stGo` changes `st.area` and re-renders
`#st-body` without touching the URL (`static/pages/studio.js:310-333`). So browser Back from any
Studio screen leaves Studio completely, Forward cannot return to it, and a reload or shared link
always lands on Overview (`01-current-state-sitemap.md` §1). This is the most-used module in the
portal. Losing Back/Forward there causes several confirmed journey breaks: Journey 3 / F4 (no way
back out of Flow Builder) and Journey 5 (run detail cannot be reached by Back). It also blocks the
Stage B hand-offs, which need a stable address to link to.

**Constraints on the decision:**
- **One routing mechanism.** The routes are built on `_PAGE_URL_SEGMENT` / `_routeFromPath` /
  `_applyRoute` (`portal.js:762-872`). Studio never calls `history.pushState` / `replaceState` itself.
  This applies `04` §4.1 to Studio: every URL change goes through `_syncUrl()` / `_buildAppPath()`,
  so `_routingSilent` suppression (`portal.js:787, 799-802`) stays in one place.
- **Scheduling.** Stage B adds the record-level routes it needs: Flow Builder
  (`tests/<id>`, `components/<id>`) and run detail (`runs/<id>`). Stage D adds every remaining area.
  Stage A adds none of them.
- **Backward compatibility.** A bare `/app/automation-studio` (bookmark, old link, the sidebar) must
  keep landing on Overview in every stage.
- **What goes in a URL.** Only an area segment and an opaque integer database id that the UI already
  shows (run `#id`, test id). Never a name, `test_key`, search text, filter value, project name,
  secret name or token. The session token never goes in a URL (CLAUDE.md, Security Controls →
  Tokens). Filters and search stay out of the URL because typed search text can contain customer
  data, and URLs leak into history, logs and referrers.
- **No project id in Studio paths.** The project comes from the single topbar context (Decision 4,
  `04` §5.1; Studio already reads it first, `studio.js:207-211`). If a record id in the URL does not
  belong to the current project, the record call returns an error. The page then follows the §3.4
  fallback (parent list plus a message). It never shows a foreign record.

### 0.1 Segment vocabulary — PROPOSED (Stage B for record rows, Stage D for the rest)

Studio area ids are full English words (`studio.js:12-26`). They are used as URL segments unchanged,
the same way the legacy Automation tab ids already are (`portal.js:792`, "automation tab ids are
already full words"). This follows the no-URL-shortforms rule. No new abbreviation table is added.

| URL | Replays as | Stage |
|---|---|---|
| `/app/automation-studio` | `stGo('overview')` | exists |
| `/app/automation-studio/<area>` for `overview, discovery, record, builder, tests, components, objects, data, suites, runs, reports, environments, governance` | `stGo(area)` | D |
| `/app/automation-studio/tests/<id>` | `stGo('builder', id)` (a test) | B |
| `/app/automation-studio/components/<id>` | `stGo('builder', id)` (a component) | B |
| `/app/automation-studio/tests/<id>/training-guide` | `stGo('guide', id)` | D |
| `/app/automation-studio/runs/<id>` | `stGo('runs', id)` → `stRunDetail(id)` (`studio.js:1467-1468`) | B |
| `/app/automation-studio/builder` | Flow Builder empty state (`studio.js:782-786`) | D |

Rules:
- **The record URL is owned by the record's list, not by the editor.** An open test is
  `tests/<id>`, not `builder/<id>`. Its kind (`t.kind`, used the same way at `studio.js:1201-1206`)
  decides `tests` or `components`. This makes the URL's parent segment the structural parent used
  by the breadcrumb (§3.2) and by the no-origin fallback (§3.4).
- **Suites, objects, datasets, secrets and schedules have no record URL.** Their detail and edit
  views are modals (`stModal`, `studio.js:127-140`), and modals never get history entries (§5).
- **Bad paths.** An unknown area, or a record segment that is not a positive integer (checked with
  the same rule as `stValidPid`, `studio.js:88`), resolves to the area's list. If the area is
  unknown, it resolves to Overview. In both cases the URL is corrected with a **replace** (§1).

### 0.2 Wiring shape — PROPOSED (Stage B)

- `_buildAppPath` (`portal.js:789-797`) gets a third branch: `_currentPage === 'automation-studio'`
  appends the segments that Studio reports through one exported function, `stRoutePath()`. That
  function is derived from `st.area`, `st.ed.test` and `st.runId`. Studio never builds a path string
  anywhere else.
- `_applyRoute` (`portal.js:854-857`) passes `route.rest` for `automation-studio` to Studio. If the
  Studio shell is not mounted yet, this goes through `stInit(area, arg)`, which already accepts
  `(area, arg)` and opens `st.area` once the project resolves (`studio.js:197, 219`). If the shell
  is already mounted (a popstate inside Studio), it calls `stGo(area, arg)` directly and does not
  rebuild the shell. Replay runs under `_routingSilent`, so a replay never pushes a duplicate entry.
- `stGo` calls `_syncUrl()` after it has decided to navigate, meaning after the unsaved-changes guard
  passes (§4). `stRuns()`, the "← All runs" handler (`studio.js:1531`) and `stRunDetail` set
  `st.runId` directly, so they must also end with `_syncUrl()`. Otherwise run detail ↔ list hops are
  missed. `_syncUrl` already does nothing when the path has not changed (`portal.js:802`), so
  re-rendering the same record (for example `fbSave` → `stBuilder(t.id)`, `studio.js:1184`) never
  creates an entry.

---

## 1. Which actions push, replace, or stay in module state

**Rule:** an action that changes *which screen or which record* the user is looking at **pushes** a
history entry. An action that *corrects or canonicalises* the address without the user choosing a
new place **replaces** the current entry. An action that changes *how the current screen is
filtered, sorted, scrolled or tabbed* changes **module state only**. Projects workspace tabs are the
one existing exception and are kept.

Push and replace both go through `_syncUrl`. **PROPOSED (Stage B):** `_syncUrl({ replace: true })`
calls `replaceState` under the same `_routingSilent` guard. Today `_syncUrl` can only push
(`portal.js:802`).

| Action | History | Example | Status |
|---|---|---|---|
| Sidebar click to a top-level page | push | Dashboard → Release Explorer | exists, `_doNavigate` → `_syncUrl` (`portal.js:1004`) |
| Projects workspace tab switch | push | `/app/projects/685/health` → `/test-management` | exists, `portal.js:10795` |
| Legacy Automation page tab switch | push | `/app/automation/coverage` → `/run-history` | exists, `portal.js:8910` |
| Global back bar (`navigateBack`) | push | config-results → back to config | exists, `portal.js:919-924` → `navigateTo` |
| Studio rail area click | push | `…/automation-studio/tests` → `…/runs` | PROPOSED, D |
| Open a record from a list, card, link or chip | push | Repository row → `…/tests/412`; Overview recent run → `…/runs/9031` | PROPOSED, B |
| Hierarchy hop between records | push | run detail "↑ Suite run #n" (`studio.js:1531`), "Open test" (`:1532`) | PROPOSED, B |
| Create, duplicate, run or rerun something that opens a new record | push | Duplicate (`studio.js:1200`) → `…/tests/<newId>`; ▶ Run → `…/runs/<id>` (`:1270`); Rerun (`:1565`) | PROPOSED, B |
| Explicit "← Back to …" control | `history.back()` if the origin is the entry directly beneath, otherwise push | see §3.3 | PROPOSED, B |
| Flow Builder **Save version** | none (stays on the same URL) | `fbSave` → `stBuilder(t.id)` (`studio.js:1179-1187`) | exists, kept |
| Delete the open record → return to its list | **replace** | `fbMore('delete')` → `stGo('tests')` (`studio.js:1201-1206`) | PROPOSED, B (the call exists; the replace is new) |
| Change project while on a record view | **replace** (record closes, area list for the new project) | `stSetProject` → `stGo(st.area === 'builder' ? 'tests' : st.area)` (`studio.js:259-265`) | PROPOSED, D |
| Canonicalise a bad, legacy or alias path | **replace** | unknown area → Overview; non-integer id → list; legacy `test-mgmt` → `/app/projects` (`portal.js:950-954`) | PROPOSED, B (Studio) and D (legacy aliases) |
| Popstate refused because a job is running | re-push current path | `portal.js:823-830` | exists, kept unchanged |
| List filter, segment, state chip, folder, sort, search text | none (module state) | `st.runStatus`/`st.runQ` (`studio.js:1480, 1503`); `st.repoState`/`repoFolder`/`repoSort` (`:682-687`) | exists, kept |
| Tab or view inside one record | none (module state) | Flow Builder canvas/list `st.ed.view` (`studio.js:790`); run step filter `st.runStepFilter` (`:1528`) | exists, kept |
| Open or close a modal, drawer, menu, lightbox or command palette | none | `stModal`/`stCloseModal` (`studio.js:127-145`) | exists, rule in §5 |
| Toast or status message | none | `stMsg` | exists |

Search text, chips and filters never push. A keystroke-level search would bury the user's real
navigation under dozens of entries. Execution Centre's state-in-module pattern (`04` §3, its
reference-quality pattern) already gives the restore-on-return behaviour this needs.

---

## 2. What Back/Forward restores, and where that state lives

**Rule:** the **URL** holds *place*: page, project and tab (Projects workspace only), Studio area,
record id. The **module state object** (`st` for Studio, `studio.js:72-75`, and its equivalent in
other page modules) holds *view state*. Module state survives `stGo` and popstate within a session,
because `stGo` never resets these keys. It is **not** expected to survive a reload. A reload restores
the place from the URL and default view state. This is the accepted limit of keeping view state out
of the URL (§0).

| Screen type | Back/Forward must restore | Lives in | Status |
|---|---|---|---|
| Studio list: Test Repository and Components | area (URL); search text, state chip, folder, sort (module); the row you left highlighted and scrolled into view | URL + `st` | Search text is **not kept today**: it is passed as an argument and read back from the input (`studio.js:672-674, 685-687`). **PROPOSED, D:** keep it as module state, per kind (`st.repo.test` / `st.repo.component`, each `{q, state, folder, sort}`). This replaces the shared `st.repoState`/`repoFolder`/`repoSort` (`:674`), so returning from a component never applies test filters. |
| Studio list: Execution Centre | area (URL); `runStatus`, `runQ`, `runFilter` (module); the row you left highlighted | URL + `st` | Filters kept today (`studio.js:1469, 1480, 1500-1504`). Highlight is PROPOSED, B. |
| Other Studio lists (Objects, Data tabs, Suites, Reports, Environments, Governance) | area (URL); the list's own tab key (`st.objTab`, `st.dataTab`, `studio.js:74`) and any filter (module) | URL + `st` | Area URL PROPOSED, D. Tab keys already persist. |
| Studio record: Flow Builder | record (URL `tests/<id>` or `components/<id>`); `st.ed.view` and `st.ed.sel` | URL + `st` | `stBuilder` already keeps `view` when reopening the same test (`studio.js:790`). Dirty edits are never restored. Leaving with dirty edits first goes through §4. |
| Studio record: run detail | record (URL `runs/<id>`); `st.runStepFilter` | URL + `st` | Step filter already keyed by run (`studio.js:1528`). URL PROPOSED, B. |
| Projects workspace | project id and tab | URL | exists (`portal.js:793-794, 836-853`) |
| Portal page with a running job | the user stays on the page | n/a | exists (`portal.js:823-830`) |
| Top-level portal page lists (KB, History, …) | page (URL); filters (module) | URL + module | page exists; no new URL state |

**Pagination.** Studio's lists are unpaginated (the run list, `04` §3; the repository fetch,
`studio.js:674`). Any paged list added later keeps its page number in module state, never in the URL,
and restores it on return like a filter.

**Scroll.** `stGo` scrolls to the top on every area change (`studio.js:320`). The restore rule is
*not* a saved scroll offset. When returning to a list, the row for the record you came from
(`origin.recordId`, §3.1) is scrolled into view and given a transient highlight. This works even
after the list has been re-fetched and reordered. **PROPOSED, B** for Repository and Execution
Centre. **D** for the rest.

---

## 3. Return-to-origin convention

### 3.1 How the origin is recorded

**Convention: a per-module trail for hops inside Studio (`st.trail`). The existing `_pdNavStack`
stays the mechanism for hops between pages.** Do not extend `_pdNavStack` into Studio. It stores
bare page ids (`portal.js:966`) and is cleared on every sidebar-page arrival (`portal.js:963-964`).
Studio itself is a sidebar page, and its internal hops never change `_currentPage`, so
`_pdNavStack` cannot see them.

**PROPOSED (Stage B):** `st.trail` follows the same rules as `_pdNavStack`, at area level:
- **Entry shape.** `{ area, recordId|null, label }`. `label` is the human name of the screen being
  left: an area label from `ST_AREA_LABEL` (`studio.js:295`), or a record's display name such as
  `TC-0042` or `Run #9031`. The label is display-only and is never written to the URL.
- **Push.** When a record view is opened (any push row in §1 that lands on a record), the screen
  being left is pushed onto the trail.
- **Clear.** A rail click clears the trail. Like a sidebar click (`portal.js:963-964`), a rail click
  is a top-level switch and leaves no back trail behind.
- **Pop.** The explicit back control pops one entry.
- **Cap.** 30 entries, the same as `_PD_NAV_STACK_MAX` (`portal.js:903`).
- **Session-only.** The trail is not persisted across a reload.
- **Entry from another portal page.** When another portal page opens a Studio record (Stage B
  hand-offs, for example Taxonomy Coverage → generated flows), it seeds the bottom of the trail
  with `{ page: <portal page id>, label }` through one Studio entry function (`stOpen(area, id,
  origin)`, PROPOSED B). That entry's back control calls `navigateTo(page)`. This replaces the
  one-off `_pdForceStackPush` pattern (`portal.js:898-917`) for Studio destinations only. Every
  other page keeps `_pdForceStackPush` unchanged.

### 3.2 Back control vs. breadcrumb

These two controls do different jobs. Both are shown.

- **Breadcrumb = structural hierarchy, from the URL.** Example: `Automation Studio / Test Repository
  / TC-0042`. The breadcrumb's parent comes from the record URL's area segment (§0.1), no matter how
  the user got there. It uses the shared Stage A breadcrumb component (`06` lines 35-38). This
  extends today's single-level `.st-crumbs` (`studio.js:180, 317`) to a second segment, which closes
  F4's breadcrumb half (`05` lines 220-222, 233-235). Every segment except the last is a link and
  acts as a navigation push.
- **Back control = journey origin, from the trail.** One explicit, labelled control at the top-left
  of the record header. Its label names the destination: `← Back to <label>`. It is never a bare `←`
  and never a generic "Back" (`04` §3.1). Example: a test opened from Reports shows breadcrumb
  `Automation Studio / Test Repository / TC-0042` and control `← Back to Reports & Analytics`. When
  origin and parent are the same, both point to the same place. That is expected, not a duplicate.
- **Kept verbatim.** Run detail's `← All runs` (`studio.js:1531`) stays as the label when the origin
  is the Execution Centre list (house style, `04` §3). When the run was opened from somewhere else
  (Overview recent runs `:425`, Flow Builder recent runs `:1110`, Environments busy worker `:1645`),
  the label becomes `← Back to <origin label>`. The hierarchy buttons `↑ Suite run #n` and
  `Open test` (`:1531-1532`) are not origin controls and stay as they are.
- **One back control per screen.** Studio is not in `_PD_PAGES_WITHOUT_GLOBAL_BACK`
  (`portal.js:904-907`), but Studio record views render their own control. The rule from
  `portal.js:892-895` (never two back controls on screen) therefore applies. **PROPOSED (B):** while
  a Studio record view is shown, the global back bar is hidden, because the record's control already
  covers the cross-page origin through the seeded trail (§3.1).

### 3.3 What the back control does

**PROPOSED (Stage B).**
1. If the trail is empty, use the fallback (§3.4).
2. Otherwise, pop the top entry. If that entry is the screen directly beneath the current history
   entry (`_syncUrl` stamps each Studio push with an increasing `history.state.seq`, and the trail
   entry records the `seq` it was pushed from), call `history.back()`. The popstate path then
   replays it. This keeps the browser stack and the trail in step: there is no "Back to list" →
   browser-Back → "returns to the record" loop.
3. If the entry is not directly beneath (the user went through other entries, or the record was
   reached by Forward), navigate to it with a **push**.
4. In both cases the destination restores its view state from module state (§2), and highlights the
   record the user came from.

### 3.4 Fallback when there is no origin

If the user arrived by deep link, reload, new tab or shared URL, or a rail click cleared the trail,
the back control targets **the parent list from the URL**:

| URL | Fallback control | Navigates to |
|---|---|---|
| `tests/<id>` | `← Back to Test Repository` | `stGo('tests')` (push) |
| `components/<id>` | `← Back to Components` | `stGo('components')` (push) |
| `tests/<id>/training-guide` | `← Back to TC-…` (the test) | `stGo('builder', id)` (push), the same target as today's control (`studio.js:1570`) |
| `runs/<id>` | `← All runs` | `stRuns()` with `runId` cleared (push) |

The fallback pushes rather than replaces, so browser Back from the list still returns to the
record the user deep-linked into. **A record id that does not resolve** (deleted, wrong project, no
access) does not render a record shell. It goes to the parent list with a **replace** and shows
`stMsg('That test is not available in this project.', 'info')`. This matches `_applyRoute`'s
silent-fallback precedent (`portal.js:815-821`) and `04` §5.4.

### 3.5 Flow Builder specifically (closes F4) — PROPOSED, Stage B

- **Save version** keeps its stay-in-the-editor behaviour exactly as it is: `fbSave` → `stBuilder(t.id)`,
  with view and selection kept (`studio.js:1183-1185`). It creates no history entry (§1). Saving and
  then carrying on editing is the common case (`04` §3.2).
- **Separate back control.** The header today has only ▶ Run / Save version / More…
  (`05` lines 207-210, `studio.js:834-845`). It gets a separate `← Back to <origin>` control on the
  left, ahead of the title, and not inside the action group. Save does not move.
- **Origin labels for Flow Builder.** Flow Builder's three confirmed entry points are Test Repository,
  Components and Reports (`04` §3.2). Their labels come from `ST_AREA_LABEL`. Other entry points
  (Overview attention list `studio.js:438`, run detail "Open test" `:1532`, component "Used by"
  `:1113`, Discovery/Record creation `:528, :647, :667, :731`) record their own screen as the origin
  through the same trail. No extra logic is needed for each one.
- **Delete.** `fbMore('delete')` returns to the URL parent list with a replace (§1), not to the
  origin. The record no longer exists, and its parent list is where the deletion can be seen.

---

## 4. Unsaved changes on navigate-away and Back

**Rule:** a page module whose editor holds dirty state registers a dirty check. **Every** navigation
that would discard that state is guarded by the same check, using `uiConfirm`
(`static/ui-kit.js:392-401`). Native `confirm()` is never used for this.

**Current state.**
- Studio guards only `stGo` away from `builder`, and does it with native `confirm()`
  (`studio.js:311`).
- The rail's QAVA-home and "All QAVA modules" links call `navigateTo('projects')` directly
  (`studio.js:173, 178`) and bypass that guard completely.
- Browser Back leaves Studio with no check at all, because no Studio history entries exist.
- The portal's own guard covers only running jobs (`_pageHasRunningJob`, `portal.js:716-722`, used
  at `:879-883` and `:823-830`). `04` §4.3 requires the two guards to stay separate.

**PROPOSED (Stage B, because Stage B adds Studio history entries).**
1. **One predicate.** `stHasUnsavedChanges()` returns `st.area === 'builder' && st.ed && st.ed.dirty`.
   It is registered with portal.js through one hook, `_pageHasUnsavedChanges(page)`, which sits
   alongside `_pageHasRunningJob` and is not merged into it.
2. **Every exit path checks it, in this order:**
   1. `stGo` to another area or record.
   2. The back control and breadcrumb links.
   3. `navigateTo` from any source: the rail-foot and brand links, the command palette, the
      sidebar.
   4. Popstate.
   5. A topbar or Studio project switch (`04` §5.2-5.3; `stSetProject`, `studio.js:259-265`).
3. **Dialog.** `uiConfirm({ title: 'Leave without saving?', message: 'You have unsaved changes in
   <test_key>. Leave without saving?', confirmLabel: 'Leave', cancelLabel: 'Stay', danger: true })`.
   Stay cancels the navigation. Leave discards the edits and proceeds.
4. **Async guard.** `uiConfirm` returns a promise, so the guard runs *before* `stGo` mutates
   `st.area`. This changes `stGo`'s guard from the synchronous `confirm` to an awaited check. A
   `navigateTo` blocked by the guard does not touch `_pdNavStack` and does not call `_syncUrl`.
5. **Popstate.** The browser has already moved the URL. On Stay, the current path is re-pushed with
   `_buildAppPath()`, the same correction used for a running job (`portal.js:828`). On Leave, the
   route is replayed.
6. **Reload, tab close, leaving the origin.** In-page dialogs cannot run here. While the predicate
   is true, a `beforeunload` listener is registered so the browser's own generic leave prompt
   appears. It is removed as soon as the editor is clean. This is the only native prompt allowed in
   this area, because the platform offers nothing else at unload time.
7. **Scope.** Modal forms are not covered by this guard. A modal closing discards its own form
   (§5), the same as today.

---

## 5. Modals and drawers

**Rule:** modals, drawers, menus, lightboxes and the command palette **never create, replace or
consume a history entry, never appear in a breadcrumb, never change the URL, and are never an
origin in `st.trail`.**

- **This is the existing behaviour and must stay.** `stModal`/`stCloseModal` (`studio.js:127-145`)
  and the ui-kit dialog manager (`ui-kit.js` focus-return for `DIALOG_SEL`, `04` §3.4) touch no
  history.
- **Browser Back with a modal open** closes the modal *and* performs the navigation. It does not
  only close the modal, because that would need a history entry. **PROPOSED (B):** the Studio
  popstate path calls `stCloseModal()` before it replays the route. The focus-return target is then
  gone, so focus moves to the new screen's `h1`.
- **A modal action that opens a record** (for example "Open TC-…" inside the import modal,
  `studio.js:704, 725`; create-from-process, `:528`) closes the modal first. It then pushes the
  record and records the screen *underneath* the modal as the origin, never the modal itself.
- **Editing a record that has no route** (suites, objects, datasets, secrets, schedules, §0.1) stays
  a modal. A record that needs Back/Forward or a shareable link gets a route and a full screen. It
  never gets a "routed modal".

---

## 6. Acceptance tests each stage must add

All tests extend `tests/playwright/navigation.spec.ts`. Today it holds two tests: the area smoke
test (`:5-20`), which drives `stGo` directly, and the form-validation test (`:22-35`). Tests use
project 685 and the existing `login` / `openAutomationStudio` / `pollUntil` helpers
(`tests/playwright/helpers.ts:16-21`). New tests must drive real clicks and `page.goBack()` /
`page.goForward()` / `page.reload()`, and not `page.evaluate(stGo)`. Calling `stGo` directly is
exactly the code path that skips history.

**Baseline guard (can land in Stage A or any time; must pass before Stage B merges):**
- `bare /app/automation-studio bookmark lands on Overview`: load the URL directly → Overview `h1`,
  and the URL is unchanged.

**Stage B:**
- `opening a test from Test Repository pushes /tests/<id>`
- `browser Back from Flow Builder returns to Test Repository with search, state chip, folder and sort intact and the row highlighted`
- `browser Forward re-opens the same test in Flow Builder`
- `Flow Builder Save version stays in the editor and adds no history entry` (history.length is the
  same before and after)
- `Flow Builder back control names its origin — Test Repository, Components, Reports & Analytics`
  (one case per entry point; the label text is asserted)
- `back control uses history.back when the origin is directly beneath` (afterwards, browser Forward
  returns to the record)
- `deep link /tests/<id> shows "← Back to Test Repository" and the two-segment breadcrumb`
- `reload on /tests/<id> and on /runs/<id> restores the same record`
- `unknown record id falls back to the parent list with a replace and an info message`
- `run detail opened from Execution Centre shows "← All runs" and restores runStatus, runQ and runFilter`
- `run detail opened from Overview shows "← Back to Overview"`
- `deleting the open test replaces the history entry with Test Repository`
- `dirty Flow Builder: rail click, back control, browser Back, rail-foot link and project switch each show the uiConfirm dialog; Stay keeps the edits and the URL, Leave proceeds` (asserts that
  no native dialog fires, via `page.on('dialog')` staying silent)
- `browser Back with a Studio modal open closes the modal and navigates; no history entry was created when it opened`
- `record URLs contain only area segments and integer ids` (regex on `location.pathname` after every
  record open in the suite; no `token=`, no name or key text)

**Stage D:**
- `every Studio rail area has a URL, survives reload, and Back/Forward walks the rail history`
  (replaces the `stGo`-driven loop in `:11-18` with rail clicks)
- `rail click clears the trail; a record opened afterwards falls back to its parent list label`
- `Components filters and Test Repository filters are kept separately across Back`
- `project switch on a record view replaces the URL with the area list for the new project`
- `legacy alias paths canonicalise with a replace` (`/app/test-mgmt` → `/app/projects`, and Back does
  not return to the alias)
- `existing Projects workspace deep link /app/projects/<id>/<tab> and its popstate behaviour are unchanged` (regression guard for `portal.js:836-853`)
- `running-job popstate refusal still re-pushes the current URL` (regression guard for
  `portal.js:823-830`)

---

## Summary of PROPOSED items, by stage

| Item | Stage |
|---|---|
| `_buildAppPath` Studio branch + `stRoutePath()`; `_applyRoute` → `stInit`/`stGo` replay; `_syncUrl({replace})`; `history.state.seq` stamping | B |
| Record routes `tests/<id>`, `components/<id>`, `runs/<id>`; bad-id replace fallback | B |
| `st.trail`, `stOpen(area, id, origin)`, `← Back to <origin>` in Flow Builder and run detail, row highlight on return, global back bar hidden on Studio record views | B |
| Two-segment Studio breadcrumb from the URL parent (via the Stage A shared component) | B |
| `stHasUnsavedChanges` + `_pageHasUnsavedChanges` hook on every exit path, `uiConfirm` replacing `confirm` at `studio.js:311`, `beforeunload` while dirty, modal closed on popstate | B |
| Area routes for every rail area, `tests/<id>/training-guide`, `builder` empty state | D |
| Per-kind repository view state including search text; row highlight for the remaining lists | D |
| Project switch on a record → replace; legacy alias canonicalisation by replace | D |
