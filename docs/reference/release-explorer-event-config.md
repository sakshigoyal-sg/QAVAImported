<!-- Moved verbatim from CLAUDE.md on 2026-12-01 (context diet). Paths in this file are repo-root-relative. -->


## Release Explorer (2026-10-25)

Portal page `static/pages/release-explorer.js` (sidebar: Release Intelligence → Release Explorer): every Oracle
**26D** change by pillar and module, a full page per change, Overview / All changes / Opt-in / AI / Testing /
Geographic / Tax views. Login-only; 26D only for now. Not on the public marketing site on purpose: it embeds
Oracle's own screenshots, which are served behind login and shown from blob URLs (`_apiFetch`, never a token in a URL).

- **Data** is built offline into `data/release_explorer/26D/` (not hand-edited): `scripts/export_26d_explorer_data.py`
  (list rows from the external `change_register.json`) → `scripts/consolidate_drive_advisory.py <pass1> [<pass2>]`
  (Drive advisory PDFs → `advisory_fields.json` / `advisory_extra.json`, joined on the feature id inside the doc URL) →
  `scripts/build_26d_feature_details.py` (full Oracle text, screenshots as webp, matched tests, geo/tax, analysis; merges
  advisory fields, adds `advisory_extra` features as **not yet classified** rows, `nc: true`). Run in that order; the export
  rewrites `changes.json` from scratch.
- **Counts:** 643 register changes + 83 features Oracle's advisory pages carry that the local notes lacked (mostly Warehouse
  Management; 18 are older opt-ins). 19 opt-ins end with 26D (`ox`). SCM is 325 after a 2026-10-25 fix (see below).
- **Pillar cross-listing fix (2026-10-25):** the external register files every Procurement/Sourcing/Supplier change under
  ERP only (its `pillar`/`pillars_listed_in` columns), but Oracle's own readiness-doc URL puts them under
  `readiness/scm/` — Oracle treats Procurement as part of its SCM readiness bundle. `export_26d_explorer_data.py::row()`
  now cross-lists a change as SCM too (keeping ERP, not overriding the register) whenever its `oracle_reference` URL
  matches `readiness/scm/` and SCM isn't already listed — 57 changes affected, SCM membership 268 → 325. Found by
  comparing against Opkey's own 26D SCM advisory, which claims 305 (a number that itself doesn't reconcile with its own
  per-module breakdown, which sums to 334 — a known Opkey inconsistency, not ours).
- **Matched tests** are an embedding shortlist from `knowledge_base/test_generation` reranked by a cross-encoder: 78 of 643
  match, 32 strongly, each shown with its real `tc_id` from the generated library (not from an Oracle test pack — these
  are our own cases, seeded in part from Oracle's standard business-process taxonomy). No match is shown as a coverage
  gap, never forced.
- **Geographic / Tax** are read from Oracle's wording (country and tax terms in title, module, summary), not an Oracle
  field. Stated on the page.
- **Known limits:** two Drive PDFs (77 MB and 99 MB) would not read, Oracle's own local text covers them; the 83 added
  features have no type/priority/test classification yet; images are 47 MB under `data/` (check before committing);
  a change has its own address `/app/release-explorer/<view>/<change id>` (2026-11-29).
- Tests: `tests/test_release_explorer.py`.

## Oracle AI World event booth: 26D Release Impact page (2026-10-25)

Public, **no-login** webpage for InfoBeans' Oracle AI World booth, opened via QR code: visitor picks industry →
Fusion pillars → modules → leaves contact details → sees which real Oracle 26D changes matter to them. Separate
from the Release Explorer above on purpose — this page never shows internal data (test library, internal
analysis, internal classification codes). Full design: [`docs/architecture/event-26d-impact.md`](docs/architecture/event-26d-impact.md).

- **Frontend:** `static/marketing/oracle-ai-site/event-26d-impact/` (plain JS, no framework), served at
  `/event-26d-impact/`.
- **Data:** `scripts/export_26d_event_catalogue.py` builds `data/event_catalogue/26D/catalogue.json` from the
  already-verified `data/release_explorer/26D/` dataset, stripping every internal-only field and excluding
  changes with no traceable Oracle doc link. `core/event_catalogue.py` is the public, auth-agnostic reader
  (mirrors `core/release_explorer.py`'s shape). 652 verified changes across ERP/SCM/HCM and a synthesized
  cross-cutting "Platform, AI Agents and Redwood" pillar.
- **Known gap:** CX and EPM have zero verified 26D content (never ingested) — shown honestly on the page, not
  fabricated.
- **Idle timeout (VAPT-038, 2026-11-13):** on a shared kiosk a visitor can walk away with a typed-but-unsent
  work email in `sessionStorage`; after 3 minutes with no click/input/keydown/touch/scroll/visibility-change,
  `app.js`'s idle handler clears the journey and returns to step 0. Contact fields are also cleared from memory
  and storage immediately after a successful lead submit, not just left for the next visitor to overwrite.
- **Fonts (PRIV-020, 2026-11-13):** every page under `static/marketing/` (including this one) self-hosts Lexend
  and IBM Plex Mono from `static/marketing/oracle-ai-site/assets/fonts/` instead of loading
  `fonts.googleapis.com`/`fonts.gstatic.com` — a public page never sends a visitor's IP to Google. Licences
  (SIL OFL 1.1) are alongside the `.woff2` files. `core/security_headers.py`'s CSP still allow-lists the Google
  font hosts in `style-src`/`font-src` — harmless now that nothing loads them, but worth tightening separately.
- **Leads:** real backend storage (`core/database.py`'s `event_leads` table, SYSTEM domain, append-only), no
  CRM connected yet (`plugins/crm/__init__.py` is a registered but inert stub — see the doc above for exactly
  what's needed to activate one). `GET /api/event/26d-impact/leads/export` (privileged-only) gives a CSV today.
- **Privacy notice:** `static/marketing/oracle-ai-site/event-26d-impact/privacy.html` is a placeholder pending
  legal review — no privacy policy exists elsewhere in this repo to link to instead.
- Tests: `tests/test_event_catalogue.py`, `tests/test_event_leads.py`.

## Configuration execution platform (2026-11-01)

Customer FDD/TDD/KDD → requirements with provenance → planning assistant → two approvals → one
Oracle FSCR change in a DEV/TEST pod → Fusion readback → tests, integration readiness and a readiness
report. Full design, safety model and what is verified: [`docs/architecture/config-execution.md`](docs/architecture/config-execution.md).
ADRs 086–089.

- **FSCR only through its router.** `vendor/fscr/` (gitignored, pinned commit, `scripts/setup_fscr.py`,
  own Python 3.10+ `.fscr-venv`). Every Fusion action runs in `core/fscr/session.py`, entered at
  `router/implementation-router/SKILL.md`; `core/fscr/session_tools.py` is the enforcement boundary.
  Never call an FSCR pillar script directly; bump the pin only after `scripts/check_fscr_upgrade.py`.
- **Executable in this phase:** HCM Departments CREATE only (`core/fscr/registry.EXECUTABLE_OPERATIONS`).
  Procurement approval rules are MANUAL (FSCR advises against automating approval management).
- **Two approvals**, payload-bound, expiring; no self-approval; no retried writes; OUTCOME_UNKNOWN and
  reconciliation; success only from readback; readback PASS is never process proof
  (`core/verification_status.py`).
- **Pilot connections:** admin-only Setup page, FSCR PKCE login on the server host, per-environment
  token HOME under `data/fscr_tokens/` (gitignored). Not a hosted multi-customer model yet.
- **Not verified against a real pod yet** — every pod-dependent step reports NOT VERIFIED until one is
  connected. Tests: `tests/test_fscr_session_tools.py`, `test_fscr_session.py`, `test_design_extraction.py`,
  `test_config_change.py`, `test_config_platform_api.py`. Extraction eval: `scripts/run_design_extraction_eval.py`.
