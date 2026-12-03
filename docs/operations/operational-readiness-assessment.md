# Operational Readiness Assessment

Date: 2026-11-08. Branch `develop`. Workstream D of the enterprise remediation programme.
Findings are tracked in [`enterprise-readiness-tracker.md`](enterprise-readiness-tracker.md) (OPS-001 to OPS-033).
This document describes only what exists today. Sections marked **DRAFT** are proposed process, not yet
adopted.

---

## 1. Summary

| Area | State today | Key rows |
|---|---|---|
| Backup and recovery | **New this pass:** backup, restore and verification tooling, proven by a real drill on live data. Not scheduled, no off-site copy, no RPO/RTO. | OPS-001 to 004, 031 |
| Data integrity | `portal.db` integrity ok. **The live Chroma full-text index is corrupt.** A fix was tested on a copy and is waiting for approval. | OPS-005 |
| Job reliability | Stall reaper for in-memory jobs. Durable recovery exists but its flag is off. The Studio worker has no supervisor. | OPS-006, 014, 015 |
| Monitoring | `/health` is static. **New:** an external `ops_healthcheck.py`. No alerting, no log rotation. | OPS-007 to 010 |
| Audit / security events | An append-only audit log covers logins. Most authorization denials are not audited. | OPS-011, 012 |
| Deployment | Single workstation, development mode, Python 3.9 (end-of-life), no CI, schema migrations with no ledger, no upgrade or rollback runbook (DRAFT below). | OPS-016 to 023, 027 |
| Enterprise support | No incident, escalation or maintenance process (DRAFTs below). The agent guide exists but has not been tested on a real network. | OPS-024 to 030 |

---

## 2. Persistent state inventory

Every store below was found by reading code and confirmed on disk on 2026-11-08 (sizes from `du -sh`).

| Store | Location | Backend / domain | Size | Notes |
|---|---|---|---|---|
| Portal DB | `data/portal.db` (+ `-wal`, `-shm`) | SQLite, WAL mode. Domains JOBS, AUTOMATION, KNOWLEDGE, SYSTEM, GOVERNANCE (`core/settings.py:36-41`) | 63 MB, 84 tables, about 87k rows | Includes the append-only `audit_log`, `event_leads`, `config_change_*`, `studio_*`, `kg_*`, `job_history`. 26 append-only/freeze triggers (no-update, no-delete, frozen). |
| IDENTITY DB | Postgres `portal` on localhost:5432 (Docker `postgres:16-alpine`, volume `postgres_data`) | `DATABASE_BACKEND_IDENTITY=postgres` (`.env`) | 9 tables, 3,500 rows | users, organizations, copilot_projects, project_members, platform_api_keys, assurance_assessments, evidence_metadata, jobs, `t`. Password supplied through `.env`, never printed. |
| Vector store | `chroma_db/` (`CHROMA_PERSIST_DIR`, `core/copilot/vector_store.py:23`) | ChromaDB 1.5.9: `chroma.sqlite3` plus HNSW segment directories | 154 MB | FTS5 index corrupt (OPS-005). |
| Knowledge base | `knowledge_base/` | JSON files (committed to git) | 51 MB | |
| Reference and config data | `data/*.json`, `data/release_explorer/`, `data/event_catalogue/`, `data/project_presentation/`, … | JSON | about 70 MB of the 132 MB `data/` | Mostly committed. Some state files are not. |
| Fernet key | `data/.fernet_key` (0600) or `PORTAL_FERNET_KEY` | file | 44 B | **Without it, `platform_api_keys`, `webhook_sources` and `studio_secrets` cannot be decrypted** (`core/database.py:33-56`). Fingerprint `sha256:1e20e7c23708 len=44`. |
| Environment secrets | `.env` | file | | JWT secret, Postgres password, provider keys. |
| FSCR tokens | `data/fscr_tokens/` | per-environment token HOME | absent today | Created by the config platform's pilot connections. |
| Studio evidence | `outputs/studio_evidence/` (`STUDIO_EVIDENCE_ROOT`, `core/automation_studio/service.py:18`) | files | part of `outputs/` (4.6 MB) | Purged after `STUDIO_EVIDENCE_RETENTION_DAYS` (90). |
| Generated outputs | `outputs/` | files | 4.6 MB | Excel/Word downloads. Expire with their jobs. |
| Uploads | `uploads/` | temporary files | 0 B | Swept after `UPLOAD_RETENTION_HOURS` (24). |
| Job diagnostics | `logs/diagnostics/{job_id}.json` | JSON | 11 MB, about 1,990 files | Never pruned. |
| Agent memory | `agent_memory/agent_state.json` | JSON (source of truth); Redis cache is best-effort (`ENABLE_REDIS=true`) | 12 KB | Redis holds nothing that cannot be rebuilt. |
| Fusion Test Studio | `$FUSION_STUDIO_DB`, default `<tmpdir>/fusion-test-studio.db` (`fusion_test_studio/api.py:24`) | SQLite | absent | Standalone app. Its default location is in temp (OPS-030). |
| In-memory only | `JOB_STORE`, `BATCH_JOB_STORE` (`app.py` around line 199); cost tracker (`core/cost_tracker.py`) | process memory | | Lost on restart (OPS-013, OPS-014). |

Qdrant is defined in `docker-compose.yml` but no code under `core/` or `app.py` uses it.

---

## 3. Backup and recovery

### 3.1 Before this pass
There was no backup or restore tooling, documentation or schedule. Git covers committed JSON only.
`SETUP.md:268-270` actually advises deleting `portal.db` on migration errors (OPS-017).

### 3.2 Tools added
- **`scripts/backup_portal_data.py`**
  - Every SQLite DB is copied with `sqlite3.Connection.backup(pages=-1)` from a `mode=ro` connection. This takes one read snapshot. It is consistent under WAL while the app writes, and it never blocks the app's writers.
  - The other stores go into `stores.tar.gz`. SQLite files and secrets are excluded.
  - `secrets.tar.enc` holds the Fernet key, `.env` and FSCR tokens, encrypted with Fernet and a key derived from the passphrase by scrypt (n=2^15, r=8, p=1).
  - `postgres_identity.dump` is made with `pg_dump -Fc`. The password is passed in the environment, never in argv. When `pg_dump` is absent, the step is skipped and the reason recorded; `--require-postgres` makes that fatal.
  - `manifest.json` records sha256 checksums, sizes, per-table row counts, `integrity_check` results, timings, everything skipped, and the Fernet key fingerprint (never the key).
  - The output directory is 0700 and files are 0600.
  - The tool refuses to run without a passphrase unless `--no-secrets` is given, and refuses to write inside the live `data/` or the repo root.
- **`scripts/restore_portal_data.py`**
  - Restores only into a new, empty directory. It refuses the live portal root, `data/` and every store directory unless given `--i-understand-this-overwrites-live-data`. That flag is for disaster recovery with the portal stopped and is never used in tests.
  - Verifies checksums before unpacking anything.
  - Copies the SQLite files, runs `integrity_check`, and compares row counts with the manifest.
  - Unpacks the tar safely: it refuses links, device files and path traversal.
  - Decrypts the secrets, checks the Fernet key fingerprint, and decrypts every encrypted column with the restored key. It reports counts only, never values.
  - Reads exact Postgres row counts from the dump's `COPY` blocks with `pg_restore -f -`, so no server is needed. It prints the `pg_restore` load command instead of running it against a live server.
  - Writes `restore_report.json`. Exit codes: 0 pass, 1 verification failure, 2 refused.

### 3.3 Real drill on live data (2026-11-08)
Live data was only read. Nothing in `data/` was changed. Both runs went to the session scratchpad.

| Step | Result |
|---|---|
| Backup | **271.5 MB in 9.6 s wall time** (SQLite 1.3 s, tar 4.8 s, Postgres 0.7 s). Peak RSS 114 MB. |
| `portal.db` | integrity ok, 83 tables (plus `sqlite_sequence`), 87,095 rows |
| `chroma.sqlite3` | 21 tables, 196,611 rows. **integrity_check failed: malformed FTS5 inverted index** (OPS-005) |
| Stores | 9,816 files |
| Postgres | `pg_dump` 16.15, 9 tables, 3,500 rows |
| Live-target refusal | `--target data`: exit 2, "overlaps the live portal", nothing written |
| Restore and verify | **3.9 s wall time**. Checksums (6 artifacts), row counts, file count, Fernet fingerprint and Postgres counts all match. RESULT: PASS with 1 warning (Chroma damaged at source) |
| Postgres load | The dump was restored into a throwaway `initdb` cluster on 127.0.0.1:55439: **0.18 s**, exit 0. users 2220, copilot_projects 1171, organizations 96, assurance_assessments 13, matching the manifest. The cluster was removed afterwards. |

**RTO evidence:** at today's size, restoring the data takes about 5 s including verification. A real
recovery is dominated by host preparation: Python, `pip install -r requirements.txt`, Docker Postgres,
`.env`. Target: under 1 h on a prepared host. RPO equals the backup interval, because nothing is
scheduled yet (OPS-002, OPS-003).

### 3.4 Recommended operation (DRAFT, needs OPS-002/003/031 decisions)
```bash
# nightly, as the service user, to an encrypted volume
QAVA_BACKUP_PASSPHRASE="$(<vault fetch>)" .venv/bin/python3 scripts/backup_portal_data.py \
    --out /secure/qava-backups --require-postgres
# then sync /secure/qava-backups to versioned, encrypted off-site storage; keep 14 daily + 8 weekly
# monitor
.venv/bin/python3 scripts/ops_healthcheck.py --backup-dir /secure/qava-backups --backup-max-age-hours 26 --quiet
# quarterly restore drill (into a scratch dir, never data/)
.venv/bin/python3 scripts/restore_portal_data.py --backup /secure/qava-backups/<latest> --target /tmp/qava-drill-$(date +%F)
```
A disaster recovery onto the same host works like this:
1. Stop the watchdog. Stopping it also stops the portal.
2. Restore into a new directory.
3. Move the restored directories into place.
4. Load Postgres using the printed `pg_restore` command against an empty database.
5. Start the watchdog.
6. Run `ops_healthcheck.py`.

### 3.5 Limitations
- Chroma's HNSW segment files are tarred, not snapshotted. They can be rebuilt by re-ingesting.
- The tar, SQLite copies and dump are not encrypted (OPS-004).
- The restored portal has not been booted end to end against the restored directory.
- Paths configured outside the repo (`CHROMA_PERSIST_DIR`, `STUDIO_EVIDENCE_ROOT`) are reported but not followed.

---

## 4. Reliability and monitoring

### 4.1 Process supervision
- **App:** `start_server.sh` restarts `app.py` on any exit. The back-off doubles up to 60 s when the app dies within 60 s, and resets after a healthy run. A TERM/INT trap stops the child process. Output is appended to `app.log`. It is started by hand with `nohup` and does not survive a reboot (OPS-016).
- **Studio worker:** a separate process (`python -m core.automation_studio.worker`). Leases last 90 s with a heartbeat every 30 s. An expired lease marks the run BLOCKED and never re-runs it. Scheduled suites fire only inside the worker. Nothing supervises it, and it was not running during this review (OPS-015).

### 4.2 Background jobs, idempotency and retries
- **Stall reaper** (`app.py::cleanup_old_jobs`): fails in-memory jobs that are silent for longer than `JOB_STALL_SECONDS` (3600) and sets `cancelled`. It does not touch rows left in `job_history` by a crash, so one row has been `queued` since about July (OPS-006).
- **Durable job queue:** `reclaim_orphaned_jobs` at startup. The flag is off, and the `_track_job` race is owned by a separate session (OPS-014).
- **Config platform:** no retried writes; OUTCOME_UNKNOWN plus reconciliation; requests still EXECUTING become OUTCOME_UNKNOWN at startup (`docs/architecture/config-execution.md:86-88`). This is correct for non-idempotent Fusion writes.
- **Jira export:** on 429 or 503 it waits for `Retry-After`, capped (`core/jira_exporter.py:143-246`). It is pinned to the validated IP.
- **Studio schedules:** `next_run_at` moves forward before the run is enqueued, so delivery is at most once and missed runs are not caught up (OPS-015). There are 0 live schedules.
- **Cost cap:** the counter is in memory and resets on restart (OPS-013).

### 4.3 Health and monitoring
- `GET /health` is unauthenticated and returns constants. It does no dependency check (OPS-007).
- **New: `scripts/ops_healthcheck.py`** uses only the standard library, opens every DB read-only, exits 1 on failure, and supports `--json`, `--quiet` and `--strict`. It checks `/health`, disk space, `quick_check`/`integrity_check` (portal.db and chroma.sqlite3), stalled `job_history` rows, Studio runs with expired leases or a stuck queue, stale or failing runners, and backup freshness.
- Live result on 2026-11-08: http PASS (7 ms), disk WARN (94.7%), portal.db PASS, **chroma FAIL**, **stalled_jobs FAIL**, studio_runs PASS, runners WARN. Overall FAIL.
- Telemetry: the `telemetry_events` table, `/api/telemetry/dashboard` (privileged when not scoped to a project), and `/api/cost-stats`. These are pull-only, with no export and **no alerting** (OPS-008).

### 4.4 Logging
- `core/logging_config.py` writes to a stdout handler only: JSON when `ENV=production`, coloured text otherwise, with redaction of secrets. There is no file handler and no rotation. `app.log`, `watchdog.log` and `studio_worker.log` grow without limit, and `logs/diagnostics/` is never pruned (OPS-009).
- Audit (`core/audit.py`): `audit_log` table, synchronous, never raises, append-only triggers. 959 rows live. Logins, failed logins (with a lock flag) and logouts are audited. **403s from `require_privileged`/`require_permission`, 401s and visibility denials are not** (OPS-011).

---

## 5. Deployment, upgrade and rollback

**Today:**
- One macOS workstation runs the app, Docker Postgres and Redis.
- `ENV` is unset, so the portal is in development mode (OPS-021).
- Uvicorn binds `0.0.0.0:8000` over plain HTTP (OPS-022).
- `.venv` uses Python 3.9.6, which is end-of-life. Elsewhere, 3.13 is used for tests and FSCR needs 3.10+ (OPS-023).
- There is no CI (OPS-020).
- `init_db()` changes the schema in place at every boot. 30 of its 56 `ALTER`s are wrapped in a bare `except: pass`, and there is no migration ledger (OPS-018).
- Upgrade documentation is `git pull`, `pip install`, restart (`SETUP.md:220-230`).

What `ENV=production` turns on (confirmed in code):
- `PORTAL_JWT_SECRET` is required (`core/auth.py:19`).
- A missing Fernet key is fatal instead of a new one being generated (`core/database.py:45`).
- Seeded accounts without a `*_PASSWORD` variable are not created (`core/seed_accounts.py:150`).
- Logs are JSON (`core/logging_config.py:127`).
- API docs are off unless `ENABLE_API_DOCS=true`.

### 5.1 Upgrade and rollback runbook — DRAFT
1. **Before:** announce a window. Run `ops_healthcheck.py`; it must not FAIL, except known items accepted with `--allow-stalled`. Run `git rev-parse HEAD` and record the hash as `PREV`.
2. **Back up:** `scripts/backup_portal_data.py --out <dir> --require-postgres`. Keep the path.
3. **Upgrade:** `git fetch && git checkout <release tag>`, then `pip install -r requirements.txt`, then restart through the watchdog (stop the watchdog and start it again; never kill the child process alone).
4. **Verify:** `ops_healthcheck.py` passes. Log in as a smoke-test account, open the Project Dashboard, and run one small generation job. Check `app.log` for migration errors.
5. **Roll back** if step 4 fails:
   - Stop the watchdog.
   - `git checkout $PREV` and `pip install -r requirements.txt`.
   - Restore the step-2 backup into a new directory and move it into place.
   - Load Postgres into an empty database from the printed `pg_restore` command.
   - Start the watchdog and run `ops_healthcheck.py`.

   Data written between step 3 and the rollback is lost. Record it in the incident log.
6. Record the change: date, tag, `PREV`, backup path and result.

---

## 6. Enterprise support

### 6.1 Incident response — DRAFT
1. **Detect:** `ops_healthcheck.py` alert, the watchdog's "Server exited" lines, a user report, `audit_log` anomalies (bursts of `login_failed`).
2. **Triage:** classify severity. SEV1: outage, data loss or security breach. SEV2: a major feature is down. SEV3: degraded.
3. **Contain** (levers that exist today):
   - Unlock or lock accounts: `scripts/unlock_account.py`; lockout is automatic after 3 failures.
   - Revoke sessions: `/auth/logout` revokes the token's `jti`. Mass revocation means rotating `PORTAL_JWT_SECRET`, which is an approval item.
   - Remove a platform LLM key: `DELETE /api/admin/platform-keys/{provider}`.
   - Rotate the Fernet key: `scripts/rotate_fernet_key.py`.
   - Revoke a Studio worker: the Studio Environments screen, which writes `STUDIO_WORKER_REVOKED`.
   - Stop Fusion writes: `ENABLE_CONFIG_EXECUTION=false`.
4. **Preserve evidence:** take a backup before any repair. `audit_log` is append-only.
5. **Recover** using §3.4 or §5.1.
6. **Communicate:** internal channel, then affected customers within the contractual window.
7. **Review:** a post-incident review within 5 working days, with tracker rows for the follow-ups.

### 6.2 Ownership and escalation — DRAFT (names to be set by Shailesh)
| Role | Responsibility | Holder |
|---|---|---|
| Service owner | Approvals, customer communication, RPO/RTO | Shailesh |
| Engineering on-call | Triage, fixes, rollback | TBD |
| Ops | Backups, host, monitoring, patching | TBD |
| Security contact | Credential rotation, VAPT liaison | TBD |

| Severity | First response | Escalate to service owner |
|---|---|---|
| SEV1 | 30 min | immediately |
| SEV2 | 4 business hours | if not resolved in 1 day |
| SEV3 | next business day | weekly review |

### 6.3 Routine maintenance — DRAFT
- **Daily:** backup and freshness check, `ops_healthcheck.py` every 5 minutes.
- **Monthly:** `pip-audit` and base-image review (OPS-024); prune `logs/diagnostics` older than 30 days; rotate logs; review `audit_log` for `login_failed` bursts; `PRAGMA optimize` and a WAL checkpoint in a quiet window.
- **Quarterly:** restore drill (§3.4); re-measure the RTO; review runner tokens and revoke unused workers; review Studio evidence retention.

### 6.4 Customer-hosted agents
Operations are documented in `docs/architecture/automation-studio/13-agent-guide.md`:
- setup
- credentials kept on the customer side
- safety gates
- a browser self-test that blocks work while it fails
- runner states

The guide itself says it has not been verified across a real customer network boundary. It also has no
version-skew, upgrade or token-rotation procedure (OPS-029). `ops_healthcheck.py` flags runners that are
stale or in ERROR from the server side.

---

## 7. Hand-offs (files outside this workstream)
| File | Proposed change | Row |
|---|---|---|
| `app.py` | `GET /health/ready`: `SELECT 1` per domain, returning `{"status": "ok"\|"degraded"}` only. Unauthenticated, added to the public allow-list in `tests/test_api_authz_matrix.py`. | OPS-007 |
| `app.py` | `/health` version read from `VERSION` | OPS-027 |
| `core/rbac.py` | `audit_log(PERMISSION_DENIED, …)` in `require_privileged`/`require_permission` before raising. An `ACCOUNT_LOCKED` event when an account is locked. | OPS-011 |
| `core/cost_tracker.py` | Persist the daily counter in SYSTEM SQLite | OPS-013 |
| `start_server.sh` | Optional `logrotate`-friendly reopen, or log to stdout under a process manager | OPS-009 |
| `SETUP.md` | Replace the "delete `data/portal.db`" advice. Point "Keeping the server running" at `start_server.sh`. Link the upgrade runbook. | OPS-016, 017, 019 |
| `core/database.py` | Narrow the `ALTER … except: pass` blocks to duplicate-column errors; add a migrations ledger | OPS-018 |
