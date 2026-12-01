---
name: workspace-navigation
description: Use when changing portal navigation: sidebar, workspace rail and pane, page tabs, breadcrumbs, release scope in the address, client-account menus, deep links, or adding a page or tab. Not for page content.
---

# Workspace navigation

Authoritative docs: `docs/architecture/navigation/10-workspace-navigation.md` (as built), `11-sitemap.md` (generated, a test keeps it true), `09-implementation-status.md`. An open redesign (single sidebar, tabs only, release as a filter) is a separate product track; do not start it from here.

## Where things live
- `static/workspace-nav.js`: section model, release scope, breadcrumb, "Back to" link. A new sidebar page needs an entry in `QV_PAGE_SECTION`; if it works inside one release also `QV_RELEASE_PAGES`; labels in `QV_NAV_LABEL`.
- `static/workspace-rail.js`: icon rail and hideable pane above 820 px; below that the drawer with collapsible groups.
- `static/workspace-sections.js`: tabs and views inside a page, registered in `QV_SECTIONS`; they appear in the pane and in the address (`/app/<page>/<section>`).
- `static/portal.js`: writes every address (`_buildAppPath`, `_routeFromPath`, `_applyRoute`, `_legacyRedirect`).
- Client accounts (demo1/demo2) get the same groups trimmed to their pages, always open, no release scope.

## Rules
1. Every older address must keep working (route through `_legacyRedirect`); a plain `/app/automation/...` shows all releases.
2. One name per concept: sidebar label, page title, tab and breadcrumb agree; spell URL segments in full words.
3. A page with views registers them in `QV_SECTIONS`; do not hand-roll tab state.
4. Config pages opened from release analysis stay under Release Validation; Regression Suite Review must not collapse the menu.
5. Frontend only: no server change is needed for navigation.

## Validate (once per batch)
`tests/test_workspace_navigation_ui.py`, `tests/test_navigation_stages.py`, `tests/test_navigation_studio_ui.py`, `tests/test_inline_handler_lint.py`. Regenerate the sitemap doc if a page or tab changed.
