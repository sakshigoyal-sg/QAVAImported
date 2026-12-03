# QAVA — Current-State Navigation Sitemap

> Part 1 of the IA & Navigation Blueprint. Assessment only — no code was changed to produce this
> document. Scope: the logged-in portal app under `/app` (a client-side SPA). The marketing site
> (served at `/`, real server URLs, its own separate `docs/architecture/sitemap.md` section) is
> excluded — it is not part of the user-navigation confusion this blueprint addresses.
>
> This document **extends** the existing `docs/architecture/sitemap.md` (2026-10-08) rather than
> replacing it: that doc's top-level page list and real-URL deep-link scheme
> (`_PAGE_URL_SEGMENT`/`_routeFromPath`/`_applyRoute`, `static/portal.js:682-787`) are accurate and
> are not re-derived here. This document adds what that one doesn't cover: Automation Studio's full
> internal structure, the legacy `automation` page's real behavior, and cross-cutting navigation
> mechanics (project context, breadcrumbs, back-controls) verified across the whole portal.

---

## 1. Hierarchy

```
/app  (SPA — all children are JS-toggled divs; see docs/architecture/sitemap.md for the full ~25-page list)
│
├── automation-studio                           Automation Studio (own rail, own breadcrumb)
│   │                                           Entry: sidebar "AUTOMATION" section, no URL segment
│   │                                           of its own — not deep-linkable below /app/automation-studio
│   ├── [Plan]
│   │   ├── overview                             Overview — dashboard, no sub-tabs
│   │   └── discovery                            Test Discovery — split list/cards, hands off to builder
│   ├── [Build]
│   │   ├── record                               Record & Create — inline live-recording panel + edit modal
│   │   ├── builder                              Flow Builder — editor only, never a standalone list
│   │   │   ├── [tab] canvas                       React Flow graph (the one React island in the app)
│   │   │   ├── [tab] steps                        Flat step list
│   │   │   └── [tab] code                         Raw qava.flow/1 JSON
│   │   ├── tests                                Test Repository — list → row opens builder
│   │   ├── components                          Components — same list view, kind=component
│   │   ├── objects                              Object Repository — list, grouped by page
│   │   └── data                                 Test Data — [sub-tab] datasets | secrets
│   ├── [Run]
│   │   ├── suites                               Test Suites — cards + schedules section
│   │   ├── runs                                 Execution Centre — list → run detail (full swap)
│   │   └── reports                              Reports & Analytics — dashboard, row→builder handoff
│   ├── [Configure]
│   │   ├── environments                        Environments — cards + runner table + app-support table
│   │   └── governance                          Settings & Governance — [sub-tab] access|rules|audit|recorder
│   └── (hidden) guide                          Training Guide — reached only via links; mis-highlights
│                                                 the rail as "tests" (see §4)
│
├── automation                                  "Automation Operations" (legacy; see §3 — distinct
│   │                                           product from automation-studio, not a tab of it)
│   ├── [tab] coverage                           Automation Coverage — KPI cards
│   ├── [tab] repository                         Test Repository — ITS OWN test list (not Studio's)
│   ├── [tab] comparison                         Release Comparison (26B vs 26C)
│   └── [tab] impacted                           Failed & Impacted Tests — read-only, no row links
│   (inline inspector panel per test: overview/tests/evidence/failures/history/actions/trend)
│
├── automation-run-detail                       Legacy automation's own run-detail page (separate
│                                               from Automation Studio's run detail)
│
├── flow-builder                                LEGACY, separate editor (see §4) — sidebar entry
│                                                commented out 2026-11-04, still reachable via the
│                                                Ctrl+K command palette and one deep link from
│                                                automation's suite inspector
│
├── taxonomy-coverage                            Platform / Taxonomy Coverage — "Generate E2E Flows"
│                                                is a dead end (see 03-user-journeys.md Journey 1)
│
├── projects                                     Projects workspace — real internal tabs
│   ├── [tab] health        (default)
│   ├── [tab] overview
│   ├── [tab] testmgmt       → redirects legacy navigateTo('test-mgmt') here
│   ├── [tab] runhistory     → redirects legacy navigateTo('run-history') here
│   └── [tab] integrations
│
└── (all other top-level pages — testgen, impact (+impact-detail), feature-adoption,
    config-review, fdd, config (+config-results), video, platform-*, copilot(-admin), kb,
    history, release-cycle, etc.) — see docs/architecture/sitemap.md, unchanged by this pass.
```

---

## 2. Detailed screen inventory

Only screens new or materially clarified by this pass are tabled in full; the rest of the ~25
top-level pages keep the shape already documented in `docs/architecture/sitemap.md`.

| Screen | Page/route id | Parent | Entry points | Exit destinations | Actions | Type | Related modules |
|---|---|---|---|---|---|---|---|
| Automation Studio (any area) | `automation-studio` | App root | Sidebar nav-item only (`static/index.html:80-83`) | Rail link to any area; "Go to Projects"/"QAVA home" | Switch area, switch project | Page (no own URL segment) | All 13 areas below |
| Overview | `overview` (Studio) | Automation Studio | Rail default | Rail | View KPIs/charts | Full-area swap | — |
| Test Discovery | `discovery` | Automation Studio | Rail | `stGo('builder', newId)` via "Generate flow" | Browse discovered processes, generate flow | Full-area swap | OTM/taxonomy data (indirect — see Journey 1) |
| Record & Create | `record` | Automation Studio | Rail | `stBuilder()` on "Stop & save" | Watch live recording, edit step (modal), stop & save | Full-area + inline live panel + modal | QAVA Recorder extension |
| Flow Builder | `builder` | Automation Studio | Repository row, New test, migration import, recording hand-off, component picker, Reports row — **never from rail with no id** | Stays on same test after save (`fbSave`); only leaves via rail or `fbMore('delete')`→Repository | Edit canvas/steps/JSON, run, duplicate, history, delete | Full-area editor, 3 internal tabs + persistent inspector | `qava.flow/1` model |
| Test Repository / Components | `tests` / `components` | Automation Studio | Rail | `stGo('builder', t.id)` on row click | Filter/sort, import (modal), delete (guarded) | List → full-area swap into editor | Flow Builder |
| Object Repository | `objects` | Automation Studio | Rail; "Save to Object Repository" from a step | Add/Edit modal | Create/edit/reuse objects | List + modal | Flow Builder steps |
| Test Data | `data` | Automation Studio | Rail | Dataset/secret modals | CSV import (modal), create/edit dataset or secret | List w/ 2 sub-tabs + modals | Parameterise/variants |
| Test Suites | `suites` | Automation Studio | Rail | Suite/schedule/regression-pack modals | Create suite, schedule, AI regression-pack | List + modals | Execution Centre |
| Execution Centre | `runs` | Automation Studio | Rail; suite/test "Run" actions | `← All runs` back to list (filters/segment preserved via module state; no pagination to lose — list is unpaginated) | Inspect run, drill into step/evidence (inline timeline + lightbox), rerun | List → full-area swap into run detail | Playwright driver, evidence |
| Reports & Analytics | `reports` | Automation Studio | Rail | Row → `stGo('builder', test_id)` | Filter by day-range | Full-area dashboard | Flow Builder |
| Environments | `environments` | Automation Studio | Rail | n/a | Register/edit (modal), activate/deactivate, check connection, remove (plain `confirm()`, no structured blocker dialog) | Full-area, modals for register/edit only | Runner/agent health |
| Settings & Governance | `governance` | Automation Studio | Rail | n/a | Manage access/rules/audit/recorder settings | Full-area, 4 sub-tabs | Members, audit |
| Training Guide | `guide` (hidden) | Automation Studio | Link from a test's guide action | `← Back to test` | Read guide | Full-area, **mis-highlights "Test Repository" in the rail** | — |
| Automation Operations (legacy) | `automation` | App root | Sidebar nav-item, separate from Automation Studio | `automation-run-detail`; one link out to legacy `flow-builder` (suite inspector Actions tab only) | Run an *existing* suite, browse coverage/comparison, inspect impacted tests (no row links) | Page, 4 tabs + inline inspector | Its own `/api/copilot/.../automation-suites` namespace — **not** Studio's `/api/studio/.../suites` |
| Automation run detail (legacy) | `automation-run-detail` | Automation Operations | Row click in legacy Runs tab | Back to Automation Operations | View run detail | Own page div | — |
| Flow Builder (legacy) | `flow-builder` | — (orphaned from sidebar) | Ctrl+K command palette (from anywhere, including inside Studio); one deep link from legacy automation's suite inspector | n/a | Edit flows in the pre-Studio model | Page (sidebar entry commented out 2026-11-04) | Distinct data model from Studio's `builder` |
| Taxonomy Coverage | `taxonomy-coverage` | App root | Sidebar | "Open full process map" (`pmOpenForProject`); "Generate E2E Flows" produces only an inline status + Excel download, **no handoff to any editor** | Close coverage gaps, generate flows (dead-end output) | Page | OTM scenario library (only truly reachable via legacy `flow-builder.js`) |

---

## 3. Legacy `automation` page vs. Automation Studio — confirmed, not speculative

These read to a user as **two unrelated products sharing a sidebar**, not one feature with two
views:

- No shared file: the legacy page is implemented inline in `static/portal.js` (`automationInit`,
  portal.js:8016); Automation Studio is `static/pages/studio.js`. Different files, different data.
- Different API namespaces for the same concept ("suite"): legacy uses
  `/api/copilot/projects/{id}/automation-suites`; Studio uses `/api/studio/projects/{id}/suites`.
  Nothing in the frontend reconciles or cross-references the two.
- The legacy page can **run** an existing suite but has **no suite-creation UI anywhere** —
  creation only exists in Studio.
- Only one cross-link exists between them in either direction: the legacy suite inspector's Actions
  tab says *"Flow-level approval exists separately in Flow Builder"* and links to the **legacy**
  `flow-builder` page (portal.js:8766-8771) — not to Automation Studio.
- `static/index.html:2537-2540`'s own comment calling the legacy page "frontend/demo-only... no
  backend endpoints exist yet" is **stale and contradicted by the code** — real endpoints are called
  throughout, and a later comment (portal.js:7971-7978) documents a "Phase 5" swap to real per-project
  data. This drift is itself a maintenance-confusion risk worth fixing regardless of the IA decision.

## 4. The duplicate Flow Builder entry point — confirmed

Two independently reachable "Flow Builder" destinations exist in the live product with the same
name, landing on functionally unrelated editors:
- **Legacy** `static/pages/flow-builder.js` (1,129 lines, own data model) — sidebar entry commented
  out 2026-11-04 ("Automation Studio decision D9: the Automation Studio's Flow Builder supersedes
  it"), but still reachable via the Ctrl+K command palette (from anywhere, including from inside
  Studio itself) and the one deep link noted in §3. It is also the **only** place the OTM
  scenario-to-flow generation logic lives (`flow-builder.js:658-662`), so it isn't purely dead
  weight — see Journey 1 in `03-user-journeys.md`.
- **Studio's own** `builder` area — the actively maintained editor, reached only through Studio's
  rail/Repository, never through the command palette or sidebar by name.

## 5. Project-context handling — three uncoordinated stores

Not unified portal-wide:
1. Shared topbar switcher `#product-project-context` — read by `feature-adoption.js` (as a fallback)
   and `studio.js` (for its own pre-selection).
2. `config-review.js`'s own independent `crv.projectId` — never reads the topbar switcher.
3. `window._pdCurrentProjectId` / `window._automationProjectId` — used only by the legacy `automation`
   page and `taxonomy-coverage`'s per-project section, set from the Projects workspace.

## 6. Breadcrumbs — only two real implementations exist

- **`.assurance-journey`** — a genuinely clickable 3-step bar: `platform-intel` → `taxonomy-coverage`
  → `automation` (markup `static/index.html:2542-2546`, gating logic `_gateAssuranceJourneySteps`,
  portal.js:398-428, which disables rather than hides a step a scoped account can't reach). Styled
  in two separate, non-identical CSS rule blocks (`style.css:181-234` and `:6593-6602`) — drift worth
  fixing regardless of the IA decision.
- **Studio's own** single-level breadcrumb (`st-crumbs`) — never grows a second segment for an open
  test/run/object, and mis-highlights the rail for the Training Guide (§2).
- No other page in the entire portal has a breadcrumb.

## 7. Reusable navigation/design primitives already available (for the proposal in Deliverable 2/4)

From `static/ui-kit.js` (loaded before `portal.js`, shared everywhere):
- `showToast`, `uiConfirm`/`uiPrompt` (real modal dialogs, not native), `errorState`/`emptyState`/
  `loadingState`, `fieldError`.
- A **global focus-trap/Esc manager** (ui-kit.js:493-584) that auto-applies, via a `MutationObserver`,
  to any `.modal-overlay, .tc-modal-overlay, .product-command-overlay, .crv-drawer, .fa-drawer,
  [role="dialog"]` — every existing modal already gets this for free; a new structured dialog (e.g.
  the proposed Environments blocked-delete dialog) needs no new plumbing.
- A generic mobile nav drawer (`setupNavDrawer`) and keyboard-activation layer (`enhanceClickable`).
- **No breadcrumb component exists in ui-kit.js** — both real breadcrumbs today (`.assurance-journey`,
  Studio's `st-crumbs`) are bespoke, independently styled. A shared breadcrumb component belongs in
  ui-kit.js if the future-state proposal standardizes breadcrumbs portal-wide.

`static/style.css` navigation tokens: `--sidebar-w: 228px` (overridden to `0px` via
`body.studio-fullwidth` — how Studio hides the main sidebar), `--ib-red`/active-state styling on
`.nav-item.active`.

---

## Visual diagram

A Mermaid sitemap diagram covering this hierarchy is published as an Artifact (see the message
accompanying this document) rather than embedded as a static image, so it stays reviewable/iterable.
