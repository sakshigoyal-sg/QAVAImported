# Sitemap

> Where every page actually lives — real server URLs vs. client-side-only state.
> Verified against `app.py`'s route mounts and `static/portal.js`'s navigation code
> on 2026-10-08. Re-check both when adding a page or a marketing route.

There are two separate site trees sharing one static-file server, and they work
very differently:

- **The marketing site** is served at the domain root (`/`) as real, clean,
  server-resolvable URLs — one static HTML file per path.
- **The portal product** is a single-page app living entirely under `/app`.
  Every "page" below it is client-side div-toggling (`navigateTo(page)` in
  `static/portal.js:638`), not a real route — `/app/anything` all resolve to
  the same `index.html` on the server, and the browser's address bar never
  changes to reflect the page you're on (no `location.hash`, no history API).

---

## Marketing site — real URL paths

Served by `app.py`'s `serve_marketing_root_page` (whitelisted slugs) and
`serve_oracle_ai_site` (the `/marketing/oracle-ai-site/*` prefix form). Built
by `static/marketing/oracle-ai-site/build_site.py`, which writes
`{slug}/index.html` for each page in its live build list.

```
/                           home / hub
├── /implementation/              ─┐
├── /implementation-testing/       │ Solutions (nav group)
├── /release-validation/           │
├── /fdd-generation/              ─┘
├── /case-studies/                ─┐
├── /roi-analysis/                 │ Resources (nav group)
├── /comparison/                  ─┘
├── /approach/                    single nav link
├── /release-advisory/            footer link only
├── /security/                    footer link only
└── /contact/                     footer link only
```

Each of these is also reachable at `/marketing/oracle-ai-site/{slug}/` (the
same file, different mount) — `/{slug}/` is the clean alias, whitelisted in
`app.py`'s `_MARKETING_ROOT_SLUGS`.

**Not part of the live site** (experiment, excluded from `_MARKETING_ROOT_SLUGS`,
built by hand via `build_variant_c.py`, never nav/footer-linked):

```
/marketing/oracle-ai-site/variant-c/
├── /marketing/oracle-ai-site/variant-c/implementation-testing/
├── /marketing/oracle-ai-site/variant-c/release-validation/
└── /marketing/oracle-ai-site/variant-c/fdd-generation/
```

2026-10-13: the `/v2` and `/automation` routes (and their `static/landing.html`,
`static/landing-v2.html`, `static/automation.html` files) were removed — pre-
oracle-ai-site experiments with no live inbound link and a design that had
drifted from the current site, kept around as dead weight after the rebuild.

---

## Portal app — client-side page tree (not real URLs)

Base URL: `/app` and `/app/{anything}` (`app.py`'s `serve_app` — the path
after `/app/` is ignored server-side; it always returns `static/index.html`).
Everything below this line is `navigateTo('{page-id}')` toggling
`<div id="page-{id}">` visibility inside that one HTML file — bookmarking,
back-button, and deep-linking into a specific page/tab do not work today.

```
/app  (all children are JS-toggled divs, no real sub-paths)
├── testgen                 Test Case Generator (default landing page)
├── test-chat                Test Chat
├── impact                   Release Impact Analysis
│   └── impact-detail         (own page div, not a tab of impact)
├── feature-adoption          Feature Adoption (flat — filter chips + drawer, no tabs)
├── config-review             Configuration Review (flat — filter + drawer, no tabs)
├── fdd                       FDD Generator
├── automation                Automation Operations
│   ├── [tab] coverage          "Automation Coverage" (default)
│   ├── [tab] repository         "Test Repository"
│   ├── [tab] comparison         "Release Comparison (26B vs 26C)"
│   └── [tab] impacted           "Failed & Impacted Tests"
│   (separate inline inspector panel, per test: overview / tests / evidence /
│    failures / history / actions / trend)
├── automation-pricing        Automation cost/pricing
├── automation-run-detail     (own page div, reached from automation)
├── platform-intel            Platform / Release Intelligence
├── taxonomy-coverage         Platform / Taxonomy Coverage
├── config                    Config Workbook Reviewer (upload/start)
│   └── config-results          (own page div, not a tab)
├── video                     Video Analyzer
├── nextgen                   (kept in markup, `display:none!important` — disabled)
├── est                       Estimation
├── flow-builder              Flow Builder
├── copilot                   RAG Copilot chat
├── copilot-admin             Copilot Admin
├── kb                        Knowledge Base
├── platform-kg               Platform / Knowledge Graph
├── platform-dash             Platform Dashboard
├── platform-review           Platform Review
├── platform-mesh             Platform / Agent Mesh
├── history                   Job History
├── regression-suite-review   (own page div, reached contextually, not in nav bar)
├── release-cycle             Release Cycle (pilot — gated by `RELEASE_CYCLE_PILOT_PROJECT_IDS`)
└── projects                  Projects workspace — the only page with real internal tabs
    (`pdShowTab(tab)`, `data-pdtab` attr):
    ├── [tab] health            "Health Dashboard" (default)
    ├── [tab] overview          "Overview"
    ├── [tab] testmgmt          "Test Management" (`tmLoad()`)
    ├── [tab] runhistory        "Run History" (`rhLoad()`)
    └── [tab] integrations      "Integrations" (`igLoad()`)
```

`test-mgmt` and `run-history` are not top-level pages any more — `portal.js`
redirects any legacy `navigateTo('test-mgmt')` call into `projects` +
`pdShowTab`, per its own comment.

### Known gap this doc surfaces

The portal has no real client-side routing: no `location.hash`, no History
API, no deep link to a specific page or `projects` tab. Every "page" above is
reached only by clicking inside a live session — there is no traceable URL to
hand someone for "go straight to Release Cycle" or "go straight to the Health
Dashboard tab." If/when deep-linking is added, this file is where the real
path scheme should get documented alongside the change.
