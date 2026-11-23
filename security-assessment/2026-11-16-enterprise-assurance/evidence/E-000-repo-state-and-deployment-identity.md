# E-000 — Repository state and deployment identity (coordinator-verified)

Recorded by the coordinator, 2026-11-16 17:31–17:40 UTC and 2026-11-17. Every line below was
produced by a command run on the operator laptop against the local clone or by a passive,
unauthenticated GET/HEAD of a public path. No credentials were used, no payloads were sent.

## Repository

| Item | Value | Command |
|---|---|---|
| Branch / HEAD | `develop` @ `14f92781a314cffb33e0fd406ab9f109a743da27` | `git rev-parse HEAD` |
| `origin/develop` | `14f92781` (identical) | `git rev-parse origin/develop` |
| `origin/main` | `286371dee44474af2d7739edf0cb00829f785a4e`, "Merge branch 'develop' into 'main'", 2026-11-16 09:32:53 +0000 | `git log -1 origin/main` |
| Tree diff main↔develop | empty — the trees are identical | `git diff --shortstat origin/main origin/develop` |
| `VERSION` | `1.4.0` on both | `cat VERSION`; `git show origin/main:VERSION` |
| Untracked, not committed | `data/backups_cleanup/` (DB dumps — must never be committed), `qava-enterprise-readiness/*.md` (3 files) | `git status --short` |
| `.gitlab-ci.yml` | 1 byte. Commented out in `dddde733` (2026-10-08 13:42 +0530, author "Admin", 99 lines removed). No CI/CD definition exists in the repository since then. | `wc -c .gitlab-ci.yml`; `git log -- .gitlab-ci.yml` |
| `origin/demo` tip | `b6679f76` (2026-10-08, same "Comment out GitLab CI config") | `git log -1 origin/demo` |

## Deployment identity (passive observation only)

| Host | Resolves to | `/health` | `index.html` cache tag | `/api/docs` `/openapi.json` `/api/redoc` | Evidence file (SHA-256) |
|---|---|---|---|---|---|
| `oracleai.creatingwow.in` | 43.254.29.198 | `{"status":"ok"}` | `?v=20261027b` | 200 / 200 / 200 | `E-passive-oracleai.creatingwow.in-20261116T173601Z.txt` — `55533c9e7ba12a438c6ae42028294e650931fbd0bda3781b3efe876d09469508` |
| `demo.oracleai.creatingwow.in` | 43.254.29.198 (same address) | `{"status":"ok"}` (was HTTP 502 from Caddy earlier on 2026-11-16) | `?v=20261027b` | 200 / 200 / 200 | `E-passive-demo.oracleai.creatingwow.in-20261116T173601Z.txt` — `1fb87667d1b42951cdcff228cf9b796ef9054eddde98c47fb41b6f60e8074276` |

Response headers observed on both: `via: 1.1 Caddy`, `content-security-policy`, `strict-transport-security: max-age=31536000; includeSubDomains`, `x-content-type-options: nosniff`, `x-frame-options: DENY`, `x-robots-tag: noindex, nofollow`, `x-xss-protection: 1; mode=block`.

### What the cache tag proves and does not prove

- `main` and `develop` at HEAD carry `?v=20261112nav` in `static/index.html`. The hosts serve `?v=20261027b`.
  **The live and demo builds are not the current `main`.**
- `git log --all -S"20261027b"` finds the string only in `4037b2df` (2026-11-02) and `702a411a` ("Security
  changes 13 Nov", 2026-11-13); a search restricted to `static/index.html` finds no commit. The deployed
  tree is therefore either an unfetched branch, a server-side edit, or a commit on the old `main` line
  whose `index.html` was never committed with that tag. **Exact deployed commit: Unknown.**
- Both hostnames resolve to one address, so one server (Caddy in front) serves both sites. The operator
  reported on 2026-11-16 that the demo application runs on a Windows host from `C:\erp-ai-demo` with a
  portable Python 3.11.9 and a venv created that day; the 502 was caused by `No module named 'jwt'`
  (requirements switched to PyJWT on 2026-11-14; the deploy had not reinstalled dependencies).
  Whether the production site runs from the same checkout is **Unknown**.
- `/api/docs`, `/openapi.json` and `/api/redoc` answer 200 on both hosts → PRE-001 (API docs public) is
  **reproducible on live as of 2026-11-16**, consistent with a build that predates or does not set
  `ENV=production` / `ENABLE_API_DOCS` handling. This is passive observation, not a test.

### evidence_state assignments that follow

- Any control described as "Fixed on develop" is at most **Code-verified** or **Test-verified locally** until
  the host owner supplies the checked-out SHA, `git status --porcelain`, and `sha256sum static/index.html`
  from the server, plus the running process's environment variable **names**.
- Nothing in this engagement may be marked **Production-verified** or **Staging-verified** yet.

## Coordinator spot-checks of Pass 1 claims (2026-11-17, HEAD `14f92781`)

| Claim (Security Architect) | Result | Command |
|---|---|---|
| Default Postgres password literal is a runtime fallback in 5 files | **Confirmed**: `core/repository.py:323`, `core/job_queue.py:51`, `core/evidence_service.py:55`, `core/assurance_engine.py:168`, `scripts/migrate_identity_to_postgres.py:232` | `git grep -n POSTGRES_PASSWORD -- core scripts` |
| `data/.fernet_key` still reachable in history | **Confirmed**: 2 commits | `git rev-list --all -- data/.fernet_key \| wc -l` |
| `X-XSS-Protection: 1; mode=block` still sent | **Confirmed** `core/security_headers.py:52` | grep |
| Google Fonts hosts still in CSP `style-src`/`font-src` | **Confirmed** `core/security_headers.py:73-74` | grep |
| `EVENT_TRUSTED_PROXIES` absent from `.env.example` | **Confirmed** (0 occurrences) | grep |
| `decode_token` does not `require` `exp`/`sub`/`jti` | **Confirmed** `core/auth.py:126` | grep |

## Authorisation status (Phase 0)

No written authorisation for active testing exists. Work is limited to: static review of the repository,
isolated in-process tests on synthetic data against temporary databases (`tests/conftest.py` redirects
IDENTITY to the `portal_test` PostgreSQL database and SQLite to a temp file), and passive observation of
public paths on the two hosts above. No authenticated request, payload, fuzzing or rate test has been or
will be sent to any host without the owner's written approval per prompt §4.
