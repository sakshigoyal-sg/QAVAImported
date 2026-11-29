# 11 — Portal sitemap (2026-11-29)

Every page of the portal, where it sits in the navigation, and the address that opens it. The table
between the markers is **generated from the live navigation** (`qvSitemap()` in `static/workspace-sections.js`)
for a super admin account and checked by `tests/test_workspace_navigation_ui.py::test_sitemap_matches_the_live_navigation`:
when a page or a section is added, that test fails until the table is regenerated with

```bash
QAVA_WRITE_SITEMAP=1 .venv/bin/python3 -m pytest tests/test_workspace_navigation_ui.py -k sitemap -q
```

The marketing site and the public event booth are separate trees: see [`../sitemap.md`](../sitemap.md).

## How addresses are built

- Every portal address starts with `/app/`; the server returns the same page for all of them and the app
  restores the page, section and record the address names (doc 08). Segments are full words, never abbreviated.
- A page opens at `/app/<page>`. A **section** (a tab or view inside the page) adds one segment:
  `/app/<page>/<section>`. The address always names the section that is open, and the navigation pane lists
  the open page's sections with the current one marked. An address without a section, or with an unknown one,
  is corrected in place to the open section (no extra history entry).
- The Dashboard is the one page whose address also carries a record: `/app/projects/<project id>/<view>`.
- Inside a Oracle release, the Release Validation pages are `/app/release-validation/<release>/<page>[/<section>]`
  (for example `/app/release-validation/26D/automation/comparison`); the same pages outside a release keep their plain address.
- Pages opened from another page have no sidebar entry. **Analysis Detail** is in the table below; its address names
  the analysis and its open tab, `/app/impact-detail/<analysis id>/<tab>`, and a reload or shared link reloads it
  (the old `/app/impact-detail` with no analysis lands on Release Analysis). Execution Evidence is
  `/app/automation-run-detail/<run id>`; Regression Suite Review and Release Cycle are opened from their parent
  and have no sections. Automation Studio owns its sub-addresses, `/app/automation-studio/<area>[/<record id>]`, with
  its own navigation (doc 08).
- **Result views** (Analysis Detail's tabs, FDD Generation's Preview / Test cases / Raw JSON) exist only once there is a
  result. Until then the pane lists none and the address has no section; a cold load of one that has no result
  to show falls back to the page's start and the address is corrected.
- **Records inside a page:** a Release Explorer change is `/app/release-explorer/<view>/<change id>` (reload and
  Back restore it; choosing a view in the pane closes it). An execution opened from Automation
  (`/app/automation-run-detail/<run id>`) keeps Automation's three views in the pane; choosing one returns to Automation.
- **Not sections:** the suite inspector on the Automation page is a modal dialog, not a place you are in, so its tabs
  are not in the pane or the address.
- FDD Generation was `/app/fdd`; that address still opens it and is rewritten to the full-word one.

## Pages and sections

<!-- sitemap:start -->

### Dashboard

| Page | Address | Sections |
|---|---|---|
| Projects | `/app/projects` | Health Dashboard `/app/projects/<project id>/health`<br>Attention Queue `/app/projects/<project id>/overview`<br>Test Management `/app/projects/<project id>/test-management`<br>Run History `/app/projects/<project id>/run-history`<br>Integrations `/app/projects/<project id>/integrations` |

### Release Validation

| Page | Address | Sections |
|---|---|---|
| Releases | `/app/release-validation` |  |
| Release Analysis | `/app/impact` |  |
| Feature Adoption | `/app/feature-adoption` |  |
| Release Explorer | `/app/release-explorer` | Overview `/app/release-explorer/overview`<br>All changes `/app/release-explorer/all-changes`<br>Opt-in `/app/release-explorer/opt-in`<br>AI and agents `/app/release-explorer/ai-and-agents`<br>Testing `/app/release-explorer/testing`<br>Geographic `/app/release-explorer/geographic`<br>Tax and compliance `/app/release-explorer/tax-and-compliance` |
| Automation | `/app/automation` | Coverage `/app/automation/coverage`<br>Release comparison `/app/automation/comparison`<br>Failed and impacted tests `/app/automation/impacted` |
| Release Command Centre | `/app/platform-intelligence` |  |
| Business Process Coverage | `/app/taxonomy-coverage` |  |
| Analysis Detail (opened from Release Analysis) | `/app/impact-detail/<analysis id>` | Findings `/app/impact-detail/<analysis id>/findings`<br>Opt-in changes `/app/impact-detail/<analysis id>/opt-in-changes`<br>AI capabilities `/app/impact-detail/<analysis id>/ai-capabilities`<br>Regression areas `/app/impact-detail/<analysis id>/regression-areas`<br>Actions `/app/impact-detail/<analysis id>/actions`<br>Redwood and deprecations `/app/impact-detail/<analysis id>/redwood-and-deprecations`<br>Coverage gaps `/app/impact-detail/<analysis id>/coverage-gaps` |

### Implementation

| Page | Address | Sections |
|---|---|---|
| Overview | `/app/implementation` |  |
| FDD Generation | `/app/functional-design-documents` | Preview `/app/functional-design-documents/preview`<br>Test cases `/app/functional-design-documents/test-cases`<br>Raw JSON `/app/functional-design-documents/raw-json` |
| Configuration Studio | `/app/config-studio` | Documents `/app/config-studio/documents`<br>Requirements `/app/config-studio/requirements`<br>Integrations `/app/config-studio/integrations`<br>Environments `/app/config-studio/environments`<br>Assistant `/app/config-studio/assistant`<br>Changes `/app/config-studio/changes`<br>Readiness `/app/config-studio/readiness` |
| Generate Test Cases | `/app/test-generation` |  |
| Test Chat | `/app/test-chat` |  |
| Vision Plus | `/app/video` |  |
| Test Estimation | `/app/test-estimation` |  |
| Automation Pricing | `/app/automation-pricing` |  |

### Automation

| Page | Address | Sections |
|---|---|---|
| Automation Studio | `/app/automation-studio` | Test Discovery `/app/automation-studio/discovery`<br>Record & Create `/app/automation-studio/record`<br>Flow Builder `/app/automation-studio/builder`<br>Test Repository `/app/automation-studio/tests`<br>Components `/app/automation-studio/components`<br>Object Repository `/app/automation-studio/objects`<br>Test Data `/app/automation-studio/data`<br>Test Suites `/app/automation-studio/suites`<br>Execution Centre `/app/automation-studio/runs`<br>Reports & Analytics `/app/automation-studio/reports`<br>Environments `/app/automation-studio/environments`<br>Settings & Governance `/app/automation-studio/governance` |

### Knowledge

| Page | Address | Sections |
|---|---|---|
| Implementation Copilot | `/app/copilot` |  |
| Copilot Admin | `/app/copilot-admin` |  |
| Knowledge Base | `/app/knowledge-base` |  |
| Knowledge Graph | `/app/platform-knowledge-graph` | Test Cases `/app/platform-knowledge-graph/test-cases`<br>Business Processes `/app/platform-knowledge-graph/business-processes`<br>Requirements `/app/platform-knowledge-graph/requirements`<br>Modules `/app/platform-knowledge-graph/modules`<br>KB Entries `/app/platform-knowledge-graph/knowledge-base-entries`<br>E2E Scenarios `/app/platform-knowledge-graph/end-to-end-scenarios`<br>Releases `/app/platform-knowledge-graph/releases`<br>Changes `/app/platform-knowledge-graph/changes` |

### Administration

| Page | Address | Sections |
|---|---|---|
| Settings: Platform Keys | `/app/platform-settings` |  |
| Setup: Fusion connections | `/app/fusion-setup` |  |
| Platform Dashboard | `/app/platform-dashboard` |  |
| SME Review Queue | `/app/platform-review` |  |
| Agent Mesh | `/app/platform-mesh` |  |
| Job History | `/app/history` |  |

<!-- sitemap:end -->
