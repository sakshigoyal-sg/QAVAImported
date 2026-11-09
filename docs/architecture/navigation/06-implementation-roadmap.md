# QAVA — Navigation Implementation Roadmap

> Part 6 of the IA & Navigation Blueprint. Planning/documentation only — **no code, route, CSS, or
> navigation behavior in the portal is changed by this document.** It sequences the decisions already
> made in `02-proposed-information-architecture.md` against the confirmed breaks in
> `03-user-journeys.md` and the inventory in `01-current-state-sitemap.md`.
>
> Companion documents `04-navigation-standards.md` and `05-navigation-gap-analysis.md` were being
> written in parallel by other agents at the time this document was authored and did not yet exist in
> the repo when this file was written. This roadmap is self-consistent against `01`–`03` and the live
> code it cites directly; if `04`/`05` introduce additional standards or gaps once published, reconcile
> this roadmap against them before implementation begins — treat this as a known follow-up, not a gap
> silently absorbed here.

---

## How to read this roadmap

Four stages, strictly sequenced. Stage A is a hard prerequisite for B, C, and D — it builds the shared
primitives (breadcrumb component, unified project context, routing/history conventions) that the other
three stages consume rather than each reinventing. Stages B and C can run with some overlap once Stage A
lands (see Dependencies in each stage), but C's retirement steps are individually gated on specific
validation conditions in B and on the "Legacy migration safety" section below — retirement is never
scheduled by calendar time alone.

Every "likely code files affected" entry is named from direct inspection of the current repo
(2026-11-07). Where the exact change could not be verified at line-level in this pass, it is marked
**"exact change TBD at implementation time"** rather than invented.

---

## Stage A — Navigation foundation

### Functional scope
- Build the shared breadcrumb component in `static/ui-kit.js` per Decision 5 of doc 02, replacing the
  two bespoke, non-identical implementations (`.assurance-journey`, Studio's `st-crumbs`) with one
  component both consume. Preserve `.assurance-journey`'s existing gate-not-hide pattern
  (`_gateAssuranceJourneySteps`) as a feature of the shared component, not a one-off.
- Design (not yet implement in other stages) the unified project-context mechanism: `#product-project-context`
  (the shared topbar switcher) becomes the single read/write source of truth per Decision 4 of doc 02.
  This stage produces the contract (what reads it, what writes it, what event/callback other pages
  subscribe to) that Stage B/C/D consumers are built against.
- Define consistent routing and browser-history conventions building on the existing
  `_PAGE_URL_SEGMENT` / `_routeFromPath` / `_applyRoute` mechanism (`static/portal.js:762-872`) — i.e.
  state explicitly which navigation actions must update the URL/history entry and which are allowed to
  stay in-module state (Studio's own `stGo`/rail areas currently have **no URL segment of their own**
  below `/app/automation-studio`, confirmed in doc 01 §1 — Stage A decides whether that stays as-is or
  gains sub-area deep links, and documents the decision either way before Stage D depends on it).
- Define a portal-wide "return-to-origin" convention: when a flow pushes the user into an editor/detail
  view from a list (Repository → Flow Builder, Reports row → Flow Builder, Suite row → run detail), the
  convention for how "back" is expressed (explicit control vs. rail/breadcrumb) is specified once here,
  then applied by Stage B's specific fixes and Stage D's portal-wide pass.

### Likely code files affected
- `static/ui-kit.js` — new breadcrumb component (and its CSS, likely new rules alongside the existing
  `--ib-*` tokens rather than in `static/style.css`'s current ad hoc blocks at `style.css:181-234` and
  `style.css:6593-6602`, which this stage's breadcrumb work supersedes — exact replacement of those two
  blocks is TBD at implementation time).
- `static/portal.js` — `_PAGE_URL_SEGMENT`/`_routeFromPath`/`_applyRoute` (`portal.js:762-872`) only if
  Stage A decides Studio sub-areas should gain real URL segments; otherwise this stage documents the
  decision to leave them as-is and the file is untouched in this stage.
- `static/pages/studio.js` — `st-crumbs` rendering (rail/breadcrumb markup around `studio.js:169-178`)
  adapted to call the new shared component instead of its bespoke markup.
- `static/index.html` — `.assurance-journey` markup (`index.html:2542-2546`) adapted to the shared
  component.
- Project-context consolidation touches `static/pages/config-review.js` (`crv.projectId`, confirmed
  independent in doc 01 §5) and the legacy automation page's `window._pdCurrentProjectId`/
  `window._automationProjectId` globals — this stage designs the contract; Stage B/C perform the actual
  per-page rewiring (see those stages' scope) since those pages are themselves being changed or retired
  there.

### Dependencies and migration order
- **Must precede B, C, and D.** No other stage's acceptance criteria can be met without the shared
  breadcrumb component existing and the project-context contract being defined, since B's and C's fixes
  (suite creation/execution unification, Discovery→Automation hand-off, Reports→failure→test linking)
  all involve either showing a user's location (breadcrumb) or passing project context across a page
  boundary.
- Internally, the breadcrumb component should land before the project-context contract is finalized,
  since the breadcrumb's "disclose current location" responsibility and the project switcher's "which
  project's data am I looking at" responsibility are easy to conflate if designed in parallel without a
  shared vocabulary.

### Acceptance criteria
- A single breadcrumb component exists in `ui-kit.js`, consumed by both current breadcrumb sites with no
  visual/behavioral regression, and documented well enough that a new page can adopt it without bespoke
  CSS.
- A written project-context contract exists (read API, write API, change-notification mechanism) that
  `config-review.js`, the legacy `automation` page (or its Stage C replacement), and Studio's existing
  correct usage can all target.
- A written routing/history convention exists covering: when a URL segment changes, when browser
  back/forward must restore a specific sub-view (filters, pagination, open record), and how "return to
  origin" is expressed, specific enough for Stage B/D to implement against without re-deciding policy
  per page.

### Regression tests required
- Visual/behavioral regression test for `.assurance-journey` and Studio's `st-crumbs` against the new
  shared component (gate-not-hide behavior for scoped accounts, click-through to each step).
- A unit/integration test asserting the project-context contract's read/write/notify behavior in
  isolation (no dependency on a specific consuming page), so later stages' consumers can be tested
  against a stable contract.

### Risks and rollback
- **Risk:** a shared breadcrumb component subtly changes `.assurance-journey`'s gating semantics for
  scoped accounts (a security-adjacent UI behavior, not just cosmetic) — mitigate with the regression
  test above before any consumer migrates.
- **Risk:** defining URL segments for Studio's sub-areas (if chosen) changes deep-link/bookmark behavior
  for any existing bookmarks into Studio — must be cross-checked against the "Legacy deep links"
  regression-matrix row below.
- **Rollback:** Stage A's artifacts (new ui-kit.js component, documented contracts) are additive; until a
  consumer is migrated onto them, rollback is simply not migrating the next consumer. Once
  `.assurance-journey`/`st-crumbs` are migrated, rollback is reverting those two call sites to their
  prior bespoke markup, which this stage does not delete (only supersedes) until Stage D's portal-wide
  pass confirms no regressions.

---

## Stage B — Broken journey corrections

### Functional scope
Fixes the four structurally broken journeys confirmed in `03-user-journeys.md`, using Stage A's shared
primitives:

1. **Discovery → scenario generation → automation hand-off (Journey 1).** "Generate E2E Flows" on
   Taxonomy Coverage currently dead-ends at an inline status + Excel download with no link anywhere
   (`core`-side: `POST /api/taxonomy/coverage/close-gaps`, polled). This stage adds the missing
   hand-off — **the actual target screen is Automation Studio's Test Discovery, once Stage C has ported
   the OTM scenario capability there** (see Stage C); until that port lands, Stage B's interim fix is to
   at minimum link the completion state to wherever the OTM-scenario pipeline currently lives (today:
   the legacy, sidebar-orphaned `flow-builder.js`), so no user-facing dead end survives even mid-sequence.
2. **Flow Builder return navigation (Journey 3).** Add an explicit "← Back to Repository/Components/
   Reports" control to Studio's Flow Builder header, honoring where the user actually came from
   (Repository vs. Components vs. a Reports row vs. a recording hand-off), consistent with Stage A's
   return-to-origin convention. `fbSave()` (`studio.js:1179`) currently re-opens the same test
   (`stBuilder(t.id)`) after save — this stage does not necessarily change that default (Journey 2's
   record→edit→save flow is confirmed coherent and intentionally lands in the editor), it adds the
   missing exit, not a changed save behavior.
3. **Suite creation → execution integration (Journey 4).** The legacy `automation` page's suite
   execution (`/api/copilot/projects/{id}/automation-suites/...`) and Studio's suite creation
   (`/api/studio/projects/{id}/suites`) are confirmed separate namespaces with no cross-reference. Per
   Decision 1 of doc 02, Stage B does not reconcile two namespaces long-term — **Stage C retires the
   legacy suite-execution surface entirely**, so Stage B's job here is narrower: ensure Studio's own
   Suites → Execution Centre path (already coherent, confirmed in doc 01 §2) is the single path a user
   is ever routed into, and that any lingering legacy suite-inspector link (the one cross-link to the
   wrong Flow Builder, doc 01 §3) is corrected to point at Studio instead, as an interim step before
   Stage C removes the legacy surface outright.
4. **Reports → failure → test navigation (Journey 7).** Fix `_automationRenderImpacted`'s unlinked rows
   (confirmed by doc 03 to have no onclick/link on any row/cell, inconsistent with the adjacent Runs
   tab's clickable rows in the same page) to link into the relevant test/execution, and replace the
   unlinked "Release Assurance" pointer text with a real link. Since Decision 1 of doc 02 renames and
   relocates this page's surviving capability, Stage B's fix here should be implemented against
   **wherever the row will live post-rename** (the Analyse-stage "Release Coverage & Comparison" page)
   rather than fixing it twice — coordinate timing with Stage C's rename so this isn't built once in the
   legacy page and rebuilt again after the move.

### Likely code files affected
- `static/pages/platform-taxonomy-coverage.js` (or equivalent — **exact file name TBD at implementation
  time**; not directly inspected in this pass, confirmed only via the function names
  `platformTaxonomyCoverageInit`/`pmOpenForProject` referenced from `static/index.html:73`) for the
  Discovery hand-off.
  - [exact change TBD at implementation time: whether this is a single file or split across a shared
    platform page module.]
- `static/pages/studio.js` — `fbSave()` (`studio.js:1179`), the Flow Builder header markup
  (`studio.js:839` region), `stBuilder()` call sites, to add the back-navigation control.
- `static/portal.js` — `_automationRenderImpacted` (legacy automation page's impacted-tests render
  function, confirmed present per doc 03 Journey 7) to add row links; the suite inspector's Actions-tab
  link currently pointing to legacy `flow-builder` (`portal.js:8766-8771`) to repoint at Studio.
- `app.py` — no new routes expected for Stage B itself (fixes are frontend wiring onto already-existing
  APIs); confirm no backend gap once the exact target screens are chosen.

### Dependencies and migration order
- **Depends on Stage A** (breadcrumb/return-to-origin convention, project-context contract) for a
  consistent return-navigation pattern and for the Discovery hand-off to carry project context
  correctly.
- **Item 1 (Discovery hand-off) and item 3 (suite integration) are each partially dependent on Stage C**
  timing — see the "interim fix" language above. Do not schedule Stage B's full implementation of items 1
  and 3 before Stage C's corresponding port/retirement is at least planned in detail, to avoid building a
  hand-off into a page (legacy `flow-builder.js`) that Stage C is about to delete.
- Item 2 (Flow Builder return control) and item 4 (Reports row links) have no Stage C dependency and can
  proceed as soon as Stage A lands.

### Acceptance criteria
- Taxonomy Coverage's "Generate E2E Flows" completion state links somewhere a user can act on the
  result — no path ends at "status line + Excel download" with zero further navigation.
- Flow Builder header shows an explicit, single-click control back to the screen the user entered from
  (Repository, Components, or Reports), correctly labeled per origin.
- The legacy automation page's suite-inspector Actions-tab link points at a reachable, correct
  destination (Studio, not the orphaned legacy Flow Builder) as an interim state, superseded entirely
  once Stage C retires the legacy suite surface.
- Every row in the (eventually relocated) Impacted/Release-Coverage view is a working link into the
  relevant test and/or execution; the "Release Assurance" pointer is a real, clickable link.

### Regression tests required
- New Playwright coverage extending `tests/playwright/navigation.spec.ts` (currently covers only the
  sidebar-to-area smoke test across Studio's 12 areas, `navigation.spec.ts:5-21`) for: Discovery → flow
  generation → hand-off reachability; Flow Builder save → back-navigation → correct originating list
  state; Impacted-tests row click → test/execution detail.
- Keep the existing `navigation.spec.ts` smoke test green throughout — it is the only automated
  navigation regression test confirmed to exist today.

### Risks and rollback
- **Risk:** fixing item 1 against the legacy `flow-builder.js` (interim) creates a dependency that must
  be unwound cleanly once Stage C ports the capability — track this explicitly as technical debt with an
  owner and a removal date tied to Stage C, not left indefinitely.
- **Risk:** adding a back-control to Flow Builder could conflict with unsaved-changes handling (no
  structured check confirmed in current code) — verify behavior against the "Unsaved changes" row in the
  regression matrix below before shipping.
- **Rollback:** each of the four fixes is independently revertible (they touch different functions/files)
  — no cross-cutting schema or API change in this stage, so rollback is a standard revert of the specific
  commit(s) per fix.

---

## Stage C — Legacy consolidation

### Functional scope
Executes Decisions 1 and 2 of doc 02 — the two retirements — plus their prerequisite ports, in the
order the "do not remove functionality merely because its navigation entry is duplicated" principle
requires (port/preserve first, retire only after validation):

1. **Port the OTM scenario hand-off into Studio's Test Discovery area.** The legacy
   `flow-builder.js:658-662` OTM-scenario-to-flow pipeline (the only working piece of Journey 1, per
   doc 03) is rebuilt inside Studio's Discovery area (`static/pages/studio.js`), reading
   `/api/copilot/projects/{id}/otm-scenario-library` directly from Discovery rather than through the
   legacy page.
2. **Preserve the legacy `automation` page's genuine coverage/comparison capabilities, repositioned
   under Analyse.** Per Decision 1 of doc 02: rename to "Release Coverage & Comparison," move it into
   the Analyse lifecycle stage next to Reports & Analytics, and strip its Repository and "Run Suite"
   tabs/actions (pure duplicates of Studio). This is a move-and-narrow, not a rewrite of the KPI/
   comparison logic itself.
3. **Retire the legacy `automation` page's duplicate suite-management surface** — remove the Repository
   tab, Run Suite action, and the `/api/copilot/projects/{id}/automation-suites*` routes' frontend call
   sites (backend routes themselves: see "Preserve backend API contracts" constraint below — do not
   delete the API routes in this pass without a separate, explicit decision, since other callers of that
   namespace have not been audited here).
4. **Retire legacy Flow Builder** (`static/pages/flow-builder.js`, 1,129 lines) only after the port in
   item 1 is validated (see "Legacy migration safety" section): remove the Ctrl+K command-palette entry
   (`PRODUCT_COMMANDS`/`PRODUCT_PAGE_META` in `static/pages/product-shell.js:5-53`, confirmed present —
   `"flow-builder"` appears at `product-shell.js:21` and `product-shell.js:53`), remove the one remaining
   deep link from the legacy automation page's suite inspector (already repointed or made moot by item
   3), then delete `static/pages/flow-builder.js` and its `<script>`/container tag from `index.html`
   (`index.html:129-130`, currently guarded by a comment explaining it's reachable via
   `navigateTo('flow-builder')` for existing flows).
5. **Maintain compatibility for existing deep links/bookmarks where practical** — see the per-surface
   compatibility/redirect strategy in "Legacy migration safety" below; this is a binding requirement of
   this stage, not an afterthought.

### Likely code files affected
- `static/pages/studio.js` — new Discovery-area OTM scenario picker/hand-off UI and its API calls.
- `static/pages/flow-builder.js` — deleted in this stage, **only after** item 4's validation gate passes.
- `static/pages/product-shell.js` — `PRODUCT_COMMANDS`/`PRODUCT_PAGE_META` rows for `flow-builder`
  (`product-shell.js:21`, `:53`) removed.
- `static/index.html` — legacy `automation` nav-item (`index.html:65`) relabeled/repositioned per the
  Analyse-stage move; legacy `flow-builder` nav entry/script tag (`index.html:129-130`) removed once item
  4 completes; stale comment at `index.html:2537-2540` ("frontend/demo-only... no backend endpoints")
  corrected regardless of timing, per doc 02 Decision 1 — it actively misdescribes the live code today.
- `static/portal.js` — `automationInit` (`portal.js:8016`) narrowed to drop Repository/Run-Suite
  behavior; `_automationRenderImpacted` and related legacy-automation render functions kept (relocated
  conceptually, not necessarily physically moved to a new file in this stage — **exact
  file-reorganization approach TBD at implementation time**).
- `app.py` — legacy `automation-suites` routes (`app.py:8279`, `:8295`, `:8310`, `:8388`) are **not**
  deleted in this stage per the "preserve backend API contracts unless separately justified" constraint;
  only their frontend Repository/Run-Suite call sites are removed. A separate, explicit decision (and its
  own doc entry) is required before removing the backend routes themselves.
- `core/automation_studio/routes.py` — unchanged; it is the surviving, single suite API (confirmed
  `/api/studio/projects/{id}/suites` family already implemented, `routes.py:48` onward).

### Dependencies and migration order
- **Depends on Stage A** for the project-context contract (the relocated Analyse-stage page must read
  the unified topbar switcher, replacing `window._pdCurrentProjectId`/`_automationProjectId`) and the
  breadcrumb component (the relocated page should show its new Analyse-stage location).
- **Item 1 (port) must complete and be validated before item 4 (retire legacy Flow Builder)** — this is
  the single hardest ordering constraint in this entire roadmap, explicitly required by the "Legacy
  migration safety" section below and by the brief's own instruction not to remove functionality because
  its entry point is duplicated.
- **Item 3 (retire duplicate suite surface) should follow Stage B's item 3 interim fix**, not precede it
  — Stage B's interim repointing of the suite-inspector's Actions-tab link gives users a working path
  during the window between "Stage B ships" and "Stage C retires the legacy surface," rather than a gap.
- Items 2 and 3 can proceed in parallel with each other (rename/move vs. strip duplicate tabs) since they
  touch the same page but logically distinct tabs.

### Acceptance criteria
- Studio's Test Discovery area offers the OTM-scenario-to-flow capability with feature parity to the
  legacy pipeline (same scenario source, same generated-flow shape), validated against real project data
  before any retirement step runs.
- The renamed "Release Coverage & Comparison" page lives under Analyse, reads the unified project
  context, shows only Coverage/Comparison (no Repository, no Run Suite), and its Impacted-tests
  equivalent has working row links (carried over from Stage B's fix, not rebuilt).
- `static/pages/flow-builder.js` is deleted only after: the port is live, a defined validation window has
  passed with no regression reports, and the command-palette/deep-link removal has shipped first (so
  nothing still references the file when it's deleted — matching this roadmap's own "not before, to
  avoid a dangling reference" principle from doc 02).
- No existing bookmark/deep link into either legacy surface produces a broken page — it either still
  resolves (if compatibility is kept) or redirects per the strategy in "Legacy migration safety."

### Regression tests required
- Feature-parity test suite for the ported OTM-scenario hand-off (new test, no prior equivalent exists —
  the legacy pipeline at `flow-builder.js:658-662` has not been confirmed to have its own dedicated test
  coverage in this pass; **exact existing-test-coverage audit TBD at implementation time**).
- Regression test asserting the relocated Analyse-stage page's data (KPIs, comparison figures) is
  unchanged by the move/rename — a pure navigation/labeling change should not alter the underlying
  numbers.
- Regression test asserting legacy `automation-suites` backend routes still function (since they are
  deliberately not deleted in this stage) even though no frontend code calls them post-retirement, to
  avoid silent backend drift before the separate removal decision is made.
- Full `tests/playwright/navigation.spec.ts` re-run, since Studio's area list and the legacy page's
  presence in the sidebar both change in this stage.

### Risks and rollback
- **Risk (highest in this roadmap): deleting legacy Flow Builder before the port is fully validated**
  would delete the only working implementation of Journey 1's OTM pipeline with no replacement — this is
  explicitly called out as unacceptable per the brief and per doc 02 Decision 2's own phrasing ("simply
  deleting it would delete the one working piece of Journey 1"). Gate hard on validation, not on a
  calendar date.
- **Risk:** removing the legacy suite surface's frontend while leaving its backend routes live could
  create an unmonitored, undocumented API surface over time — track as a follow-up decision (separate
  from this roadmap) for whether/when to formally deprecate the backend routes.
- **Risk:** the stale `index.html:2537-2540` comment, if not corrected in the same change that relocates
  the page, could continue misleading future contributors about the page's real backend status.
- **Rollback:** item 1 (port) is additive and independently revertible. Items 2/3 (rename/strip) touch
  shared files (`portal.js`, `index.html`) — revert via standard commit revert; no data migration is
  involved since no database schema changes in this stage. Item 4 (delete legacy Flow Builder) is the
  least reversible step — keep the deleted file recoverable via git history and do not squash/rebase that
  commit away before the validation window has fully elapsed.

---

## Stage D — Consistent experience

### Functional scope
- Apply Stage A's navigation standards (breadcrumb component, project-context contract, routing/history
  conventions, return-to-origin pattern) across the remaining portal screens not already touched by
  Stage B/C — the ~25-page SPA inventory referenced in doc 01 (`testgen`, `impact`/`impact-detail`,
  `feature-adoption`, `config-review`, `fdd`, `config`/`config-results`, `video`, `platform-*`,
  `copilot(-admin)`, `kb`, `history`, `release-cycle`, Projects workspace tabs, etc.).
- Resolve the Training Guide's confirmed active-menu mis-highlight (doc 01 §2: the hidden `guide` area
  "mis-highlights the rail as 'tests'").
- Resolve the two drifted `.assurance-journey` CSS blocks (`style.css:181-234` and `style.css:6593-6602`)
  as part of adopting the shared breadcrumb component everywhere, not just at the two original sites.
- Align page titles, detail views, editors, and navigation patterns across the whole portal — e.g.
  ensure every list→detail pattern (not just Flow Builder) has a consistent return control per Stage A's
  convention, and that pages which currently never call `navigateTo()` at all (`feature-adoption.js`,
  `config-review.js` — confirmed zero matches by grep per doc 03 Journey 7) are brought into the
  conventions where a cross-page navigation need actually exists (not navigation added where none is
  needed).

### Likely code files affected
- Every `static/pages/*.js` module not already touched by Stage B/C — **exact per-file changes TBD at
  implementation time**; this stage's scope is portal-wide and should be broken into per-page work items
  once Stage A's standards are finalized and Stage B/C's patterns are proven in production.
- `static/style.css` — final removal/consolidation of the two drifted `.assurance-journey` blocks.
- `static/pages/studio.js` — Training Guide (`guide` area) active-rail-item fix.

### Dependencies and migration order
- **Depends on Stage A fully** (cannot standardize on a convention that isn't finalized) **and benefits
  from Stage B/C being complete first** — Stage B/C's specific fixes are the proof-of-pattern for the
  return-to-origin convention and the breadcrumb component before they're rolled out portal-wide; doing
  Stage D first risks standardizing on a pattern Stage B/C then has to deviate from for its
  structurally-broken-journey fixes.
- Can be sequenced as independent, parallelizable per-page work items once the dependency on A (and
  ideally B/C) is satisfied — unlike A/B/C, D has no strict internal ordering between its own line items.

### Acceptance criteria
- Every top-level portal page uses the shared breadcrumb component where a breadcrumb is warranted
  (multi-level pages), and the unified project-context contract where project scoping is relevant.
- No page retains a bespoke, non-component breadcrumb implementation.
- Training Guide's rail highlight correctly reflects its actual (hidden) area rather than mis-highlighting
  "Test Repository."
- Active-menu state (`.nav-item.active`, confirmed styling mechanism at `style.css` per doc 01 §7) is
  correct for every page, including ones reached only via non-sidebar entry points (command palette, deep
  links).

### Regression tests required
- Portal-wide navigation smoke test extending `tests/playwright/navigation.spec.ts` beyond Studio's 12
  areas to cover every top-level sidebar page's load + active-state correctness.
- Visual regression pass on the final, consolidated `.assurance-journey`/breadcrumb CSS to confirm no
  drift reappears.

### Risks and rollback
- **Risk:** portal-wide scope makes this the largest-surface-area stage — recommend breaking into
  tracked per-page sub-tickets rather than one monolithic change, so a regression in one page doesn't
  block/rollback the whole stage.
- **Rollback:** per-page, since each page's adoption of the shared standard is independent; no shared
  schema/API change in this stage.

---

## Mandatory regression matrix

Scenario-specific expected behavior for QAVA, not generic web-navigation boilerplate. Every row should
have automated coverage (Playwright, extending `tests/playwright/navigation.spec.ts`) before the
corresponding stage ships.

| Scenario | Expected behaviour in QAVA |
|---|---|
| Direct URL access | A URL matching `_PAGE_URL_SEGMENT` (`portal.js:762`) loads that page directly on refresh/share, with auth/visibility checks applied before render (not after a flash of content). Studio sub-areas without their own URL segment (today) load Automation Studio at its default `overview` area, not a 404 — confirmed current behavior per doc 01 §1; Stage A decides whether this changes. |
| Browser back/forward | `popstate` triggers `_applyRoute(_routeFromPath(...), { isPopstate: true })` (`portal.js:872`) — must restore the correct top-level page; for Execution Centre specifically, filters/segment/search persist via module state (`st.runStatus`/`st.runQ`/`st.runFilter`, confirmed coherent in doc 03 Journey 5) and must continue to after any Stage A/D changes. |
| Open record and return | Opening a test/run/object from a list and returning must restore the list's prior scroll/filter state, not reset it — Execution Centre's `← All runs` (`st.runId=null; stRuns()`) is the reference pattern (doc 03 Journey 5); Flow Builder's missing equivalent is Stage B's item 2 fix and must match this standard once added. |
| Search and filter preservation | Any list with search/filter (Repository, Suites, Runs, the relocated Release Coverage & Comparison page) must preserve the active filter across a detail-view round trip, per the Execution Centre reference pattern. |
| Pagination preservation | Execution Centre's run list is confirmed unpaginated today (doc 01 §2) — no pagination state to preserve there. Any list introduced or changed by this roadmap (e.g. the relocated Analyse-stage page) that does paginate must preserve page position across a detail-view round trip. |
| Project switching | Switching projects via the unified topbar switcher (`#product-project-context`, post-Stage-A contract) must update every page reading project-scoped data without requiring a full page reload — including the relocated Release Coverage & Comparison page and `config-review.js`, both confirmed to need rewiring onto the shared switcher. |
| Unsaved changes | Flow Builder's new back-control (Stage B item 2) must not silently discard unsaved edits — verify against `uiConfirm` (ui-kit.js, real modal, not native `confirm()`) before navigating away, consistent with the project's stated ban on native dialogs for structured decisions (doc 01 §3 flags the Environments remove/deactivate flow's plain `confirm()` as a known gap — do not repeat that pattern in Stage B's new control). |
| Permission restrictions | A scoped/non-privileged account must see Stage A's breadcrumb gate steps as disabled-not-hidden (per `.assurance-journey`'s existing, preserved pattern) rather than silently absent; a route a user isn't authorized for must redirect/deny consistently whether reached by sidebar, direct URL, or deep link. |
| Modal/drawer dismissal | Every modal/drawer matching `.modal-overlay, .tc-modal-overlay, .product-command-overlay, .crv-drawer, .fa-drawer, [role="dialog"]` already gets the global focus-trap/Esc manager (`ui-kit.js:493-584`, confirmed via `MutationObserver` auto-apply) — any new modal introduced by Stage B/C/D (e.g. a structured environment-deletion blocker dialog, if added) needs no new plumbing and must not bypass this mechanism. |
| Legacy deep links | Existing bookmarks/links to the legacy `automation` page and legacy `flow-builder` page must be handled per the compatibility strategy in "Legacy migration safety" below — not silently broken by Stage C's retirement. |
| Flow Builder editing | Canvas/steps/code tab state must survive the addition of a back-control (Stage B item 2) without altering `fbSave()`'s existing POST-new-version-then-reopen behavior (confirmed coherent for Journey 2's record→edit→save flow, `studio.js:1179`) — the new control is an additional exit, not a changed save path. |
| Execution failure investigation | Once Stage B/C relocate and fix the Impacted-tests view, a failed test/execution row must link through to the specific test and the specific run/execution record — not merely to a summary page — closing the confirmed Journey 7 gap where "Release Assurance" was a dead-end summary, not a drill-down. |
| Refresh | A full page refresh on any URL-addressable page must restore the same view a client-side navigation would have shown (respecting the Direct URL access row above); for Studio sub-areas without their own URL today, refresh returns to `overview` — must not silently lose an open test/run without warning if unsaved changes exist (see Unsaved changes row). |
| Ctrl+K command palette (additional, found during inspection) | `PRODUCT_COMMANDS` (`product-shell.js:41` onward) must not list a command leading to a deleted page — the legacy Flow Builder's palette entry (`product-shell.js:53`) must be removed in the same change that removes its last other reference (Stage C item 4), never left dangling in either direction. |
| Stale-comment/documentation drift (additional, found during inspection) | Code comments describing navigation/API status (e.g. `index.html:2537-2540`'s stale "frontend/demo-only" claim) must be corrected whenever the surface they describe is touched by this roadmap — confirmed as an existing drift risk, not hypothetical. |

---

## Legacy migration safety

### Legacy `automation` page

- **Unique functionality currently available:** Coverage KPI cards; 26B-vs-26C Release Comparison; the
  "Failed & Impacted Tests" view (currently broken navigation, fixed in Stage B/relocated in Stage C);
  per-test inline inspector (overview/tests/evidence/failures/history/actions/trend tabs) — confirmed
  real, not purely duplicate of Studio's own reporting.
- **Existing users/workflows that depend on it:** any user currently using this page to answer "what
  changed across a release" (Coverage/Comparison) — this is explicitly preserved, not retired. Users
  relying on its Repository tab or "Run Suite" action are, per Decision 1 of doc 02, using pure
  duplicates of Studio's Test Repository and Execution Centre and should be redirected there — their
  workflow continues to work, just in the surviving system.
- **API and data dependencies:** `/api/copilot/projects/{id}/automation-suites` (list/create/run,
  `app.py:8279/8295/8310`) and `/operations` (`app.py:8388`) — this is the namespace being retired from
  frontend use, **not deleted from the backend** in Stage C (see constraint above). Coverage/Comparison
  presumably has its own separate data source not yet traced line-by-line in this pass — **exact backend
  routes backing Coverage/Comparison TBD at implementation time**, confirm before Stage C's move so the
  relocation doesn't silently drop a data dependency.
- **Existing bookmarks/deep links:** the page is reached via the sidebar `nav-item` at `index.html:65`
  (`navigateTo('automation')`) — any deep link to `/app/automation` (per the real-URL scheme in
  `docs/architecture/sitemap.md`) must, after Stage C's rename/move, either redirect to the new
  Analyse-stage location or continue resolving at the same segment with new content — pick one
  explicitly rather than leaving it undefined; the compatibility choice should favor keeping the same
  `automation` URL segment pointing at the renamed page where practical, since redirecting a bookmarked
  URL is strictly worse UX than keeping it addressable.
- **Replacement functionality and its validation requirements:** Studio's Test Repository/Execution
  Centre for the retired Repository/Run-Suite tabs (already live, already validated in production per
  doc 01's "coherent" assessment of those Studio areas) — no new validation needed for the replacement
  itself, only for the redirect/link-repointing correctness.
- **Compatibility/redirect strategy:** keep the `automation` URL segment resolving (relabeled in the
  sidebar and in-page, per Decision 1), rather than introducing a new segment and 404-ing or redirecting
  the old one — minimizes bookmark breakage. The removed Repository/Run-Suite tabs should not simply
  vanish from a bookmarked deep link into one of those specific tabs; if such deep links exist (**TBD at
  implementation time whether tab-level deep links into this page exist today** — not confirmed in this
  pass), they should redirect into Studio's equivalent area rather than 404 or silently show a missing
  tab.
- **Conditions before retirement of the duplicate surface:** Stage B's interim suite-inspector link fix
  must ship first (so no window exists where the only cross-link points nowhere useful); the
  rename/relocation (item 2) should land in the same change as the tab removal (item 3) so users never
  see a half-migrated page under the old name.

### Legacy Flow Builder (`static/pages/flow-builder.js`)

- **Unique functionality currently available:** the OTM-scenario-to-flow generation pipeline
  (`flow-builder.js:658-662`) reading `/api/copilot/projects/{id}/otm-scenario-library` — confirmed by
  doc 01/03 as the **only** place this capability exists today. Everything else in this file is
  superseded by Studio's own `builder` area per the already-executed 2026-11-04 decision D9.
- **Existing users/workflows that depend on it:** any user currently reaching Journey 1's "review/pick a
  scenario" step must go through this page today — there is no alternative path (doc 03 confirms this
  explicitly). This is the single workflow this retirement must not break.
- **API and data dependencies:** `/api/copilot/projects/{id}/otm-scenario-library` — this endpoint itself
  is not being retired, only its one frontend consumer is moving (from `flow-builder.js` to Studio's
  Discovery area).
- **Existing bookmarks/deep links:** reachable via the Ctrl+K command palette (`product-shell.js:53`,
  confirmed present, from anywhere including inside Studio) and one deep link from the legacy automation
  page's suite inspector (confirmed in doc 01 §3/§4, and repointed by Stage B's interim fix / removed by
  Stage C item 3). The sidebar entry itself is already commented out as of 2026-11-04 per decision D9 —
  this roadmap does not reverse that, it completes it.
- **Replacement functionality and its validation requirements:** the ported OTM-scenario hand-off inside
  Studio's Test Discovery (Stage C item 1) — must be validated for feature parity (same scenario source,
  same generated flow shape/fields, same error handling for a malformed or empty scenario library) before
  any removal step in item 4 proceeds. This is the single most safety-critical validation gate in the
  entire roadmap per the brief's explicit instruction.
- **Compatibility/redirect strategy:** once the port is validated, remove the Ctrl+K entry first, then
  the one remaining deep link, then delete the file — in that order, so nothing references a deleted
  file at any intermediate commit (mirroring this roadmap's "not before, to avoid a dangling reference"
  principle, stated identically in doc 02 Decision 2). A direct URL/bookmark to `/app/flow-builder` (if
  one exists in the wild — the sidebar entry being commented out since 2026-11-04 suggests this is
  already a low/declining-traffic path, but it has not been measured in this pass) should redirect into
  Studio's `builder` area or Discovery, not 404, for some defined compatibility window after the file is
  deleted — **exact redirect mechanism TBD at implementation time** (likely a small `_routeFromPath`
  special case in `portal.js`, not a server-side redirect, since this is a client-side SPA route).
- **Conditions before retirement:** (1) Discovery-area port complete and functionally validated against
  real project OTM data; (2) a defined post-port observation window with no regression reports; (3)
  command-palette and automation-suite-inspector references removed; (4) only then, file deletion.

---

## Final consolidated recommendation

1. **Recommended future-state navigation structure:** adopt doc 02's Discover → Author → Manage →
   Execute → Analyse → Govern lifecycle grouping as the organizing principle for the entire portal, with
   Automation Studio's existing rail already approximating this internally and the legacy `automation`
   page's surviving value relocated into the Analyse stage alongside Reports & Analytics — no new
   top-level sidebar section is required beyond this relabeling/relocation.
2. **Most serious current usability problems:** the four confirmed-broken journeys are the concrete
   evidence behind the "users lose track of where they are" complaint — Discovery's dead-end hand-off
   (Journey 1), Flow Builder's missing return control (Journey 3), the two-namespace suite
   creation/execution split (Journey 4), and Reports' unlinked failure rows and dead-end pointer text
   (Journey 7). These four, not a general redesign, are the roadmap's real target.
3. **Architectural changes that must happen first:** Stage A's shared breadcrumb component and unified
   project-context contract. Every one of the four broken journeys involves either disclosing location
   (breadcrumb) or carrying project scope across a page boundary (context contract) — building B/C/D
   against ad hoc, page-specific versions of either would recreate the exact fragmentation (three
   uncoordinated project-context stores, two bespoke breadcrumbs) this roadmap exists to close.
4. **Recommended implementation sequence: A → B → C → D**, in that order, because: A builds the shared
   primitives B/C/D all consume; B fixes the highest-user-impact broken journeys using those primitives
   and, in two cases, deliberately produces interim fixes that de-risk C's retirements (the suite-inspector
   link repoint, the taxonomy-coverage interim hand-off) rather than requiring C to land atomically; C's
   retirements are the highest-risk, least-reversible steps in the roadmap and are therefore scheduled
   only after B has proven the replacement patterns work and only after each retirement's own validation
   gate (see "Legacy migration safety") passes; D is portal-wide polish that depends on A's standards
   being finalized and benefits from B/C's fixes as proof-of-pattern, so it is sequenced last despite
   touching the largest number of files.
5. **Dependencies and risks:** the single highest risk in this roadmap is retiring legacy Flow Builder
   (Stage C item 4) before its OTM-scenario port is fully validated — this would delete the only working
   implementation of Journey 1's scenario-review step with no replacement, directly contradicting the
   brief's explicit instruction not to remove functionality merely because its navigation entry is
   duplicated. The second-highest risk is Stage A's breadcrumb migration subtly altering
   `.assurance-journey`'s permission-gating behavior for scoped accounts, which is why that migration
   carries its own dedicated regression test before any consumer adopts the shared component.
6. **What must be validated before legacy functionality is retired:** for the legacy `automation` page,
   that its Coverage/Comparison capability is correctly preserved and re-scoped onto the unified project
   context after relocation, and that its Repository/Run-Suite tabs' removal does not strand any
   tab-level deep link without a redirect. For legacy Flow Builder, that the ported OTM-scenario hand-off
   in Studio's Discovery area has full feature parity with the original pipeline, validated against real
   project data, observed for a defined window with no regressions, and that every reference to the file
   (command palette, the one remaining deep link) is removed before the file itself is deleted — never
   the reverse order.

---

## Binding implementation-quality constraints (apply at implementation time, not now)

These are not addressed further in this document because they are process constraints on the future
work, not planning content:

- Reuse the existing vanilla JS/CSS architecture; extend `static/ui-kit.js` and the existing `--ib-*`
  design tokens. No React or another frontend framework introduced for navigation (the one existing React
  island, Flow Builder's canvas tab, is unaffected by this roadmap and is not a precedent for adding more
  React).
- No unnecessary dependencies.
- Preserve backend API contracts unless a change is separately justified and documented (per Stage C's
  explicit decision not to delete the legacy `automation-suites` backend routes in this pass).
- Preserve auth/authorization/project-membership controls throughout — every navigation change in this
  roadmap must be re-verified against `core/rbac.py`/`core/scope_context.py`'s existing enforcement, not
  assumed to be navigation-only and therefore safe to ignore.
- No decorative/non-functional navigation controls — every control this roadmap introduces (back-button,
  breadcrumb segment, relocated page's nav entry) must be genuinely wired, not a placeholder.
- Meaningful automated regression coverage is required for every stage, per the "Regression tests
  required" subsections above and the mandatory regression matrix — not optional, not deferred to a later
  pass.
</content>
