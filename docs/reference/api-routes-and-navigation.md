<!-- Moved verbatim from CLAUDE.md on 2026-12-01 (context diet). Paths in this file are repo-root-relative. -->


## API Routes

The full route table lists contracts, permissions and caveats in
[API routes](../architecture/api-routes.md). `app.py` registers legacy handlers and mounts capability routers.
Configuration Review, Feature Adoption and environment profiles live in the corresponding modules under
`core/api_routes/`. Legacy requests that use authenticated JSON parsing with extra fields share the
`request_bodies.py` dependency there. The registered OpenAPI document gives the schema for public API routes.

**Sitemap** (which pages exist and how they're reached — real marketing URLs vs.
the portal SPA's client-side-only page tree, and the gap that the SPA has no
deep-linkable routes today): [`docs/architecture/sitemap.md`](docs/architecture/sitemap.md).

| Area | Routes |
|---|---|
| Auth | `POST /auth/login` (JWT), `/auth/register` (closed) |
| Jobs | `POST /upload` (test gen), `/scenario/generate`, `/impact/analyze`, `/enterprise/impact`, `/video/upload`, `/fdd/generate`, `/batch/*`; `GET /status/{job_id}`, `/download/{job_id}`, `/history`, `/agent/activity` |
| KB | `/kb/entries`, `/kb/upload`, `/kb/stats` (no `/api/knowledge-base`) |
| Copilot | `POST /api/copilot/sessions`, `/api/copilot/chat` (no `/api/copilot/query`) |
| Projects | `/api/copilot/projects` (org-visibility aware) and the `/api/copilot/projects/{id}/...` family: test-cases, executions, automation-suites (+ `/operations`), environments, flows/flow-versions/objects, otm-scenario-library, release-cycles (pilot), configuration-review, feature-adoption, release-assurance, integration-status, attention-queue, impact-jobs/regression-suite |
| Releases | `/api/releases`, `/api/releases/{r}/whats-new`, `/api/release-explorer/{r}` (+ `/changes/{id}`, `/changes/{id}/images/{name}`), `/api/intelligence/*` |
| Event booth (public, no login) | `/api/event/26d-impact/catalogue`, `/industry-relevance`, `POST /leads`; `/leads/export` is privileged-only |
| Platform | `/api/knowledge-graph/*`, `/api/scenarios/*`, `/api/taxonomy/*`, `/api/agents/mesh*`, `/api/prompts/*`, `/api/model-router/*`, `/api/plugins/*`, `/api/readiness/*`, `/api/regression/*`, `/api/audit`, `/api/telemetry/*`, `/api/cost-stats`, `/api/v1/workflows*` |
| Config platform | `/api/config-platform/fscr`, `/connections` (admin), `/projects/{id}/connections/{env}/approve|connect|status|preflight|disconnect` (admin), `/projects/{id}/design-documents`, `/design-requirements`, `/design-decisions`, `/integrations` (+`/check-connectivity`, `/transaction-result`), `/environments`, `/snapshots`, `/sessions`, `/assistant/chat`, `/change-requests` (+`/propose`, `/approve-plan`, `/prepare`, `/approve-execution`, `/execute`, `/reconcile`, `/resolve-reconciliation`, `/verify`, `/tests/select`, `/tests/collect`, `/close/{reject|cancel}`), `/readiness` (+`.md`, `.xlsx`) |
| Health | `GET /health` → `{"status": "ok"}` only (no `/api/health`; provider/format detail is super_admin-only `GET /api/admin/platform-info`, VAPT-017) |
| Automation Studio | `/api/studio/projects/{id}/...` (`core/automation_studio/routes.py`); environments, runner health and the agent API are listed in [`api-routes.md`](docs/architecture/api-routes.md#automation-studio-environments-and-runners-2026-11-06-phase-1); Phase 3 test intelligence (requirements, process flows, generated test cases, coverage, regression from a change, failure analysis, healing review; `core/automation_studio/intelligence.py`, tables `studio_discoveries`, `studio_requirements`, `studio_test_designs`, `studio_trace_links`) in the [Phase 3 section](docs/architecture/api-routes.md#automation-studio-test-intelligence-2026-11-10-phase-3) |

**Navigation (Stages A–D built 2026-11-12;** as-built record: [`docs/architecture/navigation/09-implementation-status.md`](docs/architecture/navigation/09-implementation-status.md)**).**
Automation Studio areas and records are deep-linkable under `/app/automation-studio/<area>` and
`/tests|components|runs/<id>`; the legacy `flow-builder` page redirects to Test Discovery and stays reachable only
as a labelled fallback; the legacy `automation` page is titled "Release coverage and comparison" (page id and
`/app/automation` unchanged). Legacy files and routes were not deleted. Tests: `tests/test_navigation_stages.py`,
`tests/test_navigation_studio_ui.py`.

**Workspace navigation (2026-11-29;** as built: [`docs/architecture/navigation/10-workspace-navigation.md`](docs/architecture/navigation/10-workspace-navigation.md)**).**
Above 820px the shell is an icon rail of workspaces plus a hideable pane for the open one
(`static/workspace-rail.js`); the workspaces are Release Validation, Implementation, Automation,
Knowledge, Administration, besides Projects/Dashboard; below that the old drawer with collapsible groups. `static/workspace-nav.js` owns the section model,
the release scope (`/app/release-validation/<release>/<page>`, e.g. `/26D/automation/coverage`), the shared
breadcrumb and the "Back to <parent>" link; `portal.js` still writes every address. Client accounts (demo1/demo2) get the same groups trimmed to their pages, always open, no release scope.
Every older address keeps
working (a plain `/app/automation/...` shows all releases). A new sidebar page needs an entry in
`QV_PAGE_SECTION` (and `QV_RELEASE_PAGES` if it works inside one release). Frontend only, no server change.
Tabs and views inside a page are registered in `QV_SECTIONS` (`static/workspace-sections.js`): they show in the pane and in the
address (`/app/<page>/<section>`). The generated sitemap is `docs/architecture/navigation/11-sitemap.md` (a test keeps it true).
Tests: `tests/test_workspace_navigation_ui.py`.

Failure reasons shown in the Automation page and the Project Dashboard attention queue come from
the execution record's real `failure_type` / notes, or read "Not yet classified" — the old
hash-of-test-id `_categorizeFailure()` (which invented root causes) was removed 2026-11-04.
