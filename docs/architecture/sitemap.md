# Sitemap

> **Portal pages and sections:** [`navigation/11-sitemap.md`](navigation/11-sitemap.md) is the current, generated sitemap of
> every portal page, its section and its address. This file keeps the marketing site and the history below.

> Where every page actually lives — real server URLs vs. client-side-only state.
> Verified against `app.py`'s route mounts and `static/portal.js`'s navigation code
> on 2026-10-08. Re-check both when adding a page or a marketing route.

There are two separate site trees sharing one static-file server, and they work
very differently:

- **The marketing site** is served at the domain root (`/`) as real, clean,
  server-resolvable URLs — one static HTML file per path.
- **The portal product** is a single-page app living entirely under `/app`.
  Every "page" below it is client-side div-toggling (`navigateTo(page)` in
  `static/portal.js`) — the server still only ever returns `static/index.html`
  for any `/app/*` path (`app.py`'s `serve_app`) — but the app itself now
  maintains a real, deep-linkable URL on top of that via the History API
  (`_syncUrl`/`_routeFromPath`/`_applyRoute`, `static/portal.js:708-787`,
  added after this doc's 2026-10-08 verification pass; see the Real URL
  scheme section below). A bookmarked or shared `/app/...` link now restores
  the exact page/tab/project it names on load.

---

## Marketing site — real URL paths

Served by `app.py`'s `serve_marketing_root_page` (whitelisted slugs) and
`serve_oracle_ai_site` (the `/marketing/oracle-ai-site/*` prefix form). Built
by `static/marketing/oracle-ai-site/build_site.py`, which writes
`{slug}/index.html` for each page in its live build list.

```
/                           home / hub
├── /implementation/              ─┐
├── /fusion-testing/       │ Solutions (nav group; /implementation-testing/ redirects here)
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

### Real URL scheme (added since the 2026-10-08 pass, now current)

Every page above is reachable by a real, bookmarkable `/app/...` URL —
`history.pushState`/`popstate`, no server round-trip. The page id itself never
changed (`_currentPage`, `data-page`, `page-{id}` DOM ids are untouched
internally); a translation layer in `static/portal.js` (`_PAGE_URL_SEGMENT` /
`_urlSegmentToPage`, :682-700) maps id → URL segment in both directions, and
spells every segment out in full — no abbreviations (`config` → the URL
segment `configuration-workbook`, `kb` → `knowledge-base`, etc.) per the
standing no-URL-shortforms rule.

```
/app/{page}                                   most pages (bare id or its spelled-out segment)
/app/automation/{tab}                         coverage | repository | comparison | impacted
/app/projects/{id}/{tab}                      health | overview | test-management | run-history | integrations
```

- `GET /app` with no extra path lands on the account's normal default page
  (feature-scoped accounts land on their first allowed page; see
  `_applyFeatureScope`) — this one case intentionally does **not** force a
  specific page, so a bare bookmark still respects whatever the account's
  current default is.
- A deep link into a page outside a scoped/demo account's `allowed_features`
  silently falls back to that account's own default rather than granting
  access or breaking the layout (`_applyRoute`, :739-740).
- `_routeFromPath`/`_applyRoute` run both on initial login (restoring the URL
  the tab loaded with) and on `popstate` (the browser's own Back/Forward),
  so the address bar and the visible page never drift apart.
