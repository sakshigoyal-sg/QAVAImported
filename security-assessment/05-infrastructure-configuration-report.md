# Infrastructure and Configuration Report — PARTIAL

> **Internal pre-assessment only — not a CERT-In audit.** 2026-11-10.
>
> **PARTIAL.** This report covers only what can be learned about configuration from the repository
> (`develop` `d27cd210`, with read-only comparison to live `main` `34174cea`) and from the passive
> observations already recorded in `00-discovery-and-scope.md`. **No server has been inventoried,
> accessed, scanned or reviewed.** Stage D (servers) is blocked on the server inventory and authorisation.

## 1. Configuration as shown by static review

### 1.1 The single `ENV` switch

Most production protections on `develop` are opt-in through one variable, `ENV=production`. The default
is `development`. If production does not set it:

| Protection | With `ENV=production` | Without it (default) | Finding |
|---|---|---|---|
| Seeded account passwords | Account not provisioned unless its `*_PASSWORD` is set | Committed default used and **re-applied at every start** | VAPT-001 |
| JWT secret | Boot fails if `PORTAL_JWT_SECRET` missing | Ephemeral random secret (sessions die at restart) | VAPT-001 |
| Fernet key | Boot fails if missing | Auto-generated file | VAPT-001 |
| API docs (`/api/docs`, `/api/redoc`, `/openapi.json`) | Off unless `ENABLE_API_DOCS=true` | On | PRE-001 |
| Log format | JSON (CR/LF escaped) | Plain text, CR/LF not escaped | VAPT-024 |

On **live `main`**, seeding has no `ENV` gate at all and API docs are always on (observed live, PRE-001).

`.env.example` does not list `ENV`, `PORTAL_JWT_SECRET`, `PORTAL_FERNET_KEY`, `HOST` or any
`*_PASSWORD` variable, and `start_server.sh:24` starts `python3 app.py` without setting `ENV` or `HOST`.

### 1.2 Network binding and proxy

| Item | Observed in code | Finding / note |
|---|---|---|
| uvicorn bind | `HOST` default `0.0.0.0` (`app.py:13180`; same on main) | VAPT-010 — exposure of :8000 unknown |
| TLS | None in the app (expected: Caddy terminates TLS) | SEC-011; Caddy config not in repo |
| Proxy headers | uvicorn 0.39 trusts `X-Forwarded-For` only from 127.0.0.1 by default; login and booth limits key on `request.client.host` | If Caddy is not on loopback, all users may share one IP for rate limits; SEC-119 (`FORWARDED_ALLOW_IPS`) |
| Event booth client IP | `core/event_catalogue.py::client_ip` ignores XFF unless `EVENT_TRUSTED_PROXIES` is set | Sound |
| Process model | Single uvicorn process, watchdog restart (`start_server.sh`) | In-memory rate-limit dicts are per process; zip bomb / buffering findings (VAPT-007, VAPT-025) can take the single process down |

### 1.3 HTTP security headers

| Header | Observed | Note |
|---|---|---|
| HSTS | 1 year, includeSubDomains (live, passive); sent only over HTTPS (`app.py:2552`) | Sound |
| X-Frame-Options / frame-ancestors | `DENY` / `'none'` except exact video-bundle paths | Sound (SEC-111 fixed on develop only) |
| CSP | `script-src 'self' 'unsafe-inline'` app-wide | SEC-112 (known tradeoff); amplifies VAPT-002/003 |
| Headers on 401/413/429/500 from outer middleware | Missing CSP/XFO/Referrer-Policy | VAPT-033 |
| `server: uvicorn`, `via: Caddy` | Disclosed live | PRE-003 / SEC-117 |
| CORS | Explicit origin list (default localhost), `allow_credentials=True` | VAPT-037; production should set `ALLOWED_ORIGINS` |

### 1.4 Information exposure

| Item | Observed | Finding |
|---|---|---|
| `/health` (anonymous) | Provider list, formats, stale version | VAPT-017 (live) |
| API schema | Public on live; off on develop only with `ENV=production` | PRE-001 |
| Static tree | Marketing build scripts (`*.py`) and sample data served anonymously | VAPT-018 |
| `/.git/HEAD`, `/.env` | 404 on live (passive) | Sound for the paths tried |

### 1.5 Runtime and dependencies

| Item | Observed | Finding |
|---|---|---|
| Python | 3.9.6, end-of-life since October 2025 | VAPT-028 |
| pip-audit | 101 vulnerabilities in 18 packages; 97 need Python ≥ 3.10 | VAPT-028 |
| npm audit | 0 | — |
| Dry-run resolve on Python 3.13.1 | Resolves (137 packages); runtime untested | — |

### 1.6 Secrets and data at rest (code view only)

| Item | Observed | Note |
|---|---|---|
| Fernet key | Env first, else `data/.fernet_key` written 0600; fatal in production if missing | Sound in code; file permissions on the server not verified |
| Postgres password | Committed default and code fallback | SEC-003 (open) |
| Revoked Anthropic key in git history | Revoked; history purge prepared, not executed | SEC-001 |
| LLM traces | `logs/diagnostics/*.json` keep prompt/response previews, no retention sweep | VAPT-019 |
| Logs | Plain text in non-production mode; denials not logged | VAPT-024, VAPT-027 |

### 1.7 Recommended production settings (from static review)

| Variable | Value | Why |
|---|---|---|
| `ENV` | `production` | Section 1.1 |
| `PORTAL_JWT_SECRET` | 32+ random bytes | Stable, secret signing key |
| `PORTAL_FERNET_KEY` (or 0600 key file, backed up) | Fernet key | Encrypted platform keys / webhooks |
| `SUPERADMIN_PASSWORD`, `ORACLEADMIN_PASSWORD`, `DEMO1_PASSWORD`, `DEMO2_PASSWORD` | Unique strong values, or unset with `ENV=production` | VAPT-001 |
| `HOST` | `127.0.0.1` | VAPT-010 |
| `ALLOWED_ORIGINS` | the production origin only | VAPT-037 |
| `ENABLE_API_DOCS` | unset / `false` | PRE-001 |
| `FORWARDED_ALLOW_IPS` | Caddy's address only, never `*` | SEC-119 |
| `STUDIO_ALLOW_LOOPBACK_HTTP` | `false` | VAPT-026 |
| `LOG_LEVEL` | `INFO` | Avoid debug payload logging |
| `POSTGRES_PASSWORD` | non-default | SEC-003 |

## 2. NOT TESTED (servers and infrastructure)

None of the following has been performed. Each is blocked on the items in Section 3.

| Area | Status | Reason |
|---|---|---|
| Server inventory (count, hostnames, IPs, roles, cloud provider) | NOT TESTED | Inventory not provided |
| External port scan (incl. whether :8000 and :8090 are reachable) | NOT TESTED | No authorisation for active scanning |
| Internal port/service enumeration | NOT TESTED | No access |
| OS version, patch level, installed packages | NOT TESTED | No access |
| CIS Benchmark alignment (OS, SSH) | NOT TESTED | No access |
| SSH / remote access hardening, key management, sudoers | NOT TESTED | No access |
| Caddy configuration (TLS versions/ciphers, headers, body limits, proxy headers, logging) | NOT TESTED | Config not in repository |
| TLS testing (testssl.sh or equivalent) | NOT TESTED | Tool missing; no authorisation |
| Production environment variables (`ENV`, `*_PASSWORD`, `HOST`, origins, docs flag) | NOT TESTED | Not visible; see 02 §10 |
| File permissions of `data/`, `.fernet_key`, `logs/`, backups on the server | NOT TESTED | No access |
| Postgres exposure, authentication, network ACLs | NOT TESTED | No access |
| ChromaDB / Redis / Qdrant exposure (if deployed) | NOT TESTED | Unknown whether deployed |
| `fusion_test_studio` (port 8090) deployment | NOT TESTED | Unknown whether deployed |
| Whether the `claude` CLI is installed and logged in on the server | NOT TESTED | No access (VAPT-022) |
| Backup schedule, encryption and restore test | NOT TESTED | Production schedule unknown |
| Log retention (CERT-In 180 days) and log access control | NOT TESTED | No access |
| Firewall / security group rules | NOT TESTED | No access |
| CI/CD pipeline (GitLab) and deploy credentials | NOT TESTED | Pipeline not in repository |
| Production user table default/leaked-password check | NOT TESTED | PRE-009; needs production DB read access |

## 3. What is needed to complete this report

1. Final server inventory and written authorisation (00-discovery §6 items 1, 6).
2. Caddy configuration and production `.env` flag names with values redacted (§6 item 7).
3. Read-only shell or configuration export for each in-scope server.
4. Location of the deploy pipeline (§6 item 8).
5. Confirmation of whether `fusion_test_studio` is deployed (§6 item 9).
