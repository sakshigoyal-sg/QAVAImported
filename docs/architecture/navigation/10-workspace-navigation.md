# 10 — Workspace navigation (as built, 2026-11-29)

The sidebar is organised by workspace: **Projects**, then five collapsible sections. Only the active
section is open; the others stay collapsed until the user opens one by its header. Frontend only:
no server route, schema or permission changed. Code: `static/workspace-nav.js` (model, release
scope, breadcrumb, landing pages), hooks in `static/portal.js` (`_buildAppPath`, `_routeFromPath`,
`_applyRoute`, `_doNavigate`), markup in `static/index.html`, styles in `static/style.css`.

## Shell: icon rail + pane (2026-11-29, `static/workspace-rail.js`)

Above 820px the navigation has two levels. A 64px **rail** of icons, one per workspace (Dashboard, Release
Validation, Implementation, Automation, Knowledge, Administration; only those the account has), is always
there. Beside it a 236px **pane** lists the open workspace's pages and sub-menus under its name, with a hide
control; hiding it leaves the rail and gives the page the width (remembered in `localStorage`, key
`qava.navPane`; focus moves to the control that brings it back). A rail icon opens the workspace's landing
page, or the release that is already open, or the account's first page in it. Names show as tooltips and
accessible names. Sub-menus: the Dashboard pane lists the project's own views (Health Dashboard, Overview,
Test Management, Run History, Integrations; the page's tab strip steps aside while the pane is shown);
an open release's pages collapse under the release entry (the page on screen always stays listed).
Automation opens Automation Studio full width, which brings its own rail, breadcrumb and Back control (doc 08).
Below 820px the previous drawer with collapsible groups is used. The sidebar is still the one source of labels
("Release Analysis" everywhere; it was "Oracle Release Analysis" / "Release Intelligence").

## Sections inside a page (`static/workspace-sections.js`)

A page that switches between tabs or views (Dashboard, Automation, Configuration Studio, Release Explorer,
Knowledge Graph) lists them in the pane under its entry, the current one marked and the page itself shown
as their parent. The address carries the section (`/app/release-explorer/opt-in`), so a reload, a shared link and
Back and Forward all restore it. Choosing a section pushes a history entry; an address with no section or an unknown
one is corrected in place. The page's own tab strip stays (it carries counts and is the only control while the
pane is hidden); the Dashboard's strip steps aside while the pane is shown. A new tabbed page is added to `QV_SECTIONS`.
The full list of pages, sections and addresses is [`11-sitemap.md`](11-sitemap.md), generated from the live navigation.

## Navigation tree

| Section | Entries (page id) | Notes |
|---|---|---|
| Projects | `projects` | Top-level entry. Release Cycle (`release-cycle`, pilot) stays a child of the project. |
| Release Validation | **Releases** (`release-validation`, new landing) → open a release → **release chip** (release home), Oracle Release Analysis (`impact`), Feature Adoption, Release Explorer (26D only, its data is 26D only), **Automation** (`automation`, titled "Release coverage and comparison"). *Across releases:* Release Command Centre (`platform-intel`), Business Process Coverage (`taxonomy-coverage`). | Release entries appear once a release is open. Children: Analysis Detail and Regression Suite Review under Oracle Release Analysis; Execution Evidence (`automation-run-detail`) under Automation. |
| Implementation | **Overview** (`implementation`, new landing), FDD Generation, Configuration Studio, Configuration Review (`config-review`), Generate Test Cases, Test Chat, Vision Plus, Test Estimation, Automation Pricing | The topbar project is the context: the crumb and landing name it. Configuration Review moved here from Release Intelligence: it compares business-unit configuration with a reference, not a release. Product-wide settings stay in Administration. |
| Automation | Automation Studio, plus deep links to its Test Repository, Test Suites, Execution Centre, Reports & Analytics | The Studio is full-screen with its own rail, breadcrumb and "Back to …" control (doc 08), so its rail is this workspace's sub-navigation. |
| Knowledge | Implementation Copilot, Copilot Admin, Knowledge Base, Knowledge Graph | No landing page. |
| Administration | Settings: Platform Keys, Fusion connections, Platform Dashboard, SME Review Queue, Agent Mesh, Job History | No landing page. |

Not built, stated: there is no standalone **Regression Planning** page. Regression Suite Review needs an
impact-analysis job, so it stays a child of Oracle Release Analysis. Automation Studio has no release
field, so Studio screens are not release-scoped (see "Release scope" below).

## States

- **Active section**: white header, red chevron, group open, `aria-current="true"` on its header.
- **Current page**: the existing `.nav-item.active` (red left border, tinted background) and
  `aria-current="page"`. A child page keeps its parent entry current. On a release home the release chip
  is current.
- Section headers are `<button aria-expanded aria-controls>`. Sidebar entries get `tabindex="0"`,
  `role="link"`, Enter/Space and a visible `:focus-visible` outline.
- Scoped client accounts (`allowed_features`: demo1, demo2) see the **same groups, trimmed to their pages**
  (`.sidebar.nav-flat`): Dashboard first, then labelled groups that are always open. Headers are labels, not
  controls (out of the Tab order). They have no release workspace: release scope is ignored, so their pages
  and addresses never carry a release. Their crumb reads `<project> / <page as the sidebar names it>`
  and the project crumb returns to the Dashboard; a child page (Execution Evidence) names its parent as the
  sidebar does ("Back to Automation"). They land on the project Dashboard.
- Names: the **sidebar is the one source** for crumbs, back links and landing cards (`qvLabel`).
- Release pages are indented under the open release with a guide line, also while current.
- A section whose entries are all hidden for the account is hidden (`qvSyncSections`).

## Addresses

| Address | Shows |
|---|---|
| `/app/release-validation` | release list |
| `/app/release-validation/<release>` | release home (`26D`, validated as `YY[A-D]`) |
| `/app/release-validation/<release>/<page>[/…]` | a release page in that release, e.g. `/26D/automation/coverage`, `/26D/impact`, `/26D/automation-run-detail/<run id>` |
| `/app/implementation` | Implementation overview |
| `/app/automation-run-detail/<run id>` | one run outside a release (new: the run id is in the path, so reload and shared links work) |

Compatibility: every existing address still works unchanged. A plain release-page address
(`/app/automation/coverage`, `/app/impact`, an old bookmark) shows the page **across releases**, as before.
Corrections use a replace (doc 08 §1): `/app/automation-run-detail` without an id → the automation list
(same release); a non-release page under a release (`/app/release-validation/26D/knowledge-base`) → that
release's home; a malformed release → the release list. Only a release code and the run id the page
already shows go in a path; never names, search text or filters.

## Release scope

The address decides the scope on load, reload, Back and Forward. Within the tab the open release is also
remembered (`sessionStorage`, key `qava.releaseScope`), so a sidebar click into a release page keeps it.
It is passed to each page explicitly:

- Oracle Release Analysis: the form's release select is set to it.
- Feature Adoption: loads that release (`faSetRelease`).
- Automation: `_buildRealAutomationData(projectId, release)` keeps only that release's runs, so the summary,
  KPI charts, last run, trend and execution history all describe the release; the history says how many
  runs of other releases were left out.
- Execution Evidence: its back button reads "← Back to Automation · 26D" and returns to the release's list.

Opening Automation Studio from the release Automation page keeps the existing hand-off: the Studio's
back control returns to the release Automation page, still in the release. Studio screens themselves
show every release (the Studio has no release field).

## Breadcrumb and parent link

One trail above the page title (`#qv-page-crumbs`, `QavaUI.renderBreadcrumb`):
`Workspace → release or project → parent page → page`, e.g.
`Release Validation / 26D / Automation / Execution Evidence`, `Implementation / Project Alpha / FDD Generation`.
A segment the account cannot open is shown but inert (doc 04: gate, don't hide). Each nested page gets one
labelled link to its logical parent ("← Back to 26D", "← Back to Implementation"); the history-based global
Back bar steps aside when that link is shown. Pages with their own back button (Analysis Detail, Regression
Suite Review, Execution Evidence, Release Cycle) keep it, and no second one is added. The Studio keeps its own.

## Tests

`tests/test_workspace_navigation_ui.py` (real browser, isolated server): the three journeys (release →
Automation → run → back; the same pages outside a release and the Studio from the collapsed Automation
group; Implementation → FDD Generation / Configuration Studio → back), reload and direct links, Back and
Forward, compatibility redirects, keyboard focus and Enter, a collapsed section opened by its header, and a
scoped account's flat list. Structural tests updated: `tests/test_navigation_stages.py`,
`tests/test_ux1_assurance_shell.py`.

## One place for a page's views (2026-11-29)

Above 820px a page's views (Release Explorer tabs, Configuration Studio tabs, Knowledge Graph types, the
Automation page's three views, FDD result views, Analysis Detail tabs, the Dashboard's project views) are
chosen in the navigation pane only. The page's own tab strip is hidden while the pane is open
(`body:not(.qv-pane-hidden)` rules at the end of the rail block in `style.css`) and returns when the pane is
hidden, since it is then the only control. Counts the tab strip carried (Analysis Detail) are shown on the
pane item (`count` in the `QV_SECTIONS` entry). Below 820px the page tabs stay. Record pages (an analysis,
a run) keep the breadcrumb as the way back; top-level pages still show the trail with the release.
Not done: the release as a `?release=` filter instead of a path segment (the address still carries it).
