# Oracle AI World 2026 event booth: 26D Release Impact page

Built 2026-10-25 for InfoBeans' Oracle AI World booth (Oct 25–28, 2026). A public,
no-login webpage opened via QR code: visitor picks industry → Fusion pillars →
modules → leaves contact details → sees which real Oracle 26D changes matter to
them. Separate from the internal, login-only Release Explorer (see CLAUDE.md's
"Release Explorer" section) — this page is customer-facing and never shows
InfoBeans-internal data (test library, internal analysis, internal classification
codes).

## Pieces

1. **Frontend** — `static/marketing/oracle-ai-site/event-26d-impact/` (`index.html`,
   `app.js`, `event.css`, `privacy.html`). Vanilla JS, no framework, no build step,
   matching the rest of the marketing site. Served publicly at `/event-26d-impact/`
   via the existing `serve_oracle_ai_site`/`serve_marketing_root_page` static-serving
   path in `app.py` (added to `_MARKETING_ROOT_SLUGS`), plus a new
   `serve_event_26d_impact_assets` route so the page's own relative asset paths
   (`app.js`, `event.css`, `privacy.html`) resolve at any depth.
2. **Verified 26D catalogue** — `scripts/export_26d_event_catalogue.py` reads the
   already-verified internal Release Explorer dataset
   (`data/release_explorer/26D/changes.json` + `detail-*.json`) and writes
   `data/event_catalogue/26D/catalogue.json`, a public-safe, slimmed dataset.
   Re-run this script any time the internal register changes, or once CX/EPM
   readiness docs are ingested (see "Known gaps" below) — the page code never
   needs to change for that, it just starts seeing more pillars/rows.
3. **Personalisation data** — `data/event_catalogue/26D/industry_relevance_map.json`,
   a hand-authored, structured lookup of InfoBeans' own relevance notes per
   curated module group per industry. Edit this file directly to add or change
   wording; no code change needed. Every note is clearly captioned on the page
   as "InfoBeans' view, not Oracle's."
4. **Read-only backend module** — `core/event_catalogue.py`, mirrors
   `core/release_explorer.py`'s shape (tiny, read-only, mtime-cached JSON loads)
   but points at `data/event_catalogue/` and has no auth concept at all — the
   public/internal boundary is which file exists on disk, not a runtime filter.
5. **Public routes** — `app.py`, in the "Event booth" block right before
   `copilot_project_jobs`:
   - `GET /api/event/26d-impact/catalogue`
   - `GET /api/event/26d-impact/industry-relevance`
   - `POST /api/event/26d-impact/leads` (public, rate-limited, deduped)
   - `GET /api/event/26d-impact/leads/export` (privileged login required, CSV)
6. **Lead storage** — `core/database.py`'s `event_leads` table (SYSTEM domain,
   append-only, same no-cross-domain-FK precedent as `project_release_cycles`).
   CRUD: `create_event_lead`, `find_recent_duplicate_lead`, `get_event_leads`.
   Every successful submission also gets an `AuditEvent.EVENT_LEAD_CAPTURED`
   row (`core/audit.py`).
7. **CRM plugin stub** — `plugins/crm/__init__.py`, registered in
   `plugins/registry.py::load_builtin_plugins()` but inert (returns
   `{"success": false}`) until configured. See "Activating a real CRM" below.

## Step 5 (results) dashboard (2026-10-25)

The results step uses the full page width to show, in order: the 4 headline
stats (relevant changes / AI-agent related / Redwood / opt-ins closing in
26D), a 3-tile breakdown by **InfoBeans priority** (High/Medium/Low), then
three chart cards — "Impact by module" (a stacked bar per curated module,
colored by InfoBeans priority), "Enablement action (Oracle)" and "Oracle's
scale of impact" (donut charts built directly from Oracle's own
`oracle_enablement`/`oracle_impact` fields, no new data) — and finally the
per-change cards, as before. Every chart row/segment is clickable and drills
into a filtered card list (`state.resultsFilter` in `app.js`), with a "Clear
filter" control to return to the grouped view.

**InfoBeans priority** (`prioritize()` in `app.js`) is a disclosed, rule-based
label, not an Oracle rating — computed only from fields Oracle itself
publishes (impact scale, enablement action, the agentic flag, and whether an
opt-in is closing with 26D). The UI always captions it as InfoBeans'
assessment. No new field was added to the catalogue; this is purely a
client-side derivation for display.

## Welcome and closing steps (2026-10-26)

The wizard is now Welcome (step 0, no progress bar, renders before the catalogue
loads) -> steps 1-5 as before -> **step 6 "How InfoBeans can help"**, reached from a
button at the end of results and only after a successful lead submit (otherwise it
redirects to step 4). Step 6 is built from `computeResults()` (shared with step 5): a
"Based on your selections" summary (pillar narrative lines appear only for pillars
with displayed rows), a five-stage process strip with the visitor's real counts, four
value cards, an adjustable time-saving estimate, and a CTA to
`https://infobeans.ai/qava-for-oracle/` (a product page, no booking is implied).

**The estimate is illustrative, not measured.** Inputs (minutes to triage a change,
hours to assess each high/medium change, regression hours, optional hourly rate) start
at unsourced placeholder values (15 min, 1.5 h, 40 h) that the visitor edits. The
"with QAVA" figure applies the marketing site's published 70% (faster release impact
review) and 70% (less testing effort). Nothing is saved or sent; the method is stated on
the page. **Before the event, InfoBeans should confirm the placeholder defaults are
acceptable to publish.** The consent checkbox was kept: the privacy notice is still a
placeholder pending legal review.

## What's public vs. internal, and why

The export script keeps only Oracle's own published content plus a disclosed
InfoBeans curation layer:

| Kept (public) | Dropped (internal-only) |
|---|---|
| Name, pillar, module, Oracle's own summary/classification, Oracle doc link | `tc` — matched test cases (reveals our internal test library) |
| Opt-in/expiry, geo/tax signals, AI/agentic/Redwood flags | `an` — internal analysis/analyst notes |
| Advisory PDF facts: affected objects, impacted business processes, regions | `ci`/`ca`/`tp` — InfoBeans' internal classification codes |
| Oracle's own "Recommended Actions" text (from Oracle's readiness doc, not ours) | — |

Also dropped: changes tagged only "Industries" (Oracle's vertical solutions —
Public Sector, Higher Ed, Communications, Utilities — not one of this page's
offered pillars and not the same thing as the visitor's own business industry),
and the 2 "not yet classified" rows whose Oracle write-up is completely empty.

**A data-quality fix made during the build:** 35 register rows carried a bare
filename instead of a full `docs.oracle.com` URL (e.g.
`26D-hr-wn-f49980.htm#hure-26d-f49980`). 19 could be reconstructed from a
sibling row sharing the same product area and directory; the other 35 (all
"Talent Management") had no resolvable sibling anywhere in the dataset and are
excluded from this public catalogue — "each release item must have a traceable
source" is enforced literally, not guessed.

Current count: **652 verified, traceable changes** across ERP, SCM, HCM, and a
synthesized cross-cutting "Platform, AI Agents and Redwood" pillar (any change
flagged agentic/Redwood, or product-area "AI Agent Studio", security- or
reporting-related — InfoBeans' own grouping for a scannable UI, not an Oracle
pillar, disclosed as such in the export script's own `source` field).

## Known gaps (shown honestly on the page, not hidden)

- **CX and EPM have zero verified 26D content.** Their readiness docs were
  never ingested into this project. They still appear in Step 2's pillar
  picker (per the request), but Step 5 shows an explicit "not yet verified"
  message instead of fabricated results if either is selected. To close this
  gap: get InfoBeans the CX and EPM 26D readiness documents (same kind of
  source as `Oracle_26D_Release_Notes/` already used for the other four
  pillars), ingest them the same way (a new `scripts/export_26d_*` pass per
  pillar, or extend the existing one), then re-run
  `scripts/export_26d_event_catalogue.py`.
- **EPM's monthly update cadence is a separate question from 26D.** Even once
  EPM content exists, it should be checked against EPM's own monthly release
  naming convention rather than folded into "26D" — not addressed in this
  pass since there is no EPM data yet either way.
- **The module picker (`MODULE_MAP` in the export script) is now 1:1 with
  Oracle's real product areas** (changed 2026-10-26, in response to "ensure
  every module show up in list" — it previously collapsed most real modules
  into ~6-7 curated buckets per pillar). Every real `a` (product area) value
  present in 26D gets its own entry; the only InfoBeans judgment call left is
  the two HCM Data Loader/Extracts buckets, which are the finer `m` (module)
  field pulled out from the single, too-coarse "HCM Common" product area —
  those 4 rows are intentionally double-tagged (both "HCM Common" and their
  own bucket). An "Other `<pillar>` changes" catch-all still exists as a
  defensive fallback for a genuinely new product area in a future release,
  but is empty today (verified: 0 rows land in it for 26D). ERP has 17
  modules, SCM 32, HCM 37 — a visitor selecting several pillars can see a
  long Step 3 picker; this was a deliberate trade (completeness over
  brevity), confirmed with the repo owner.
- **No screenshots on the results page** (text + Oracle doc link only) — kept
  out of this pass to ship fast; the images already exist
  (`data/release_explorer/26D/images/`) and a public image route could be
  added later mirroring `GET /api/release-explorer/{release}/changes/{id}/images/{name}`
  minus its `Depends(get_current_user)`.

## Lead capture: what's real today, what isn't

- Leads are **really stored** in `event_leads` (SQLite, SYSTEM domain) the
  moment a visitor submits — verified live: a real submission through the
  browser landed a real row in `data/portal.db`, visible via
  `sqlite3 data/portal.db "select * from event_leads"`.
- Server-side validation (Pydantic `EventLeadRequest` in `app.py`): required
  fields, email format, consent must be `true`, and every `industries`/
  `pillars`/`modules` value is checked against the same controlled vocabulary
  the frontend offers (`_EVENT_INDUSTRIES`/`_EVENT_PILLARS`/`_EVENT_MODULES`
  in `app.py` — kept in sync by hand with `app.js`'s copy; both are small,
  fixed, event-specific reference data, not meant to change during the event).
- Spam/duplicate protection: a small per-IP counter (5 submissions/minute,
  separate from the LLM-cost `cost_and_rate_gate` middleware, which doesn't
  apply here) and a 2-minute dedup window keyed on work email, so an
  accidental double-tap of the submit button doesn't create two rows.
- **No CRM is connected.** `plugins/crm/__init__.py` is a real, registered
  plugin that always returns `{"success": false, "error": "..."}` — it is
  never called by the lead-capture route today, by design. The only way to
  get leads out today is `GET /api/event/26d-impact/leads/export` (requires a
  privileged login), which returns a CSV for manual import into whatever CRM
  InfoBeans uses.

### Activating a real CRM (not done — needs InfoBeans to supply these)

1. Decide which CRM (Salesforce / HubSpot / Zoho / other).
2. Get an API base URL and an API key/token scoped to lead/contact creation
   only, and set `CRM_BASE_URL` / `CRM_API_KEY` in `.env` (never commit these,
   never hardcode them in `plugins/crm/__init__.py`).
3. Implement `CRMPlugin._push()` against that CRM's real API, running
   `self.base_url` through `core/url_safety.py::validate_outbound_url` first
   (the same SSRF guard every other outbound plugin call goes through).
4. Call `plugin_registry.get("crm").execute(Capability.SYNC_LEAD, lead_dict)`
   from `event_lead_capture()` in `app.py` once step 3 is real — intentionally
   not wired today since there is nothing to push to yet.

## Privacy notice

`static/marketing/oracle-ai-site/event-26d-impact/privacy.html` is a short,
honest, **clearly placeholder** draft (says so on the page itself), linked from
the Step 4 consent checkbox. No privacy policy exists anywhere else in this
repo or on the marketing site today (checked, including the site's own
sitemap). Before the event opens, either replace this page's text with
InfoBeans Legal's approved wording, or point the consent link at an existing
approved InfoBeans privacy policy URL instead.

## Hosting

Same server as the rest of the portal/marketing site (`app.py`) — no separate
deployment. The QR code at the booth should point at wherever this server is
reachable from the booth's network (this project has no visibility into that
network — confirm the actual reachable URL before printing the QR code).

## Tests

`tests/test_event_catalogue.py` — export script's field-stripping, `oi`/`oe`
normalization, CX/EPM absence, and `core/event_catalogue.py`'s read functions.
`tests/test_event_leads.py` — validation, successful insert + audit log,
duplicate dedup, rate limiting, and the privileged CSV export — isolated
temp-DB pattern throughout (never touches the real `data/portal.db`).

## Regenerating the catalogue

```bash
python3 scripts/export_26d_event_catalogue.py
```

Rewrites `data/event_catalogue/26D/catalogue.json` from scratch from whatever
is currently in `data/release_explorer/26D/`. Safe to re-run any time; it
never touches `industry_relevance_map.json`, which is hand-maintained.
