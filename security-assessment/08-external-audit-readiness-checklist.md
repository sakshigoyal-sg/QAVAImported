# External VAPT Readiness Checklist

> **Internal pre-assessment only — not a CERT-In audit.** 2026-11-10, after Stage B (static).

## Provisional verdict: **NOT READY**

Reasons:

1. **Four High findings are open** (VAPT-001 to VAPT-004), including two stored XSS sinks that lead to
   session takeover and demo accounts that can replace platform LLM keys.
2. **Production configuration is unknown.** Whether production sets `ENV=production` and the seeded-account
   password variables decides whether VAPT-001 is a live super_admin takeover. Live `main` has no `ENV`
   gate on seeding at all.
3. **The live site runs `main`, not `develop`.** Fixes on `develop` (tenant scoping, request guard, per-IP
   login limit, DNS pinning, docs-off in production) are not deployed; the external team will test what is
   live.
4. **No dynamic testing has been done** — not against staging, not against live.
5. **RBAC has not been validated at runtime.** The role matrix (`04-role-access-control-matrix.md`) is from
   code only.
6. **No server or infrastructure review** — inventory pending.
7. **The known High/Medium items from discovery remain open** (SEC-043/044/045, PRE-001, PRE-002).

This verdict will only be revisited after the items marked "Required" below are done and retested.

## Checklist

Legend: **Done** / **Partial** / **Not done** / **Unknown**.

### A. Scope, authorisation and environment

| # | Item | Required? | Current state |
|---|---|---|---|
| A1 | Written authorisation naming targets and whether production may be tested | Required | Not done |
| A2 | Decide which commit the external team will test, and deploy it before the test | Required | Not done — live is `main` `34174cea` |
| A3 | Staging environment running that commit with production-like configuration | Required | Not done |
| A4 | Test accounts: one per role (5) in two projects, plus a non-member; synthetic data only | Required | Not done |
| A5 | Server inventory (hosts, IPs, OS) for the server part of the proposal | Required | Not done |
| A6 | Testing window, rate limits, backup confirmation, emergency contact | Required | Not done |
| A7 | Confirm whether `fusion_test_studio` (port 8090) is in scope / deployed | Required | Unknown |

### B. Fix before the external test (open High and key Medium findings)

| # | Item | Required? | Current state |
|---|---|---|---|
| B1 | VAPT-001: seeding fails closed; no default passwords; production sets `ENV=production` and all `*_PASSWORD` variables | Required | Not done; production state unknown |
| B2 | VAPT-002, VAPT-003: fix both XSS sinks; add DOM-level regression tests | Required | Not done |
| B3 | VAPT-004: `require_super_admin()` on platform keys, prompts, lead export, KB curation, KG reindex, mesh, FSCR connections | Required | Not done |
| B4 | SEC-044 + VAPT-005: re-check chat-session project on every turn and at upload | Required | Not done |
| B5 | SEC-045 and its variants | Required | Not done (needs product decision) |
| B6 | VAPT-006: replace unscoped KB helpers | Required | Not done |
| B7 | VAPT-009, VAPT-013, VAPT-012, VAPT-008: role and tenancy enforcement gaps | Required | Not done |
| B8 | VAPT-007, VAPT-025: upload resource limits | Strongly recommended | Not done |
| B9 | VAPT-015: CSV formula neutralisation | Strongly recommended | Not done |
| B10 | VAPT-016: lockout back-off and session revocation | Strongly recommended | Not done |
| B11 | VAPT-027: security-event logging (CERT-In expects it) | Strongly recommended | Not done |
| B12 | Remaining Medium findings (VAPT-010, 011, 014, 017–024, 026, 028) | Recommended; record a dated decision for each one not fixed | Not done |
| B13 | Low and Informational findings | Optional; record risk acceptance | Not done |

### C. Production configuration

| # | Item | Required? | Current state |
|---|---|---|---|
| C1 | `ENV=production` set | Required | Unknown |
| C2 | Seeded-account passwords set to unique strong values (or accounts not provisioned) | Required | Unknown |
| C3 | Production user table checked for default/leaked passwords (PRE-009) | Required | Not done |
| C4 | `HOST=127.0.0.1`; :8000 closed externally | Required | Unknown |
| C5 | API docs off in production (PRE-001) | Required | Not done on live |
| C6 | `/auth/save-key` removed from live (PRE-002) | Required | Not done on live |
| C7 | `ALLOWED_ORIGINS`, `FORWARDED_ALLOW_IPS`, `STUDIO_ALLOW_LOOPBACK_HTTP` reviewed | Required | Unknown |
| C8 | `claude_code` provider not used in production (VAPT-022) | Required | Unknown |
| C9 | Postgres default password rotated (SEC-003) | Required | Not done (owner chose not to rotate; revisit) |
| C10 | Git history purge of the revoked key executed, or accepted with reasoning | Recommended | Prepared, not executed |

### D. Testing still to perform internally

| # | Item | Required? | Current state |
|---|---|---|---|
| D1 | Static review (code, SAST, dependencies, secrets) | Required | **Done (Stage B, this draft)** — semgrep coverage gap on `app.py` noted |
| D2 | Dynamic testing against staging (WSTG categories in `03-security-test-coverage.csv`) | Required | Not done |
| D3 | Runtime RBAC matrix: every "Gap" row and a sample of "No" rows over HTTP | Required | Not done |
| D4 | AI tests with real providers in staging (prompt injection end to end, XSS via model output) | Required | Not done (sinks proven with fake models only) |
| D5 | Server review: ports, OS, SSH, CIS, Caddy, TLS | Required | Not done |
| D6 | Retest of every fixed finding (Stage F) | Required | Not done |

### E. Runtime and dependencies

| # | Item | Required? | Current state |
|---|---|---|---|
| E1 | Supported Python runtime (VAPT-028) | Strongly recommended (EOL runtime will be reported) | Not done; 3.13 resolve succeeds, runtime untested |
| E2 | Interim `urllib3` bump | Recommended | Not done |
| E3 | Remove stale SEC-111 `xfail` marker | Housekeeping | Not done |

### F. Documentation the external team will ask for

| # | Item | Required? | Current state |
|---|---|---|---|
| F1 | Architecture and data-flow description | Required | Partial (00-discovery §1; CLAUDE.md) |
| F2 | Route inventory | Required | Done (`evidence/route-inventory-develop.csv`, develop only) |
| F3 | Role definitions and intended permissions | Required | Partial (04 matrix "Expected" column; needs product sign-off) |
| F4 | Known-issues register with risk acceptances | Required | Partial (`06-remediation-tracker.csv`, no owners or decisions yet) |
| F5 | Third-party LLM provider data policy | Required for AI scope | Not done (open decision) |
| F6 | Privacy notice for the event booth | Recommended | Placeholder pending legal review |
| F7 | Correct CLAUDE.md statements contradicted by findings (CSV sinks use `neutralize_text`; retrieved text fenced everywhere; platform keys super_admin only) | Recommended | Not done |
