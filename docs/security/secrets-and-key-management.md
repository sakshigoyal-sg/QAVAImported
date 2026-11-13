# Secrets and key management

Status as of 2026-11-08. This file describes what the code does today, not a target design.
Every value below is shown as a fingerprint only: the first 4 characters (left out for short
values such as passwords), the length, and a sha256 prefix. Tracker rows: SEC-001..SEC-013.

## 1. Where each secret lives

| Secret | Where it is stored | Protection at rest | Read by |
|---|---|---|---|
| LLM provider API keys (Anthropic, OpenAI, Groq, Google, OpenRouter, Cerebras, Together) | Platform-wide: `platform_api_keys.encrypted_key` (IDENTITY domain, so **PostgreSQL** when `DATABASE_BACKEND_IDENTITY=postgres`). Fallback: the provider's env var in `.env` (`core/enterprise_provider.py::_API_KEY_ENVS`). | DB: Fernet. `.env`: plain text, file mode 0600, git-ignored. | `app.py::_resolve_api_key` (a one-off value typed for a single request, then the platform key, then the env var). Admin routes `GET/POST /api/admin/platform-keys`, `DELETE /api/admin/platform-keys/{provider}` (`require_privileged()`, super_admin). |
| Execution webhook HMAC secrets | `webhook_sources.secret_encrypted` and `previous_secret_encrypted` (AUTOMATION domain, SQLite `data/portal.db`) | Fernet | `core/database.py` (create, get, rotate with a grace period); verified with `hmac.compare_digest` in `app.py`. |
| Automation Studio environment passwords | `studio_environments.credential_secret_enc` (AUTOMATION, SQLite) | Fernet | `core/automation_studio/store.py::_enc/_dec`; `resolve_secret` is the only decrypting reader. Never returned by a read API. |
| Automation Studio project secrets | `studio_secrets.value_enc` (AUTOMATION, SQLite) | Fernet | same as above |
| Automation Studio agent and recorder tokens | `studio_workers.token_hash`, `studio_recorder_sessions.token_hash` | sha256 hash only (token shown once at registration) | `core/automation_studio/store.py::_hash` |
| Portal user passwords | `users` table (IDENTITY, PostgreSQL) | bcrypt (`passlib`, `core/auth.py`) | `core/auth.py`, `core/auth_store.py` (lockout) |
| Session JWT signing secret | `PORTAL_JWT_SECRET` in `.env` | plain env var | `core/auth.py`. HS256, 12 h tokens with a `jti`. Required when `ENV=production`; development falls back to an ephemeral random key per process. |
| Fernet master key | `data/.fernet_key` (or `PORTAL_FERNET_KEY`, which takes precedence) | file mode 0600, git-ignored | `core/database.py::_init_fernet` only |
| Retired Fernet key(s) | `data/.fernet_key.retired-<timestamp>` | file mode 0600, git-ignored (`data/.fernet_key.*`) | **Nothing at runtime.** Written only by `scripts/rotate_fernet_key.py`, kept for manual recovery. |
| Oracle FSCR OAuth tokens | `data/fscr_tokens/<env_id>/` (or `FSCR_TOKEN_ROOT`) | directory mode 0700 (`core/fscr/paths.py`), git-ignored; token files are written by the vendored FSCR tool | `core/fscr/` session subprocesses |
| PostgreSQL password | `POSTGRES_PASSWORD` in `.env`; docker-compose requires it (`${POSTGRES_PASSWORD:?…}`) | plain env var | `core/repository.py::PostgresConnectionProvider._dsn`, `core/job_queue.py`, `core/evidence_service.py`, `core/assurance_engine.py`, `scripts/migrate_identity_to_postgres.py`. **All of these fall back to a hard-coded default password when the variable is unset** (SEC-003). |
| Seeded account passwords | `SUPERADMIN_PASSWORD` / `ORACLEADMIN_PASSWORD` / `DEMO1_PASSWORD` / `DEMO2_PASSWORD` env vars; committed development defaults in `core/seed_accounts.py` | bcrypt once provisioned | `core/seed_accounts.py`. With `ENV=production` an account whose env var is unset is not provisioned. |
| Fusion Test Studio API keys | `FUSION_STUDIO_API_KEYS` env var | plain env var | `fusion_test_studio/auth.py` (fails closed when unset) |
| Autonomous agent login | `AGENT_PORTAL_EMAIL` / `AGENT_PORTAL_PASSWORD` in `.env` | plain env var | `run_agent.py` |
| Backups | `scripts/backup_portal_data.py`: `secrets.tar.enc` holds `data/.fernet_key`, `.env`, `data/fscr_tokens/` | Fernet with a key derived from an operator passphrase (scrypt); files 0600, directories 0700 | restore procedure in that script. It does not back up retired key files. |

Every Fernet-encrypted column uses the single key from `core/database.py::encrypt_api_key` /
`decrypt_api_key`. A value that does not decrypt is logged as a warning and treated as empty
(`""`), so a missed rotation shows up as a missing credential, not an error.

Paths covered by `.gitignore` (asserted by `tests/test_secret_hygiene.py`): `.env`,
`*.env.local`, `*.env.production`, `data/.fernet_key`, `data/.fernet_key.*`, `data/fscr_tokens/`,
`data/*.db*`, `data/backups/`, `*.key`, `*.pem`, `oci_api_key*`, `logs/`, `outputs/`, `uploads/`.

## 2. Encryption in transit and at rest

- **The app does not terminate TLS.** `app.py` runs `uvicorn.run("app:app", host=HOST or
  "0.0.0.0", port=8000)` over plain HTTP. No TLS certificate, reverse proxy or load balancer
  configuration is in this repository. A deployment must put a TLS-terminating proxy in front
  and must not expose port 8000 directly (SEC-011).
- HSTS (`max-age=31536000; includeSubDomains`) is sent only when the request arrived over
  HTTPS or carries `X-Forwarded-Proto: https` (`add_security_headers` in `app.py`).
- docker-compose binds PostgreSQL, Redis and Qdrant to `127.0.0.1` only. The PostgreSQL DSN has
  no `sslmode` and the default `REDIS_URL` is `redis://`, so those connections are plain text;
  that is acceptable only while they stay on the loopback interface.
- Outbound calls to LLM providers, Jira, Slack and webhooks use HTTPS URLs and go through
  `core/url_safety.py` (DNS-pinned, private ranges refused).
- **At rest:** stored credentials are Fernet-encrypted (AES-128-CBC with HMAC-SHA256) as listed
  above; user passwords are bcrypt; agent tokens are sha256. `data/portal.db` itself is **not**
  encrypted; it is a 0600 file. Generated outputs, uploads and the knowledge base are plain files.
  No disk or database encryption is configured by this repository.

## 3. Fernet key loading and fail-closed behaviour

`core/database.py::_init_fernet()`:

1. `PORTAL_FERNET_KEY` if set;
2. otherwise `data/.fernet_key`;
3. otherwise: with `ENV=production` it raises `RuntimeError` (no key is generated, because a new
   key would make every stored secret undecryptable); in development it generates a key, writes
   it 0600 with `write_secret_file` and logs an error.

The key is cached in memory for the life of the process. A retired key file never satisfies the
loader. Tests: `tests/test_secret_hygiene.py::test_missing_key_fails_closed_in_production`,
`test_missing_key_in_development_generates_0600_file`, `test_env_key_takes_precedence_over_file`,
`test_retired_key_file_is_never_read_by_runtime_code`.

## 4. Rotation procedure

```bash
.venv/bin/python3 scripts/rotate_fernet_key.py --dry-run   # decrypts every target row, writes nothing
.venv/bin/python3 scripts/rotate_fernet_key.py             # re-encrypts, then swaps the key file
# restart the server (start_server.sh watchdog) so it loads the new key
```

The script refuses when `PORTAL_FERNET_KEY` is set (rotate the env var by hand instead). It
decrypts every target value with the current key and aborts before writing if any value fails,
re-encrypts and round-trip-checks each one, writes the rows, keeps the old key at
`data/.fernet_key.retired-<timestamp>` (0600), then writes the new key (0600).

**Known gap (SEC-006):** its `_TARGETS` cover `platform_api_keys.encrypted_key` and
`webhook_sources.secret_encrypted/previous_secret_encrypted` only. Automation Studio's
`studio_environments.credential_secret_enc` and `studio_secrets.value_enc` use the same key but
are not re-encrypted. Until the script is fixed, a rotation leaves those values readable only
with the retired key. `tests/test_secret_hygiene.py::test_rotation_script_covers_every_encrypted_column`
discovers encrypted columns from the schema and is marked `xfail(strict=True)` until that is fixed.

### Rotations so far

| Date | What happened | Evidence |
|---|---|---|
| 2026-04-06 to 2026-05-08 | A Fernet key was committed as `data/.fernet_key` (commits `98a60144`, `1661988f`) and deleted in `f58da6b0`. Fingerprint `D2Ya…(44) sha256:384b899a`. | `git log --all -- data/.fernet_key` |
| 2026-10-17 | Key rotated after the history exposure was found. | project memory; the key active from then until 2026-11-05 is the one now held in the retired file |
| 2026-11-05 12:27 | Rotated with `scripts/rotate_fernet_key.py`. Current key `XnBT…(44) sha256:1e20e7c2`; retired key `ZUeZ…(44) sha256:cf982320` kept at `data/.fernet_key.retired-20261105-122743`. | file timestamps, fingerprints |

The committed key matches neither the current nor the retired key.

Decryption check on a read-only copy of `data/portal.db` plus a read-only transaction on
PostgreSQL (2026-11-08):

| Column | Values | Decrypt with current key | Only with retired key | With the committed key |
|---|---|---|---|---|
| `platform_api_keys.encrypted_key` (PostgreSQL) | 0 | – | – | – |
| `platform_api_keys` (stale SQLite copy) | 0 | – | – | – |
| `webhook_sources.secret_encrypted` / `previous_secret_encrypted` | 0 | – | – | – |
| `studio_environments.credential_secret_enc` | 1 (3 rows, 2 empty) | 0 | **1** (env id 1 "Local Fixture TEST", fixture, created 2026-11-04 23:27, before the rotation) | 0 |
| `studio_secrets.value_enc` | 0 | – | – | – |

No other column in either database holds a Fernet token (`gAAAAA…` scan over every text column).

## 5. Git history exposure inventory

Produced with `scripts/scan_secrets.py --history` (every blob reachable from any ref) and an
in-memory comparison of every live `.env` secret and both key files against every history blob.

| # | Secret | Where (commit, path) | In HEAD? | Still used by the live app? | Action |
|---|---|---|---|---|---|
| 1 | Anthropic API key `sk-a…(108) sha256:50960b8c` | `.env.example`, added `dfd15466` (2026-03-18), still in `bde7de7c`, removed in `16e669cc` (2026-07-17) | No | No. The live `ANTHROPIC_API_KEY` is a different key (`sha256:41ccef6f`) and `platform_api_keys` is empty. | **Revoke at Anthropic** (Shailesh). Purge from history (package A). |
| 2 | Fernet key `D2Ya…(44) sha256:384b899a` | `data/.fernet_key`, `98a60144`, `1661988f`, deleted `f58da6b0` | No | No (matches neither key file; decrypts no current value) | Any database copy or backup taken while it was active can be decrypted with it: treat such copies as exposed. Purge from history (package A). |
| 3 | PostgreSQL password `****…(9) sha256:7f95e7dc` | `.env.example` (commented), the fallback default in five code files, `tests/live/*.py`, `docs/DECISIONS.md`, from `730f5673` (2026-08-18) to HEAD | **Yes** | **Yes**, the live `.env` value is the same as the committed default | Change the local password; remove the code fallback (SEC-003). Database listens on 127.0.0.1 only. |
| 4 | Agent login password `****…(8) sha256:ef797c81` | `.env.example`, `dfd15466`, `bde7de7c`, removed `16e669cc` | No | The local `.env` still holds it; no user with the configured `AGENT_PORTAL_EMAIL` exists | Change it if any account uses it (SEC-005). |
| 5 | Legacy `SECRET_KEY` | `.env.example` in early history | No | Present in `.env` but read by no code | Remove from `.env` (SEC-009). |
| 6 | Seeded account default passwords (2 distinct values) | `core/seed_accounts.py` from its first commit to HEAD; one is also the default in `tests/playwright/helpers.ts` | Yes | No. All four seeded accounts in PostgreSQL have a different password (bcrypt check). Production refuses to provision with them. | Low. Keep them out of production (already enforced) (SEC-004). |

Hits in commits `df8c9011`, `70769517` and `316cc4b5` that look like Anthropic keys are synthetic
test values used by redaction tests (`tests/test_impact_evidence_classification.py`,
`tests/test_impact_release_review_fixes.py`, `tests/test_pre_push_hardening.py`), as is the Slack
webhook URL in `tests/test_jira_slack_review_fixes.py`. They are allow-listed by fingerprint in
`scripts/scan_secrets.py`. The `-----BEGIN RSA PRIVATE KEY-----` match in `static/index.html` is a
placeholder hint with no key body. No AWS, GitHub, Slack, Groq, Google, OpenAI, OpenRouter or
Cerebras credential was found in any blob.

`origin` (`git.creatingwow.in/inb-client-demo/erp-ai-testing`) carries the exposed commits on
`main`, `develop`, `demo`, `config-execution-platform`, `develop-demo-reconcile`,
`revert-7fa76634`. The `github` remote (`github.com/Shaileshgoyal-ai/Projectone`) also carried them
on its own `develop` as of the original scan, but is no longer in scope (2026-11-09 decision: `origin`
only; see "Approval packages" below). Unauthenticated checks of both `api.github.com` and the HTML
page returned 404 — consistent with the repo being private, not a confirmed proof.

## 6. Repeatable checks

```bash
.venv/bin/python3 scripts/scan_secrets.py                       # working tree; exit 1 on a HIGH finding
.venv/bin/python3 scripts/scan_secrets.py --history --compare-env .env \
    --compare-file data/.fernet_key                              # + history, marks LIVE matches
.venv/bin/python3 -m pytest tests/test_secret_hygiene.py -q
```

`scan_secrets.py` never prints a value. Add a synthetic test value to its `ALLOWLIST` (keyed by
`sha256(value)[:16]`) only after confirming it is fake.

## 7. Approval packages (prepared, not performed)

### A. Purge exposed secrets from git history

**Approval needed:** Shailesh. **Do only after** the Anthropic key is revoked (revocation is the
real fix; a purge does not undo copies already cloned or cached).

What to remove: the file `data/.fernet_key` from every commit; the strings for items 1 and 4
above, replaced with `***REMOVED***`. Optional: item 3, if the default PostgreSQL password is
also being changed.

```bash
# 0. Freeze: announce a push freeze on origin; merge or park open branches/MRs.
# 1. Mirror backup (the rollback point), kept offline, never pushed anywhere:
git clone --mirror https://git.creatingwow.in/inb-client-demo/erp-ai-testing.git erp-ai-testing-backup-$(date +%Y%m%d).git
tar czf erp-ai-testing-backup-$(date +%Y%m%d).tgz erp-ai-testing-backup-*.git
# 2. Work in a fresh mirror clone (not the working checkout):
pip install git-filter-repo        # into a scratch venv; not installed today
git clone --mirror https://git.creatingwow.in/inb-client-demo/erp-ai-testing.git purge.git && cd purge.git
# 3. replacements.txt holds one literal per line, "<value>==>***REMOVED***".
#    Build it locally from the old .env.example blob; never commit or paste it anywhere:
#      git show dfd15466:.env.example   -> copy the ANTHROPIC_API_KEY and AGENT_PORTAL_PASSWORD values
git filter-repo --invert-paths --path data/.fernet_key --replace-text ../replacements.txt
shred -u ../replacements.txt       # or rm -P on macOS
# 4. Verify, from the repository root of a normal clone of purge.git:
#      .venv/bin/python3 scripts/scan_secrets.py --history    -> no HIGH history findings
# 5. Force-push every ref to origin (filter-repo removes the 'origin' remote; re-add it).
#    Push refs/heads/* and refs/tags/* explicitly, not --mirror: the GitLab host also carries
#    internal refs/merge-requests/* and refs/environments/* that a plain --mirror would try to
#    overwrite.
git remote add origin https://git.creatingwow.in/inb-client-demo/erp-ai-testing.git
git push --force origin 'refs/heads/*:refs/heads/*'
git push --force --tags origin
```

**2026-11-09 decision: this repo pushes to `origin` (git.creatingwow.in) only.** The `github`
remote (`github.com/Shaileshgoyal-ai/Projectone`) is no longer used — its local remote entry was
removed, and `github/develop` had diverged into a separate, unmerged ~60-commit history (last
shared commit `e85bae22`, 2026-11-04) that was never reconciled. Nothing in that remote's history
is touched by this purge; it is simply out of scope now.

Impact:
- Every commit hash from `dfd15466` (2026-03-18) onward changes. All 22 local/remote branches,
  7 tags and the 6 local worktrees (`git worktree list`) point at old hashes.
- Every existing clone, fork and CI cache keeps the old history and the secrets. Each clone must
  be re-cloned (or `git fetch && git reset --hard origin/<branch>` on a branch with no local
  work); a stale clone pushing back reintroduces the old history.
- Open merge requests and pull requests, and commit links in issues, docs and
  `docs/DECISIONS.md`/`CLAUDE.md` (which cite commit hashes such as `3ef7152`, `4b6c218c`), break.
- `.gitlab-ci.yml` pipelines tied to old commits lose their link; protected branches on the
  GitLab-style host must temporarily allow force-push.
- Server-side caches: ask the host to run garbage collection (GitLab: Settings → Repository →
  housekeeping; GitHub: contact support to purge cached views and PR refs). Forks are not
  rewritten; their owners must delete or re-fork.

Coordination: name every person with a clone; agree the freeze window; after the push, send the
re-clone instruction; verify with a fresh clone + `scan_secrets.py --history`.

Rollback: push the mirror backup back with `git push --force --mirror <remote>` from
`erp-ai-testing-backup-<date>.git`. This restores the secrets to history, so it is only for a
failed rewrite, not a change of mind.

### B. Delete the retired Fernet key file

**Approval needed:** Shailesh. **Not ready today.**

Preconditions (all must hold, re-checked immediately before deleting):
1. No stored value decrypts only with the retired key. Today one does: `studio_environments`
   id 1 (fixture). Fix it either by (a) re-encrypting it with the current key once
   `rotate_fernet_key.py` covers Automation Studio (SEC-006; a non-destructive UPDATE of one row,
   itself an approval item because it writes `data/portal.db`), or (b) re-entering that fixture
   environment's password in Automation Studio, which re-encrypts it with the current key.
2. Re-run the decryption check (section 4) and get 0 rows in the "only with retired key" column.
3. A `scripts/backup_portal_data.py` backup has been taken after step 2 and its manifest's
   `fernet_key_fingerprint` matches the current key (`sha256:1e20e7c2`).

Action: `rm -P data/.fernet_key.retired-20261105-122743` (macOS secure delete).

Rollback: none once deleted, by design. Before deleting, copy the file into the offline,
passphrase-protected backup if a recovery window is wanted; deleting that copy later is the
final step.
