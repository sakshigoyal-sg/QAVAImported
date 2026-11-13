# Local re-verification of VAPT-001 to VAPT-015 (2026-11-10)

> **Internal, local, defensive review only.** No live system, demo or production environment was contacted,
> no credentials were used, and no real data was read. Everything ran in-process against temporary databases
> with synthetic data, or in headless Chromium with all network requests blocked.
> **This does not say anything about the deployed demo or production build.** The static report already
> showed production runs `main`, not `develop`; whether any fix below is deployed remains **unverified**.
>
> No application code was changed. The only edits are this file, a new row and appended "Retest status" text in
> `06-remediation-tracker.csv`. Nothing was committed.

## 1. What was tested, and on what

| Item | Value |
|---|---|
| Code reviewed | branch `feature/automation-studio` at `415a414`, which is identical to `origin/develop` (it contains the VAPT fixes from `67b07b9` plus the Phase 3 Studio work pushed earlier today) |
| Machine | Windows 10, Python 3.11 (the documented production runtime is Python 3.9.6, so results are not a runtime match) |
| Baseline | `02-detailed-vapt-report.md`, `06-remediation-tracker.csv`, and the PoCs under `evidence/static-poc/` |
| Method | (a) the repo's own regression tests; (b) the earlier PoCs re-run (they **assert the vulnerable behaviour**, so a PoC that passes means the flaw is still reproducible, and one that fails needs explaining, not celebrating); (c) the two Chromium XSS PoCs re-run against the current `static/portal.js`; (d) direct code reads |
| Assertions I read myself | AC-01 (VAPT-005), AC-08 (VAPT-004), the KG CSV export (VAPT-015), `_validate_args`, the cost-gate pattern list, the three route-gate reads. For the other PoCs I relied on them as written by the earlier assessment |

## 2. Result per finding

"Fixed locally" means the regression test passes **and** the original PoC no longer reproduces. It does not
mean fixed on any deployed system.

| ID | Finding | Local result | Evidence | Deployed |
|---|---|---|---|---|
| VAPT-001 | Default passwords on seeded accounts | **Fixed locally** | `test_unset_env_never_seeds_committed_default_passwords`, `test_restart_never_reverts_a_changed_password_to_the_default`, `test_production_never_seeds_...`, `test_development_still_seeds_...` pass. Both original PoCs now fail on their "default password verifies" assertion | Unverified |
| VAPT-002 | Copilot / test-chat markdown XSS | **Fixed locally** | 11 renderer tests pass. 4 payloads (original, `javascript:`, quote break, plain-URL-then-link) rendered in headless Chromium under the portal CSP: no `on*` attribute, no script ran, `javascript:` is not a link, quotes become `%22`. The original payload now yields two harmless anchors | Unverified |
| VAPT-003 | KB `priority` XSS | **Fixed locally** | 2 tests pass. Original PoC in Chromium: class is `kb-action-priority kb-priority-x-onmouseover-document-title-XSS-KB-`, title still `before` after hover | Unverified |
| VAPT-004 | Demo accounts hold platform-admin writes | **Partly fixed locally** | Platform keys (`app.py:2905,2919,2935`), prompt writes (`:10388,10414,10432`) and lead export (`:6647`) are `super_admin` only; `test_demo_accounts_cannot_change_platform_keys_prompts_or_export_leads` and `test_platform_wide_routes_require_the_super_admin_role` pass; the demo PoC now gets 403. **Still open to demo accounts (documented product decision, unchanged):** KB approve/reject (`:12226,12246`), KB delete (`:4508`), KG reindex (`:10568`), mesh dispatch (`:12951`), own-project FSCR connections. These were checked by reading the gate, not by calling the routes | Unverified |
| VAPT-005 | Test-chat upload binds any project id | **Still present** | PoC `test_ac01` passes (analyst binds a session to a victim project, the next turn is grounded in the victim's scope) | Unverified |
| VAPT-006 | Unscoped KB test-case helpers | **Still present** | 3 PoCs pass (flow draft, quarantined rows, test-chat). The `/api/intelligence/compare` part was **not re-tested** | Unverified |
| VAPT-007 | Zip-bomb guard missing | **Still present** (route level) | Copilot and batch routes accept the bomb file; decompression was deliberately not executed | Unverified |
| VAPT-008 | Membership role ignored | **Still present** | PoC `test_ac03` (2 tests) passes | Unverified |
| VAPT-009 | Test-data catalogue by `client_name` | **Still present** | PoC `test_ac02` (3 tests) passes | Unverified |
| VAPT-010 | uvicorn binds `0.0.0.0` | **Still present** in code | `app.py:13183` default `0.0.0.0`; `start_server.sh` sets no `HOST`. Actual reachability not tested | Unverified |
| VAPT-011 | Owner self-approves FSCR connection | **Still present** | PoC `test_ac04` (2 tests) passes | n/a (develop-only code) |
| VAPT-012 | `org_admin` platform-global ops | **Still present** | PoC `test_ac06` passes | Unverified |
| VAPT-013 | Viewer creates projects / LLM jobs | **Still present** | PoC `test_ac05` passes | Unverified |
| VAPT-014 | Studio add-member account oracle | **Still present** | PoC `test_ac07` passes | n/a (develop-only code) |
| VAPT-015 | CSV formula injection | **Still present** | Real export route on a temp DB: the CSV cell reaches the file starting with `=`; the `.xlsx` branch of the same route is hardened; `neutralize_text` still passes a digit-led DDE payload unchanged while `csv_safe` neutralises it | Unverified |

Not counted as evidence: `ai/test_poc_ai_injection_sinks.py::test_kg_csv_export_writes_formula_unneutralised`
errors on Windows (see section 4). The injection-folder PoC above covers the same sink and ran.

## 3. Other findings that the re-run touched

All **Still present** unless stated. Tracker rows were updated.

- **VAPT-020 is partly changed, not fixed.** `/api/studio/projects/*/discovery/run` is now inside the cost
  gate, but only because the Phase 3 commit `936c3b8` added it (no regression test for that). Three
  config-platform routes are still outside it: `.../snapshots`, `.../change-requests/*/prepare`,
  `.../connections/*/preflight` (confirmed by running the gate patterns against the paths). The original PoC
  fails here for two non-security reasons (a stale source anchor and a Windows encoding error), so it proves nothing either way.
- Reproduced by PoC: VAPT-016 (lockout, single-token logout), 017, 018, 019, 021, 022, 023, 024, 026, 027,
  030, 031, 033, 034.
- **New: VAPT-042 (Informational).** `core/fscr/session_tools.py:348` decides whether an argument is a path
  by looking for `/`. A backslash path to a `SKILL.md` or the router therefore skips validation. The existing
  test `test_path_arguments_outside_the_workspace_must_be_existing_inputs` **fails on Windows** for this
  reason and passes on POSIX; with forward slashes the check refuses correctly. It matters only if the FSCR host
  runs Windows (production OS is not stated in the repo). It also means the repo's full test gate is not green on Windows as things stand.

## 4. Tests executed

| Run | Result |
|---|---|
| `test_security_review_fixes.py` + `test_portal_output_xss.py` + `test_api_authz_matrix.py` | 91 passed, **1 failed** (VAPT-042, above) |
| PoCs `access/` (16) | 15 reproduce the flaw; 1 no longer does (VAPT-004 keys and leads) |
| PoCs `config/` (15) | 13 reproduce; 2 no longer do (VAPT-001) |
| PoCs `injection/` (5) | 5 reproduce |
| PoCs `ai/` (13) | 9 reproduce; 4 did not, and none of the 4 is a clean fix: 1 is the VAPT-004 key route now using `require_super_admin`; 1 is a stale source anchor; 2 are harness errors on Windows |
| Chromium XSS PoCs | VAPT-003: no script. VAPT-002: 4 payloads, no script |

**Harness limits (INCONCLUSIVE, not PASS):** the AI PoC folder's network block also blocks the loopback
socket Windows asyncio needs, so asyncio tests there error; `test_poc_ai_gate_budget.py` reads `app.py`
with the system code page and fails on Windows unless `PYTHONUTF8=1`; the access PoCs need `tests/` on the
path; the original `extract_md.js` cannot run against the fixed renderer (it needs `safeHref`, `_cpUnesc`,
`escapeHtml`), so I used a scratch copy and left the original evidence file alone. Running the config and
AI folders in one pytest session lets the network block leak into the config tests.

## 5. Remaining risk, highest first

1. **Not deployed.** Fixes for VAPT-001 to 003 and part of 004 exist only on `develop`. Until `develop` is deployed and re-tested there, the production exposure in `00-discovery-and-scope.md` stands.
2. **VAPT-004 remainder** (demo accounts can approve/reject/delete any tenant's KB entries, reindex, dispatch mesh tasks). Needs the product-owner decision already recorded.
3. **Tenant isolation: VAPT-005, 006, 009** (Medium, but the business-critical ones). Three independent ways to reach another tenant's data.
4. **Role enforcement: VAPT-008, 012, 013** and the unauthenticated-by-design lockout abuse (016).
5. **VAPT-007** (zip bomb) and **VAPT-015** (CSV formulas): small, well-understood fixes.

## 6. Proposed changes (not made; awaiting your approval)

| Proposal | Findings | Regression test needed |
|---|---|---|
| `resolve_scope` before `create_chat_session` in `/api/test-chat/upload` | 005 | upload with foreign project id returns 404 and no session row carries it |
| Switch the three KB helpers to `kb_scoped_queries` with the verified project | 006 | same-named rows in two projects never cross; quarantined rows excluded |
| `check_zip_bomb` in `validate_upload` and each Office parser | 007 | every upload route returns 422 for a bomb `.docx` / `.xlsx` |
| `csv_safe` on every CSV cell at both KG export sites | 015 | AST test that each CSV writer in `app.py` / `core` uses it; the PoC as a unit test |
| Gate the 3 config-platform routes; add a test that asserts gated paths | 020 | `_is_llm_route` true for each; the PoC's stale anchor retired |
| Normalise separators in `_validate_args` | 042 | the existing test, run on Windows |
| `effective_permission` (min of account and membership role); viewer 403 on LLM POSTs and project create; drop `MANAGE_INGESTION` from `org_admin` | 008, 013, 012 | matrix tests as listed in the tracker |

Suggested order: 007 and 015 (small and isolated), then 005, 006, 009 (isolation), then 013 and 008 (role model),
then 004's remainder once the decision is made.

## 7. Not done

No live or demo testing. No test of authentication timing, cookies or headers on a running server (no session
cookie exists; the token is in `sessionStorage`). No dependency or secret scans were repeated. Runner-token expiry
(VAPT-032) and the other Low/Informational items without a PoC were not re-tested. Findings VAPT-016 to 041 were re-run only where an
existing PoC covers them.
