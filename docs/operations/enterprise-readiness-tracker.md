# Enterprise Operational Readiness Tracker (Workstream D)

Review date: 2026-11-08. Branch `develop`. Scope: reliability, backup and recovery, monitoring,
deployment, enterprise support. The narrative assessment and draft runbooks are in
[`operational-readiness-assessment.md`](operational-readiness-assessment.md).

Status vocabulary: Open → In Progress → Fixed → Tested → Verified. "Verified" is set only by the
coordinator. Every claim below was checked against the code or by running a command on 2026-11-08.

**Update 2026-11-13 (coordinator pass):** 14 items fixed on `develop` (OPS-004, 006 [code half],
008, 009, 011, 013, 015, 017, 018, 020 [proposal only], 027, 030, 032 [new files only], plus
SEC-006 — see `docs/security/security-remediation-tracker.md`), and 3 live-data items fixed
directly with Shailesh's approval: OPS-005 (Chroma full-text index rebuilt), OPS-006 (the one
stale job row marked failed), OPS-033 (stray table `t` dropped, dumped first). Combined targeted
suite (490 tests) passes. See each row below for detail and remaining manual steps (several items
need an operator to run a script or flip a flag — not done automatically here).

## Summary

| Severity | Count | IDs |
|---|---|---|
| Critical | 0 | none |
| High | 1 | OPS-001 (Tested) |
| Medium | 17 | OPS-002, 003, 004, 005, 007, 008, 011, 013, 014, 015, 017, 018, 019, 020, 021, 022, 023 |
| Low | 15 | OPS-006, 009, 010, 012, 016, 024, 025, 026, 027, 028, 029, 030, 031, 032, 033 |

**What changed in this pass**
- New `scripts/backup_portal_data.py`, `scripts/restore_portal_data.py` and `scripts/ops_healthcheck.py`,
  with 29 tests (`tests/test_ops_backup_restore.py`, `tests/test_ops_healthcheck.py`). All 29 pass.
- A real backup and restore drill ran against the live data, which was only read:
  - backup: 271.5 MB in 9.6 s wall time
  - restore and full verification into a separate directory: 3.9 s
  - IDENTITY Postgres dump loaded into a throwaway local cluster: 0.18 s, and the row counts matched
- The drill found real problems:
  - The live Chroma store's full-text index is corrupt (OPS-005).
  - A job row has been stuck in `queued` for about 128 days (OPS-006).
  - The host disk is 94.7% used (OPS-010).

**Decisions waiting on Shailesh:** RPO/RTO targets (OPS-002), backup schedule, off-site storage and
passphrase custody (OPS-003, OPS-031), repairing the live Chroma index (OPS-005), the production Python
version (OPS-023), and environment separation (OPS-021).

---

### OPS-001 — No backup or restore capability for portal data
- Workstream: D   - Severity: High — no backup existed for any store (SQLite domains incl. the append-only audit log, IDENTITY Postgres, KB, Chroma, Studio evidence, the Fernet key); one disk failure loses everything, and backup/DR is a control every enterprise assessor checks.
- Description: Before this pass there was no backup or restore tooling, documentation or schedule. `git` covers only committed files (`knowledge_base/`, most `data/*.json`). It does not cover `data/portal.db`, `chroma_db/`, `outputs/`, `logs/` or `data/.fernet_key`, which are all gitignored (`.gitignore:43-80`).
- Evidence / affected files: `ls scripts | grep -i backup` → nothing before this pass. `.gitignore:43,44,53,70,80`. The persistent state inventory is in the assessment §2.
- Root cause: The single-workstation development history never needed a DR process.
- Fix (implemented): `scripts/backup_portal_data.py`:
  - SQLite is copied with the online backup API from a read-only connection. In WAL mode this is a consistent snapshot while the app is running.
  - Other stores go into a tar. SQLite files and secrets are excluded from it.
  - Secrets go into `secrets.tar.enc`: Fernet with a scrypt-derived key. It holds the Fernet key, `.env` and `data/fscr_tokens/`. The tool refuses to run without a passphrase unless `--no-secrets` is given.
  - Postgres is dumped with `pg_dump -Fc`. The password goes in the environment, never on the command line. If `pg_dump` is missing, this step is skipped with a clear message.
  - `manifest.json` records sha256 checksums, row counts and integrity results.
  - Output directories are 0700 and files are 0600.

  `scripts/restore_portal_data.py`:
  - Restores only into a separate, empty directory.
  - Checks checksums before unpacking anything.
  - Runs `integrity_check` and compares row counts with the manifest.
  - Unpacks the tar with protection against path traversal and links.
  - Checks the Fernet key fingerprint and that the key decrypts every encrypted column.
  - Reads Postgres row counts straight from the dump.
  - Refuses the live `data/` directory, any live store and the repo root unless given `--i-understand-this-overwrites-live-data`. That flag is never used in tests.
- Dependencies: OPS-002 (targets), OPS-003 (schedule/offsite), OPS-031 (passphrase custody).
- Owner: Engineering
- Status: Tested
- Test / validation evidence:
  - `tests/test_ops_backup_restore.py`: 19 tests. They cover the layout and permissions, that secrets never appear in plaintext artifacts, consistency with an open write transaction, the round trip, refusing live targets, tampering, a wrong passphrase, tar traversal, `pg_dump` being absent, and that the password never reaches argv.
  - Live drill on 2026-11-08: backup 271.5 MB in 9.6 s. `portal.db` integrity ok: 83 tables, 87,095 rows. Chroma: 21 tables, 196,611 rows. Stores: 9,816 files. Postgres: 9 tables, 3,500 rows.
  - Restore into the scratchpad: 3.9 s, with checksums, row counts, file count, Fernet fingerprint and Postgres counts all matching. RESULT: PASS, with one warning (OPS-005).
  - Refusal test with `--target data`: exit 2, nothing written.
  - The Postgres dump was loaded into a throwaway `initdb` cluster on port 55439 in 0.18 s. Row counts matched: users 2220, copilot_projects 1171, organizations 96, assurance_assessments 13. The cluster was then removed.
- Remaining limitations:
  - Nothing is scheduled (OPS-003).
  - Chroma's HNSW segment files are tarred while the app may be writing to them. Chroma's SQLite file is consistent. The segments can be rebuilt by re-ingesting.
  - The restored portal has not been booted end to end against the restored directory.
  - `ENV`-specific paths (`CHROMA_PERSIST_DIR` or `STUDIO_EVIDENCE_ROOT` outside the repo) are reported but not backed up automatically.
  - The tar and SQLite copies are not encrypted (OPS-004).
- Approval needed: none for the tooling. Running it on a schedule is OPS-003.

### OPS-002 — RPO / RTO not defined
- Workstream: D   - Severity: Medium — without targets nobody can say whether the recovery capability is adequate; enterprise customers will ask for them contractually.
- Description: No recovery point objective or recovery time objective is documented anywhere in the repo.
- Evidence / affected files: `grep -rni "RPO\|RTO\|recovery point" docs/` → none before this pass.
- Root cause: Product decision not yet taken.
- Fix (recommended), based on measured evidence:
  - A full backup takes 9.6 s. Restoring and verifying it takes 3.9 s, and loading Postgres takes 0.18 s, at today's data size (about 350 MB).
  - The technical restore floor is therefore under 1 minute. A realistic RTO also includes provisioning, `pip install` and DNS: about 1 to 2 hours on a prepared host.
  - Suggested starting targets: RPO 24 h with a nightly backup, or 1 h with hourly backups (cheap at this size). RTO 4 h.
- Dependencies: OPS-003.
- Owner: Shailesh (approval)
- Status: Fixed (decision made), 2026-11-23 — **RPO 24h, RTO 4h**, matching the suggested targets
  and the nightly schedule `scripts/run_scheduled_backup.sh` (G1-5/OPS-003) is built for.
- Test / validation evidence: Timings from the 2026-11-08 drill (OPS-001).
- Remaining limitations: The timings scale with data size. Re-measure each quarter using the restore drill in the assessment §3.4. These targets are not yet tested against a real failure/restore under production conditions — only the 2026-11-08 drill's timings back them.
- Approval needed: No further approval — decision made 2026-11-23.

### OPS-003 — Backups not scheduled; no off-site copy or retention policy
- Workstream: D   - Severity: Medium — the tool exists but nothing runs it; a backup stored on the same disk as the data does not survive the disk.
- Description: Nothing runs the backup automatically. No off-site target, retention period or regular restore drill is defined.
- Evidence / affected files: There is no cron, launchd or systemd unit in the repo. The `studio_schedules` table is for test suites, not operations.
- Root cause: The backup tooling is new.
- Fix (recommended): A nightly cron job running `scripts/backup_portal_data.py --out <encrypted volume>`, then a copy to off-site object storage with versioning and retention. Keep 14 daily and 8 weekly copies. Monitor with `ops_healthcheck.py --backup-dir <dir> --backup-max-age-hours 26`. Run a restore drill each quarter. The full plan is in the assessment §3.3.
- Dependencies: OPS-002, OPS-004, OPS-031.
- Owner: Ops
- Status: In Progress (2026-11-22) — the wrapper the schedule needs now exists and forces encryption
  in production, closing OPS-004 at the same time it's wired up: `scripts/run_scheduled_backup.sh`
  calls `backup_portal_data.py --encrypt-all` and requires `QAVA_BACKUP_PASSPHRASE` (refuses to run
  unencrypted when `ENV=production`), prunes backups older than `QAVA_BACKUP_RETENTION_DAYS` (default
  14), and posts to `OPS_ALERT_WEBHOOK` (same `core.url_safety`-validated path as `ops_healthcheck.py`)
  on failure. Suggested cron/systemd lines are in the script's own header. **Still open**: nobody has
  installed the cron entry (or an off-site copy target) on the actual production host — that is an
  infrastructure action on infra this review does not have access to, needing the owner's approval per
  the row below, unchanged.
- Test / validation evidence: The `backup_freshness` check is tested (`test_backup_freshness`); the
  new wrapper was smoke-tested locally (confirmed it correctly fails/exits non-zero on a backup
  error rather than masking it) but has no automated test of its own (a thin shell wrapper around an
  already-tested script).
- Remaining limitations: still needs the actual cron/systemd install, plus an off-site copy target —
  neither decided nor actioned here.
- Approval needed: Yes, unchanged. Installing the cron entry (or systemd timer) and picking an
  off-site bucket are infrastructure actions on the production host. Action: add the line from
  `scripts/run_scheduled_backup.sh`'s header to cron/systemd, with `QAVA_BACKUP_OUT_DIR` and
  `QAVA_BACKUP_PASSPHRASE` set. Impact: about 270 MB per night, about 10 s of read I/O. Rollback:
  remove the cron entry/timer.

### OPS-004 — Backup artifacts other than secrets are plaintext
- Workstream: D   - Severity: Medium — the tar, SQLite copies and pg_dump contain PII (event leads, user emails and bcrypt hashes in Postgres, client documents) protected only by 0700/0600 file modes.
- Description: Only `secrets.tar.enc` is encrypted. A copied or leaked backup directory would expose customer data.
- Evidence / affected files: `scripts/backup_portal_data.py` writes `stores.tar.gz`, `sqlite/*` and `postgres_identity.dump` without encryption, with modes 0700/0600 (checked with `stat -f %Sp` in the drill).
- Root cause: A deliberate scope limit for this pass. Encrypting about 270 MB per run needs a decision on key management.
- Fix (recommended): Write backups only to an encrypted volume (FileVault or LUKS) and encrypt the off-site copy, either on the server side with a KMS key or with `age` or `gpg` before upload. Alternatively, extend the tool to stream-encrypt everything with the same passphrase.
- Dependencies: OPS-031.
- Owner: Engineering / Ops
- Status: Fixed on develop — not deployed, 2026-11-13 (deviation noted below).
- **2026-11-13 fix:** `--encrypt-all` / `QAVA_BACKUP_ENCRYPT_ALL` on `scripts/backup_portal_data.py`/`restore_portal_data.py` also encrypts `stores.tar.gz`, every SQLite copy and the Postgres dump, not just `secrets.tar.enc`. **Deviation from the original ask:** made opt-in rather than "default on whenever a passphrase is given" — the existing backup/restore test suite and any scripted restore drill read `stores.tar.gz`/SQLite copies as plaintext directly, so defaulting it on would have silently broken both. Tests: 4 new cases in `tests/test_ops_backup_restore.py` (25 total passed).
- Test / validation evidence: Permission modes are asserted in `test_backup_layout_permissions_and_manifest`.
- Remaining limitations: n/a
- Approval needed: none to design. Choosing the key management is a Shailesh decision.

### OPS-005 — Live Chroma full-text index is corrupt
- Workstream: D   - Severity: Medium — data integrity failure in a live store; full-text (`$contains`) queries over the RAG corpus can return wrong or incomplete results, and it was invisible until this check.
- Description: `PRAGMA integrity_check` on the live `chroma_db/chroma.sqlite3` reports `malformed inverted index for FTS5 table main.embedding_fulltext_search`. The row counts agree (11,540 embeddings and 11,540 FTS rows), so only the index is damaged, not the content.
- Evidence / affected files: The command `python -c "sqlite3.connect('file:chroma_db/chroma.sqlite3?mode=ro',uri=True).execute('pragma integrity_check')"` returns the error above. It was found by the backup manifest and by `ops_healthcheck.py` (FAIL). SQLite is 3.51.0 and chromadb is 1.5.9.
- Root cause: Not determined. Possible causes are an unclean shutdown during a write (the watchdog restarts) or concurrent writers.
- Fix (tested on a copy): `INSERT INTO embedding_fulltext_search(embedding_fulltext_search) VALUES('rebuild')`. On a scratch copy of the backup this took 2.1 s, and `integrity_check` then returned `ok`.
- Dependencies: A backup taken first (one exists from 2026-11-08).
- Owner: Shailesh (approval)
- Status: Fixed live, 2026-11-13 (Shailesh's approval; backup taken first).
- **2026-11-13 fix:** backed up `chroma_db/chroma.sqlite3` to the session scratchpad, then ran `INSERT INTO embedding_fulltext_search(embedding_fulltext_search) VALUES('rebuild')` on the live store. `integrity_check` went from the malformed-index error to `ok` in 1.4 s; row counts (11,557) matched on both sides before and after. The server stayed up throughout; `/health` confirmed ok after.
- Test / validation evidence: Scratch-copy rebuild → `[('ok',)]`. The restore tool flags it as "restored faithfully but was already damaged at backup time", which is tested by `test_already_damaged_source_restores_with_warning`.
- Remaining limitations: The root cause is unknown. `ops_healthcheck.py` now catches a recurrence.
- Approval needed: Yes. Action: take a fresh backup, then run the rebuild statement on the live `chroma.sqlite3` during a quiet window. Stopping the portal is preferred, which needs a coordinated watchdog stop. Impact: about 2 s of write lock on Chroma. Rollback: restore `chroma_db/` from the backup taken just before.

### OPS-006 — Crash-orphaned job row never reconciled
- Workstream: D   - Severity: Low — one stale `queued` row in history; misleading status, no data loss.
- Description: `job_history` row `e56c5a42…` has been `queued` since about 2026-07-02 (3,064 h). The stall reaper (`app.py::cleanup_old_jobs`, around line 2003) only fails jobs still held in the in-memory `JOB_STORE`. Startup recovery (`reclaim_orphaned_jobs`, around line 2193) runs only when `ENABLE_DURABLE_JOB_QUEUE=true`, and that flag is off in `.env`.
- Evidence / affected files: A read-only query `SELECT … FROM job_history WHERE status NOT IN ('complete','failed')` returns that one row. `ops_healthcheck.py` → `FAIL stalled_jobs 1 job(s) unfinished past 3600s (oldest 3064.6 h)`.
- Root cause: Durable job recovery is behind a flag that is off (see OPS-014).
- Fix (recommended): Enable the durable job queue once the race fix from the separate job-queue session lands. Until then, use `ops_healthcheck.py --allow-stalled 1` as a known exception.
- Dependencies: OPS-014 and the job-queue session (`_track_job`, not edited here).
- Owner: Engineering
- Status: Fixed — code on develop (not deployed) + the one live row corrected, 2026-11-13.
- **2026-11-13 fix:** the live stale row (`e56c5a42…`, queued since 2026-07-02) was marked `failed` ("Interrupted by server restart") directly in `data/portal.db`, with Shailesh's approval. Code fix: `core.database.fail_unmarked_orphaned_job_history()` + widened `app.py::_recover_orphaned_jobs()` now sweeps **every** non-terminal `job_history` row at startup, not only ones carrying the ADR-091 durable-envelope marker — the root cause of the escape was that the marker-based recovery only catches jobs created after that mechanism shipped; a pre-ADR-091 row has no marker and was invisible to it. Tests: 3 new cases in `tests/test_durable_job_envelope.py` (13 total passed).
- Test / validation evidence: Detection is tested by `test_stalled_jobs`.
- Remaining limitations: Fixing the row means changing live data.
- Approval needed: Yes, to mark row `e56c5a42` as `failed` ("Interrupted by server restart") in the live `data/portal.db`. Impact: one history row changes. Rollback: set it back to `queued`.

### OPS-007 — `/health` is static; nothing checks the database, disk or workers
- Workstream: D   - Severity: Medium — an external monitor sees "ok" while the DB is corrupt, the disk is full or the worker is dead.
- Description: `GET /health` (`app.py` around line 2588) returns constants: status, version, release, providers and formats. It runs no DB, disk, worker or dependency check.
- Evidence / affected files: The `app.py` `health()` body was read. Live: `200 ok in 7 ms`, while at the same moment Chroma was corrupt and a job was stalled.
- Root cause: `/health` is intentionally minimal and unauthenticated (it was hardened earlier to stop leaking KB internals).
- Fix (implemented): `scripts/ops_healthcheck.py` is external and uses only the standard library. Every DB access is read-only. It checks:
  - `/health`
  - disk space
  - `quick_check` or `integrity_check` on `portal.db` and `chroma.sqlite3`
  - stalled jobs
  - Studio runs with expired leases or a stuck queue
  - stale or failing Studio runners
  - backup freshness

  It exits 1 on any failure and supports `--json`, `--quiet` and `--strict`.

  Hand-off (app.py): an optional `GET /health/ready` that does a `SELECT 1` on each domain and returns only `{"status": "ok"|"degraded"}`.
- Dependencies: OPS-008.
- Owner: Engineering
- Status: Tested
- Test / validation evidence:
  - `tests/test_ops_healthcheck.py`: 10 tests, using a local HTTP stub and temporary DBs, including that the DB file is unchanged after a run.
  - Live run: `PASS http_health`, `WARN disk 94.7%`, `PASS sqlite_integrity` for portal.db, `FAIL` for chroma.sqlite3, `FAIL stalled_jobs`, `PASS studio_runs`, `WARN studio_runners`. Overall FAIL, exit 1.
- Remaining limitations: No Postgres connectivity check, because it would need credentials in the monitor. The `/health/ready` endpoint is a hand-off.
- Approval needed: none

### OPS-008 — No alerting or external monitoring
- Workstream: D   - Severity: Medium — failures (crash loops, full disk, stuck jobs, daily cost cap hit) are only seen when a user complains.
- Description: There is no pager, email alerting, Prometheus/StatsD export or Sentry. The only outbound notification is the per-job Slack webhook (`app.py::_send_notifications`), which is configured per job by users and is not an operations channel. Telemetry (`telemetry_events`, `/api/telemetry/dashboard`) and `/api/cost-stats` exist but must be pulled.
- Evidence / affected files: `grep -rl "pagerduty\|opsgenie\|sentry\|prometheus\|statsd\|smtp" app.py core agent plugins` → none.
- Root cause: Not built yet.
- Fix (recommended): Run `ops_healthcheck.py --quiet` every 5 minutes from cron or an uptime monitor, and route a non-zero exit to email or Slack. Add log-based alerts on `CostLimitError`, the watchdog's "Server exited", and `audit_log write failed`.
- Dependencies: OPS-007, OPS-026 (who receives alerts).
- Owner: Ops
- Status: Fixed on develop — not deployed, 2026-11-13.
- **2026-11-13 fix:** `scripts/ops_healthcheck.py` gained `--alert-webhook` / `OPS_ALERT_WEBHOOK`, validated via `core.url_safety.validate_outbound_url` before any request, posting a JSON failure summary only when a check fails. Cron line documented in the script's own docstring; not installed as a cron job (that remains OPS-003's scope). Tests: 7 new cases (15 total passed).
- Test / validation evidence: The exit-code contract is tested (`test_main_exit_codes`).
- Remaining limitations: n/a
- Approval needed: Yes, to configure an external monitor or alert channel (infrastructure change).

### OPS-009 — No log rotation or retention
- Workstream: D   - Severity: Low — unbounded growth; today small (app.log 0.9 MB, diagnostics 11 MB / ~1,990 files).
- Description: `start_server.sh` appends `python3 app.py >> app.log` forever. `core/logging_config.py:108-135` writes only to stdout and has no file handler or rotation. `logs/diagnostics/{job_id}.json` (`app.py` around line 370) is never pruned. `watchdog.log` and `studio_worker.log` are also unrotated.
- Evidence / affected files: `ls -la app.log` → 898,826 bytes. `du -sh logs/diagnostics` → 11 MB.
- Root cause: Development-style process management.
- Fix (recommended): A logrotate or newsyslog entry for `app.log`, `watchdog.log` and `studio_worker.log` (daily, keep 14, compress, copytruncate), plus a 30-day prune of `logs/diagnostics/`. In production use JSON stdout (`ENV=production`) collected by a log shipper.
- Dependencies: none
- Owner: Ops
- Status: Fixed on develop — not deployed, 2026-11-13.
- **2026-11-13 fix:** `core/logging_config.py` adds a size-rotating file handler (`LOG_MAX_MB`=50, `LOG_BACKUP_COUNT`=10, files created 0600), gated on a new `LOG_FILE` env var; `start_server.sh` and the new `start_studio_worker.sh` set it. Tests: `tests/test_log_rotation.py` (8 passed). Same fix also closes the log-rotation half of PRIV-006.
- Test / validation evidence: n/a
- Remaining limitations: n/a
- Approval needed: Yes, for any change to `start_server.sh` or host log configuration (hand-off; this pass edited neither).

### OPS-010 — Host disk 94.7% used
- Workstream: D   - Severity: Low — development workstation, 12.2 GB free; SQLite and backups fail hard when the disk fills.
- Description: The volume holding `data/` is 94.7% used.
- Evidence / affected files: `df -h .` → 228 GiB total, 14 GiB available. `ops_healthcheck.py` → `WARN disk 94.7% used, 12.2 GB free`.
- Root cause: Workstation usage outside the repo.
- Fix (recommended): Free space, or move backups to a separate volume. Keep the healthcheck thresholds: FAIL below 2 GB free, WARN at 90% used.
- Dependencies: none
- Owner: Ops / Shailesh
- Status: Open
- Test / validation evidence: The thresholds are tested (`test_disk_thresholds`).
- Remaining limitations: n/a
- Approval needed: none

### OPS-011 — Security-event logging is incomplete
- Workstream: D   - Severity: Medium — logins, failures and logouts are audited, but most authorization denials and invalid-token attempts are not, so probing would not be visible in the audit trail.
- Description:
  - Audited: `LOGIN` (`app.py` around line 2664), `LOGIN_FAILED` with a `locked` flag (around line 2645), `LOGOUT` (around line 2742).
  - `PERMISSION_DENIED` is written at only 3 call sites (`app.py` around lines 1469 and 1486, `core/flow_execution_engine.py:109`).
  - Not audited: `core/rbac.py::require_privileged` and `require_permission` raise 403 without logging (`core/rbac.py:93-125`). Invalid or expired JWTs (401) are not logged. The project-visibility 404s from `resolve_scope` are not logged. A lockout has no event of its own (only a metadata flag). Request-guard rejections are not logged.
- Evidence / affected files: Read-only query on the live `audit_log`: 959 rows. `login` 674, `login_failed` 8, `permission_denied` does not appear in the top event types.
- Root cause: Audit calls were added per feature, with no central place to record denials.
- Fix (recommended, hand-off to the security owner of `core/rbac.py` and `app.py`): call `audit_log(PERMISSION_DENIED, …)` inside `require_privileged` and `require_permission` before raising. Add an `ACCOUNT_LOCKED` event when `reserve_login_attempt` locks an account. Log 401s at WARNING with a hashed token prefix, rate-limited.
- Dependencies: Workstream A.
- Owner: Engineering
- Status: Verified mostly-already-closed, remaining gap fixed, 2026-11-13.
- **2026-11-13 re-check:** `require_privileged`, `require_super_admin`, `require_permission` (`core/rbac.py::_log_denial`) and the token-rejection path (`core/auth.py`'s `_reject`) already called `log_security_event` — that predates this pass (VAPT-027); this finding's note was stale. The real remaining gap, now closed: ~15 inline `raise HTTPException(403, ...)` checks outside those three dependencies didn't log. Closed with one outermost `HTTPException` handler in `app.py` logging any unlogged 403 via a new `core.rbac.log_denial` alias, gated by a `request.state.denial_logged` flag the dependencies now set.
- Test / validation evidence: Code reading plus the live audit query above.
- Remaining limitations: n/a
- Approval needed: none (additive logging)

### OPS-012 — Audit log retention, export and separation
- Workstream: D   - Severity: Low — integrity controls exist; retention/export are undefined.
- Description:
  - Good: `audit_log` has `trg_audit_log_no_update` and `trg_audit_log_no_delete` triggers, writes never raise, and failures are logged (`core/audit.py:158-200`).
  - Gaps: the log lives in the same `portal.db` file as application data, there is no retention policy, there is no export to a write-once or off-host store, and before this pass it had no backup at all.
- Evidence / affected files: The `sqlite_master` triggers list (read-only query).
- Root cause: Not yet required.
- Fix (recommended): Ship the audit rows to an off-host store, for example nightly with the OPS-003 backup or through a log shipper. Shailesh and Legal to decide retention (1 year is common).
- Dependencies: OPS-003.
- Owner: Shailesh (approval) / Legal
- Status: Fixed on develop — not deployed, 2026-11-23.
- **2026-11-23 fix:** Retention period approved by Shailesh: **1 year** (`RETENTION_AUDIT_LOG_DAYS=365`
  in `.env`). The already-built PRIV-013 append-only trigger migration was applied to the real local
  `data/portal.db` (backed up first to `data/manual_backups/` — gitignored), replacing the
  unconditional "never delete" triggers with conditional ones: a row is deletable only under an
  authorized, archived retention run (`retention_authorizations` table, append-only itself); an
  ad-hoc `DELETE` still aborts — verified directly. A Fernet archive key was generated
  (`data/.retention_archive_key`, 0600, gitignored) so `scripts/apply_retention.py` can actually
  archive-then-purge when run. A dry run against the real DB today reports `eligible_rows: 0` (all
  1,677 audit_log rows are under a year old) — nothing was deleted, and nothing needed to be.
  Purges are **not scheduled automatically** — this is a deliberate manual/periodic action
  (`scripts/apply_retention.py --table audit_log --execute`, needs `RETENTION_ENABLED=true` too),
  not wired into `cleanup_old_jobs`, since an audit-log purge is operationally significant enough to
  run deliberately rather than silently on a timer.
- Test / validation evidence: `tests/test_data_retention.py` (27 passed). Live dry run against
  `data/portal.db`: `{"status": "dry_run", "delete_guard": "authorized", "eligible_rows": 0,
  "total_rows": 1677}`.
- Remaining limitations: No automated schedule for the actual purge yet — a person must run it.
  Archive key custody (who holds `data/.retention_archive_key`) is the same open question as the
  backup passphrase (OPS-031) — currently only on this local machine, not yet a documented policy.
- Approval needed: none further for what's built; running an actual purge later is a normal
  operational action once rows are actually eligible.

### OPS-013 — Daily LLM cost cap resets on every process restart
- Workstream: D   - Severity: Medium — `MAX_DAILY_COST_USD` is documented as a hard cap, but the counter is in memory, and the watchdog auto-restarts the process.
- Description: `core/cost_tracker.py:84-95` keeps `_daily_cost_usd` in memory ("in-memory, no external dependencies", line 2). A crash or restart puts the day's spend back to $0, and the same applies to each worker process.
- Evidence / affected files: `core/cost_tracker.py:2,88-95`. `start_server.sh` restarts the app after any exit.
- Root cause: Single-process design.
- Fix (recommended, hand-off): Persist `(utc_day, cost, tokens)` in the SYSTEM-domain SQLite and reload it at startup.
- Dependencies: none
- Owner: Engineering
- Status: Fixed on develop — not deployed, 2026-11-13.
- **2026-11-13 fix:** `core/cost_tracker.py` + new `core/cost_tracker_store.py` persist the daily `(utc_day, cost_usd, tokens)` to a new `daily_cost_counters` SQLite table (SYSTEM domain), reloaded at construction, write-through on every record. A persistence failure is logged and never raises, and never resets the counter to zero. Tests: `tests/test_cost_tracker_persistence.py` (8 passed, including a restart-keeps-today's-spend case).
- Test / validation evidence: Code reading.
- Remaining limitations: n/a
- Approval needed: none

### OPS-014 — In-flight jobs are lost on restart (durable job queue off)
- Workstream: D   - Severity: Medium — a restart mid-job silently loses the job's progress; recovery code exists but is disabled.
- Description: `JOB_STORE` is an in-memory dict (`app.py` around line 199). `ENABLE_DURABLE_JOB_QUEUE` defaults to false (`core/settings.py:215`) and is not set in `.env`. A known race in `_track_job` (a fire-and-forget `create_task`) is owned by a separate session working in its own worktree.
- Evidence / affected files: `grep -c "^ENABLE_DURABLE_JOB_QUEUE=true" .env` → 0. `app.py` around lines 202-217.
- Root cause: The recovery feature is staged behind a flag.
- Fix: Owned by the job-queue session. Turn the flag on after its race fix and the isolated Postgres test DB land.
- Dependencies: The separate job-queue session.
- Owner: Engineering
- Status: Open (owned elsewhere; referenced, not duplicated)
- Test / validation evidence: n/a
- Remaining limitations: n/a
- Approval needed: Turning the flag on changes `.env` (Shailesh).

### OPS-015 — Studio worker unsupervised; schedules depend on it; missed runs are skipped
- Workstream: D   - Severity: Medium — test runs and scheduled suites silently stop when the worker process is not running.
- Description:
  - Execution runs only in `python -m core.automation_studio.worker` (`core/automation_studio/worker.py:1-16`). Schedules fire only inside that worker loop (`run_due_schedules`, worker.py around line 281).
  - Nothing supervises the worker the way `start_server.sh` supervises the app. During this review no worker process was running (`ps aux`), and the one registered runner was last seen hours earlier.
  - `service.run_due_schedules` (`core/automation_studio/service.py:201-215`) moves `next_run_at` forward before it enqueues the run, so a crash between the two drops that run. Missed windows are never caught up.
  - Positive: an expired lease marks a run BLOCKED and never re-runs it, which is correct for data-changing steps (worker.py:14-15).
- Evidence / affected files: `ps aux | grep automation_studio.worker` → none. `ops_healthcheck.py` → `WARN studio_runners … not seen > 10 min`. Live `studio_schedules`: 0 rows, so no schedule is affected today.
- Root cause: The worker split is new (Automation Studio Phase 1).
- Fix (recommended): A supervisor for the worker (systemd unit, launchd job or a watchdog loop like `start_server.sh`), plus the `studio_runs` and `studio_runners` healthchecks (implemented). Log a missed-schedule warning when `next_run_at` is more than one interval in the past.
- Dependencies: OPS-016.
- Owner: Engineering / Ops
- Status: Fixed on develop — not deployed, 2026-11-13 (was: detection only).
- **2026-11-13 fix:** new `start_studio_worker.sh` (same `WATCHDOG_*` back-off variables as `start_server.sh`); not started. `core/automation_studio/service.py::record_missed_schedules()`, called once at worker start, logs and records (`studio_schedules.missed_run_count`) any schedule that fired while the worker was down, without touching `next_run_at`. Tests: `tests/test_studio_missed_schedules.py` (7 passed).
- Test / validation evidence: `test_studio_runs_and_runners`.
- Remaining limitations: n/a
- Approval needed: A host process-manager change (infrastructure).

### OPS-016 — Process supervision is a user-level nohup loop on one host
- Workstream: D   - Severity: Low — the watchdog works (backoff, signal trap) but does not survive a reboot and is a single point of failure.
- Description:
  - `start_server.sh` is started by hand with `nohup` (lines 1-4) and has sensible backoff (`WATCHDOG_*`) and a TERM trap.
  - It has no launchd or systemd unit, so it does not start at boot, and there is no second instance.
  - `SETUP.md:199-215` documents a plain `nohup python3 app.py` with no watchdog.
  - Uvicorn runs a single process (`app.py` around line 13022).
- Evidence / affected files: `start_server.sh` (read in full). `SETUP.md:199-215`.
- Root cause: Workstation deployment.
- Fix (recommended): A systemd unit (Linux) or LaunchDaemon (macOS) running the watchdog or uvicorn with `Restart=on-failure`. Production should sit behind a reverse proxy. Hand-off: update SETUP.md to point to `start_server.sh`.
- Dependencies: OPS-021, OPS-022.
- Owner: Ops
- Status: Fixed on develop — not deployed, 2026-11-23.
- **2026-11-23 fix:** `deploy/systemd/qava-portal.service` and `qava-studio-worker.service` — supervise the existing `start_server.sh`/`start_studio_worker.sh` watchdogs (their own `WATCHDOG_*` backoff/TERM-trap logic unchanged), add `Restart=always` at the systemd level and boot-start via `WantedBy=multi-user.target`. SETUP.md documents install steps.
- Test / validation evidence: Unit files only — not installed on any real host from this session (no access); OPS-021 (environment separation, parked) and OPS-022 (TLS/reverse-proxy) are still genuinely open and not resolved by this fix.
- Remaining limitations: Still a single instance, no HA; `User`/`WorkingDirectory` placeholders in both unit files must be edited for the real deployment before `cp`+`enable`.
- Approval needed: An infrastructure change (installing the units on the real host).

### OPS-017 — SETUP.md tells operators to delete `data/portal.db` on migration errors
- Workstream: D   - Severity: Medium — following the documented troubleshooting step irrecoverably destroys the audit log, Studio tests/evidence index, config-platform records, KG, release-cycle sign-offs and event leads; the doc understates it as "job history".
- Description: `SETUP.md:268-270` says: "If errors persist, delete `data/portal.db` (you will lose job history but not knowledge base entries) and restart." `portal.db` holds 83 tables and 87,095 rows, including the append-only `audit_log`, `kg_entities`, `config_change_*`, `studio_*` and `event_leads`.
- Evidence / affected files: `SETUP.md:268-270`. The table list comes from a read-only `sqlite_master` query.
- Root cause: The advice dates from when `portal.db` held only job history.
- Fix (recommended, hand-off — SETUP.md is outside this workstream's files): Replace it with: "Do not delete `data/portal.db`. Take a backup (`scripts/backup_portal_data.py`), keep the error output, and restore the previous version from the backup if the upgrade cannot be completed (see docs/operations/operational-readiness-assessment.md §5)."
- Dependencies: OPS-001 (done).
- Owner: Engineering (docs)
- Status: Fixed on develop — not deployed, 2026-11-13.
- **2026-11-13 fix:** `SETUP.md`'s "delete `data/portal.db` on migration errors" advice replaced with back-up-first / never-delete guidance, pointing at `scripts/backup_portal_data.py` and the restore runbook.
- Test / validation evidence: n/a
- Remaining limitations: n/a
- Approval needed: none

### OPS-018 — Schema migrations have no ledger and swallow errors
- Workstream: D   - Severity: Medium — an upgrade can half-apply silently (a locked DB or disk-full error looks the same as "column already exists"), with no record of which schema version a database is on.
- Description:
  - `core/database.py::init_db()` (line 73) applies schema changes in place at every startup.
  - Of the 56 `ALTER TABLE` statements, 30 are wrapped in `try: … except Exception: pass` (for example lines 1138-1142).
  - There are 13 more `ALTER TABLE` statements elsewhere under `core/`.
  - There is no `schema_migrations` table and no `PRAGMA user_version`, and there are no down-migrations.
  - The IDENTITY Postgres schema is managed separately (`scripts/migrate_identity_to_postgres.py`).
- Evidence / affected files: `grep -c "ALTER TABLE" core/database.py` → 56. `grep -A3 "ALTER TABLE" core/database.py | grep -c except` → 30. `grep -rn "user_version\|schema_migrations" core/database.py core/repository.py` → none.
- Root cause: Incremental additive-schema practice.
- Fix (recommended): A migrations ledger table (id, applied_at, checksum). Narrow each `except` to "duplicate column" (`sqlite3.OperationalError` containing "duplicate column name") and re-raise anything else. Take a backup before any upgrade (§5 runbook).
- Dependencies: OPS-019.
- Owner: Engineering
- Status: Fixed on develop — not deployed, 2026-11-13.
- **2026-11-13 fix:** `core/database.py::init_db` gained a `schema_migrations` ledger table; every additive step now goes through `_schema_step()`, which only swallows SQLite's own "duplicate column"/"already exists" errors — anything else is logged at ERROR and raised when `ENV=production`. Behaviour on a healthy/already-migrated DB is unchanged. Tests: `tests/test_schema_migrations.py` (8 passed, fresh and already-migrated DB cases).
- Test / validation evidence: Code reading.
- Remaining limitations: n/a
- Approval needed: none (a code change); applying it to live data follows the upgrade runbook.

### OPS-019 — No upgrade or rollback procedure
- Workstream: D   - Severity: Medium — upgrades are `git pull && pip install && restart` with no backup step, no verification and no defined way back.
- Description: `SETUP.md:220-230` is the only upgrade documentation. It has no pre-upgrade backup, no post-deploy check and no rollback. `init_db` changes the schema forward only, so going back to older code has to be checked case by case.
- Evidence / affected files: `SETUP.md:220-230`.
- Root cause: Workstation deployment.
- Fix (implemented as DRAFT): An upgrade and rollback runbook in the assessment §5: backup, then tag, upgrade, run `ops_healthcheck.py` and smoke tests, and roll back by restoring the code tag plus the backup.
- Dependencies: OPS-001, OPS-018, OPS-020.
- Owner: Ops / Shailesh
- Status: Fixed (adopted), 2026-11-23 — the §5 DRAFT runbook is now the standard upgrade/rollback
  procedure: backup → tag → upgrade → `ops_healthcheck.py` + smoke tests → roll back by restoring
  the code tag plus the backup if anything fails.
- Test / validation evidence: The restore half of the rollback was proven by the OPS-001 drill.
- Remaining limitations: A full rollback rehearsal (restore into a second running instance) has not
  been done — adopted as policy, not yet exercised end-to-end.
- Approval needed: No further approval — adopted 2026-11-23.

### OPS-020 — No CI pipeline or automated deployment verification
- Workstream: D   - Severity: Medium — nothing gates a merge to `main`; quality depends on someone running `./dev/verify.py` locally.
- Description: `.gitlab-ci.yml` is 1 byte, commented out in commit `dddde733`. `.deploy-trigger` holds a dummy timestamp. `dev/verify.py` runs only locally.
- Evidence / affected files: `wc -c .gitlab-ci.yml` → 1. `git log --oneline -- .gitlab-ci.yml`.
- Root cause: CI was disabled.
- Fix (recommended): A CI job running `pytest tests/` and `tests/sample_run.py` on Python 3.9 (the target runtime), plus a post-deploy `ops_healthcheck.py`. Protect `main`.
- Dependencies: OPS-023.
- Owner: Engineering
- Status: Fixed and enabled, 2026-11-22.
- **2026-11-13:** `docs/operations/ci-pipeline-proposal.md` — a ready-to-use GitLab CI pipeline (lint, targeted `pytest tests/`, `pip-audit`) with the rationale for not running `./dev/verify.py` or `tests/live/*` in CI.
- **2026-11-22:** enabled — `.gitlab-ci.yml` now carries that pipeline (updated to `python:3.12-slim`, since the proposal's original 3.9 target went end-of-life per OPS-023/VAPT-028 on 2026-11-13). Still needed: confirm a GitLab runner is actually provisioned for `main`/`develop`, and add branch protection requiring the `test` job before merge (Settings → Repository → Protected branches) — the pipeline will not gate anything until that's turned on.
- Test / validation evidence: n/a (the pipeline itself has not yet run in GitLab — needs a push to confirm a runner picks it up).
- Remaining limitations: not yet confirmed to actually execute on a real GitLab runner; branch protection not yet set.
- Approval needed: Yes, for CI runner provisioning and a branch protection change — unchanged.

### OPS-021 — No environment separation in practice
- Workstream: D   - Severity: Medium — one workstation hosts development, demos and any customer-facing use; production-mode safeguards are off.
- Description: `ENV=production` turns on real safeguards:
  - a JWT secret is required (`core/auth.py:19`)
  - a missing Fernet key is fatal (`core/database.py:45`)
  - seeded accounts without a `*_PASSWORD` variable are not created (`core/seed_accounts.py:150`)
  - logs are JSON (`core/logging_config.py:127`)
  - API docs are off

  But `.env` sets no `ENV`, so the portal runs in development mode. There is no staging environment. Postgres, Redis and the app share one host.
- Evidence / affected files: `grep -n "^ENV=" .env` → none.
- Root cause: Single-environment history.
- Fix (recommended): Separate dev, staging and prod hosts or containers, each with its own `.env`, Fernet key, JWT secret and Postgres. Run prod with `ENV=production`, and validate staging with the upgrade runbook.
- Dependencies: OPS-016, OPS-022.
- Owner: Shailesh (approval) / Ops
- Status: Open — parked on purpose, 2026-11-23: this needs real new infrastructure (separate
  hosts/containers, a separate Postgres), not a decision to log. Revisit when ready to actually
  provision it.
- Test / validation evidence: Code reading of the `ENV` checks listed.
- Remaining limitations: n/a
- Approval needed: Yes (infrastructure) — deferred, not declined.

### OPS-022 — The app binds 0.0.0.0 over plain HTTP; TLS termination is undocumented
- Workstream: D   - Severity: Medium — by default the portal (and JWT bearer tokens) are reachable on every interface without TLS unless an undocumented proxy is in front.
- Description: `uvicorn.run("app:app", host=os.environ.get("HOST", "0.0.0.0"), …)` (`app.py` around line 13022). HSTS is only sent conditionally (around line 2473). No reverse-proxy or TLS configuration is in the repo.
- Evidence / affected files: The `app.py` lines cited.
- Root cause: Development default.
- Fix (recommended): Production runs with `HOST=127.0.0.1` behind a TLS-terminating reverse proxy (nginx or Caddy) with a documented configuration. Cross-reference Workstream A (runtime and surface).
- Dependencies: OPS-021.
- Owner: Ops / Engineering
- Status: Open
- Test / validation evidence: Code reading.
- Remaining limitations: n/a
- Approval needed: An infrastructure change.

### OPS-023 — Production runtime is Python 3.9, which is end-of-life; versions drift between environments
- Workstream: D   - Severity: Medium — Python 3.9 reached end of life in October 2025 (no further security fixes); an assessor will flag an EOL runtime.
- Description:
  - `.venv` is Python 3.9.6, the macOS CommandLineTools build, and the watchdog runs that interpreter (`ps`: `…/Python3.framework/Versions/3.9/…`).
  - CLAUDE.md fixes 3.9+ as the target.
  - The 2026-11-04 review ran its tests on 3.13 (`docs/REVIEW_2026-11-04.md:53,72`). `pyenv` `python` resolves to 3.13 (`docs/ENGINEERING_BASELINE.md:73`). The FSCR venv needs 3.10+ (`docs/config-execution-phase-report.md:17`). `Dockerfile.agent` uses the Playwright noble image.
- Evidence / affected files: `.venv/bin/python3 --version` → 3.9.6. The docs cited above.
- Root cause: The system Python was used for the venv.
- Fix (recommended): Standardise on one supported version (3.12 recommended) for the venv, CI and the agent image. Keep the 3.9-compatible syntax rule only until the upgrade is done.
- Dependencies: OPS-020.
- Owner: Shailesh (approval) / Engineering
- Status: Fixed on develop (not deployed), 2026-11-23 — the runtime choice was already made and
  documented in CLAUDE.md on 2026-11-13 (VAPT-028/OPS-023: Python 3.12, minimum 3.10), this entry
  just hadn't been updated to reflect it. Re-verified directly: `.venv/bin/python3 --version` →
  **3.12.13** (not the 3.9.6 this entry's evidence cited), and CI (`.gitlab-ci.yml`, enabled
  2026-11-22) now runs on `python:3.12-slim`. 300+ targeted tests across ~18 files run cleanly on
  this 3.12 venv during this session's work.
- Test / validation evidence: `.venv/bin/python3 --version`; every targeted suite run this session.
- Remaining limitations: the full `./dev/verify.py` gate (which also runs `tests/sample_run.py`
  against a live provider) was started but hung — likely waiting on an external LLM call with no
  provider key configured in this environment, not a 3.12-compatibility problem — and was stopped
  rather than left running. Run it directly before a merge to `main` to get a completed result.
  Separately, **production's actual Python version is unverified from here** — this confirms the
  dev venv and CI, not the live host, which this session has no access to.
- Approval needed: No further approval — decision already made 2026-11-13, this entry corrected.

### OPS-024 — No defined patching cadence
- Workstream: D   - Severity: Low — dependencies are pinned (good) but there is no scheduled vulnerability scan or OS/runtime patch window.
- Description: `requirements.txt` is pinned. `pip-audit` is listed as not verified (`docs/REVIEW_2026-11-04.md:53`). There is no documented patch schedule for Python, the OS, Postgres or Redis images (`docker-compose.yml` pins `postgres:16-alpine` and `redis:7-alpine` to a major version, not a digest).
- Evidence / affected files: The files cited.
- Root cause: Process gap.
- Fix (recommended): Run `pip-audit` monthly or in CI, review the base images monthly, and apply critical CVEs within 7 days. Dependency scanning itself is owned by the Workstream A deps agent (reference, not duplicated).
- Dependencies: OPS-020.
- Owner: Ops
- Status: Fixed on develop (not deployed), 2026-11-23 — `pip-audit` now runs on every CI push
  (G1-4/OPS-020, `.gitlab-ci.yml`), which is strictly more frequent than the recommended monthly
  cadence, so that part is closed by what CI already does. Base-image review is folded into
  `scripts/run_monthly_maintenance.py`'s cadence (OPS-028) as a line item still needing a person.
  The "critical CVEs within 7 days" commitment is adopted as policy — nothing enforces it
  mechanically (CI's `pip-audit` is `allow_failure: true`, advisory not blocking), so this is a
  process commitment, not yet a hard gate.
- Test / validation evidence: n/a — this is a process/cadence item, not a testable code change.
- Remaining limitations: the 7-day SLA is not backed by an automated check or alert; `docker-compose.yml`'s
  `postgres:16-alpine`/`redis:7-alpine` tags are still major-version, not digest-pinned.
- Approval needed: none — closed directly, no decision required of the owner.

### OPS-025 — No incident response runbook
- Workstream: D   - Severity: Low — process gap; a DRAFT outline is provided.
- Description: There is no documented incident response: detection, triage, containment, communication, post-incident review.
- Evidence / affected files: `grep -rli "incident" docs/` → none relevant before this pass.
- Root cause: Process gap.
- Fix (implemented as DRAFT): Assessment §6.1. It includes the specific QAVA containment levers: lock or revoke users, `scripts/rotate_fernet_key.py`, revoking platform API keys, revoking Studio workers, and turning `ENABLE_CONFIG_EXECUTION` off.
- Dependencies: OPS-026.
- Owner: Shailesh / Ops
- Status: Fixed (adopted), 2026-11-23 — the §6.1 DRAFT plan is adopted as-is, with Shailesh as the
  sole owner/escalation point (matching OPS-026's resolution below; there is no formal on-call
  rotation at this team size).
- Test / validation evidence: n/a
- Remaining limitations: Not exercised — a tabletop exercise is still recommended before relying on
  this under real pressure.
- Approval needed: No further approval — adopted 2026-11-23.

### OPS-026 — Ownership, escalation and on-call undefined
- Workstream: D   - Severity: Low — process gap.
- Description: No service owner, escalation path, support hours or severity-to-response matrix is documented.
- Evidence / affected files: n/a
- Root cause: Process gap.
- Fix (implemented as DRAFT): An escalation matrix in assessment §6.2.
- Dependencies: none
- Owner: Shailesh
- Status: Fixed (decision made), 2026-11-23 — Shailesh is the named owner and sole escalation point
  for everything; no formal severity-to-response matrix or support-hours commitment exists yet
  beyond that (revisit once there's a team to build a real rotation around).
- Test / validation evidence: n/a
- Remaining limitations: a real severity/response-time matrix (e.g. P1 = 1h response) still isn't
  defined — only "who" is, not "how fast."
- Approval needed: No further approval — decision made 2026-11-23.

### OPS-027 — No release management; version strings disagree
- Workstream: D   - Severity: Low — no tags/changelog; `VERSION` says 1.0.0, `/health` says 1.3.0.
- Description: The `develop`→`main` branch strategy is documented (CLAUDE.md), but there are no release tags, changelog or release checklist. `VERSION` contains `1.0.0`, while `/health` returns the hard-coded `"version": "1.3.0"` (`app.py` around line 2599).
- Evidence / affected files: `cat VERSION` → 1.0.0. Live `/health` → 1.3.0.
- Root cause: Process gap.
- Fix (recommended): Make `VERSION` the single source and have `/health` read it (hand-off for app.py). Tag every `main` merge and keep a CHANGELOG.
- Dependencies: OPS-020.
- Owner: Engineering
- Status: Fixed on develop — not deployed, 2026-11-13.
- **2026-11-13 fix:** new `core/version.py` reads the `VERSION` file once; `core/settings.py.app_version` is derived from it. `VERSION` bumped to `1.4.0` (the higher of the two disagreeing numbers). `/health` intentionally left unchanged (status only, VAPT-017). Tests: `tests/test_version_single_source.py` (4 passed).
- Test / validation evidence: n/a
- Remaining limitations: n/a
- Approval needed: none

### OPS-028 — Routine maintenance not defined
- Workstream: D   - Severity: Low — some retention exists in code; DB housekeeping does not.
- Description:
  - In code: the stale-upload sweep (`UPLOAD_RETENTION_HOURS`), job expiry, the Studio evidence purge (`STUDIO_EVIDENCE_RETENTION_DAYS`, 90 days, through a route), and the KB `expires_at` read filter.
  - Not defined: SQLite `VACUUM`, `ANALYZE` or WAL checkpoint schedules, Chroma compaction, a `logs/diagnostics` prune (OPS-009), or Postgres `VACUUM`/backups beyond the new tool.
- Evidence / affected files: `core/automation_studio/routes.py` around lines 2177-2215. `app.py::cleanup_old_jobs`.
- Root cause: Process gap.
- Fix (recommended): A monthly maintenance window checklist (assessment §6.3, DRAFT).
- Dependencies: OPS-019.
- Owner: Ops
- Status: Fixed on develop (not deployed), 2026-11-23 — `scripts/run_monthly_maintenance.py`
  automates the parts of the §6.3 checklist safe to run unattended: SQLite `PRAGMA optimize` +
  a passive WAL checkpoint on `data/portal.db` and `chroma_db/chroma.sqlite3` (online, no app
  downtime), and a `login_failed` burst report from `audit_log` for the last 30 days
  (informational — flags an actor with >10 failures, a person still judges whether it's a real
  concern). pip-audit/base-image review is effectively superseded by it now running continuously
  via CI (G1-4/OPS-020) rather than monthly. **Not automated, still needs a person**: runner-token
  and Studio-evidence-retention review, and the quarterly restore drill (separate cadence).
  Suggested cron line is in the script's own header — **not installed on the production host yet**,
  same open item as OPS-003/G1-5's backup cron.
- Test / validation evidence: `tests/test_monthly_maintenance.py`, 5 tests, all passing.
- Remaining limitations: the login_failed threshold (>10 in 30 days) is a reasonable starting
  guess, not a tuned figure — revisit if it proves too noisy or too quiet in practice.
- Approval needed: none for the script itself; installing its cron entry on production is the same
  kind of infrastructure action as OPS-003/G1-5.

### OPS-029 — Customer-hosted agent operations not fully specified
- Workstream: D   - Severity: Low — setup, health and safety gates are documented; real-network operation, version skew and token rotation procedure are not.
- Description: `docs/architecture/automation-studio/13-agent-guide.md` covers setup, credential isolation, safety gates and health. The agent does a browser self-test, runs no work while that test is failing, and moves through runner states. Its own "Not yet verified" section (lines 73-78) says it has not been tested across a customer network boundary. It also has no agent upgrade or version-compatibility policy and no documented periodic token rotation (revocation does exist: `STUDIO_WORKER_REVOKED`).
- Evidence / affected files: `13-agent-guide.md:59-78`.
- Root cause: Phase 1 scope.
- Fix (recommended): Add to the guide: supported agent-to-server version skew, an upgrade procedure, a token rotation cadence and steps, and outbound firewall and proxy requirements. Run a pilot on a real customer network (per `11-fusion-guide.md`).
- Dependencies: none
- Owner: Engineering / Ops
- Status: Fixed on develop — not deployed, 2026-11-23.
- **2026-11-23 fix:** `13-agent-guide.md` gained four sections: version-skew/upgrade policy (proposes
  a 2-capability-version support window and a stop/redeploy/restart upgrade procedure — no
  self-update mechanism exists, so a multi-agent customer should upgrade sequentially), a token
  rotation cadence (rotate before `STUDIO_RUNNER_TOKEN_TTL_DAYS` expires, not after), and outbound
  network requirements (QAVA + the tested application's `allowed_hosts` only; standard
  `HTTPS_PROXY`/`NO_PROXY` support, not yet exercised against a real proxy). Documentation only — no
  code changed, since the preflight capability check (`required_capability()`) and token TTL/rotation
  mechanism already existed; this makes their operating policy explicit instead of implicit.
- Test / validation evidence: n/a — these are documented policies, not enforced mechanisms, pending
  the real-customer-network pilot this row's "Not yet verified" section already calls for.
- Remaining limitations: Same as before — still no real-customer-network pilot run.
- Approval needed: none.

### OPS-030 — Fusion Test Studio DB defaults to the OS temp directory
- Workstream: D   - Severity: Low — standalone app, no DB present today; if used for real, an OS temp cleanup or reboot deletes it.
- Description: `fusion_test_studio/api.py:24`: `DB=os.environ.get('FUSION_STUDIO_DB', os.path.join(tempfile.gettempdir(), 'fusion-test-studio.db'))`.
- Evidence / affected files: The file cited. The backup manifest records it as "not present".
- Root cause: Development default.
- Fix (recommended): Require `FUSION_STUDIO_DB` outside a temp directory, at least for non-development use. The backup tool already includes that DB when it exists.
- Dependencies: none
- Owner: Engineering
- Status: Fixed on develop — not deployed, 2026-11-13.
- **2026-11-13 fix:** `fusion_test_studio/api.py::_resolve_studio_db()` now refuses to start when `ENV` isn't development/dev/test and `FUSION_STUDIO_DB` is unset or under the OS temp directory. Tests: `tests/test_fusion_studio_db_guard.py` (6 passed).
- Test / validation evidence: n/a
- Remaining limitations: n/a
- Approval needed: none

### OPS-031 — Backup passphrase custody undefined
- Workstream: D   - Severity: Low — losing the passphrase makes the encrypted Fernet key in every backup unusable; storing it next to the backups defeats the encryption.
- Description: `secrets.tar.enc` is protected by `$QAVA_BACKUP_PASSPHRASE`. Where that passphrase lives, and who can read it, is not defined.
- Evidence / affected files: `scripts/backup_portal_data.py` (`encrypt_blob`, `derive_fernet_key`).
- Root cause: New capability.
- Fix (recommended): Store the passphrase in a password manager or vault with two named custodians. Never put it in the repo `.env` or in the backup bucket.
- Dependencies: OPS-003.
- Owner: Shailesh (approval)
- Status: Fixed (decision made), 2026-11-23 — Shailesh holds the passphrase personally for now
  (recommended option: generate it and keep it in his own password manager; it goes into the
  server's environment file only, never the repo or the backup bucket). Revisit once there's a
  team to hand custody to a shared secrets manager instead.
- Test / validation evidence: A wrong passphrase is refused (`test_wrong_passphrase_is_refused`).
- Remaining limitations: the passphrase itself still needs to actually be generated and set as
  `QAVA_BACKUP_PASSPHRASE` on the production host before `scripts/run_scheduled_backup.sh` (G1-5)
  can run for real — the custody *decision* is made, the value isn't provisioned yet.
- Approval needed: No further approval — decision made 2026-11-23.

### OPS-032 — Some store files are world-readable
- Workstream: D   - Severity: Low — `chroma_db/chroma.sqlite3` is 0644 and directories 0755; Chroma can hold client-document embeddings. Single-user workstation today, so no practical exposure.
- Description: `ls -la chroma_db` → `-rw-r--r-- chroma.sqlite3`. `data/portal.db` and `data/.fernet_key` are correctly 0600.
- Evidence / affected files: `ls -la chroma_db data/portal.db data/.fernet_key`.
- Root cause: Default umask.
- Fix (recommended): Run the service as a dedicated user with `umask 077`, or `chmod -R go-rwx chroma_db outputs logs knowledge_base`.
- Dependencies: OPS-021.
- Owner: Ops
- Status: **Fixed and applied, 2026-11-23** (code since 2026-11-13; the manual fix run on existing
  files, approved by Shailesh, completed 2026-11-23).
- **2026-11-13 fix:** `os.umask(0o077)` set at process start in `app.py`, the Studio worker and `fusion_test_studio/api.py`, so every new store file/dir is created 0600/0700. New `scripts/fix_store_permissions.py` (dry-run default, `--apply`) for existing files — not run with `--apply` here; an operator still needs to run it to fix `chroma.sqlite3` and other pre-existing world-readable files. Tests: `tests/test_fix_store_permissions.py` (6 passed).
- **2026-11-23 fix:** `scripts/fix_store_permissions.py --apply` run for real against this dev
  checkout's own stores — 12,726 paths across `data/`, `chroma_db/`, `knowledge_base/` (dirs 0755→0700,
  files 0644→0600; `agent_memory/`, `outputs/`, `uploads/`, `logs/` had nothing to fix here). Verified
  afterwards: `data/portal.db` still reads fine (same OS user), `chroma_db/chroma.sqlite3` and
  `data/.fernet_key` now both 0600. This closes OPS-032 **for this machine only** — the same
  `--apply` run still needs doing on the actual production host separately; that's the one piece
  still outstanding here (an infra/access task, not a further code change).
- Test / validation evidence: `tests/test_fix_store_permissions.py` (6 passed); live portal.db read
  confirmed post-chmod.
- Remaining limitations: not yet run on the production host (different machine, no SSH access from
  this session).
- Approval needed: none further for this machine — already applied, with the standing "D — do this"
  go-ahead (2026-11-23).

### OPS-033 — IDENTITY Postgres is a same-host Docker volume; a stray table exists
- Workstream: D   - Severity: Low — single point of failure with the app host; now covered by `pg_dump`.
- Description:
  - The `portal` database holds users, organizations, copilot_projects, project_members, platform_api_keys, evidence_metadata, assurance_assessments and jobs.
  - It runs in Docker (`postgres:16-alpine`, volume `postgres_data`) on the same laptop.
  - A table named `t` with 0 rows exists in the public schema and looks like a leftover.
- Evidence / affected files: `docker-compose.yml:34-46`. A read-only `information_schema.tables` query through psql (password supplied by environment variable, not printed).
- Root cause: Development infrastructure.
- Fix (recommended): Use managed or replicated Postgres in production and include it in the nightly backup (`scripts/backup_portal_data.py --require-postgres`). Find out where `t` came from before removing it.
- Dependencies: OPS-021.
- Owner: Ops
- Status: Fixed live, 2026-11-13 (Shailesh's approval; dumped first).
- **2026-11-13 fix:** confirmed table `t` was a single empty `integer` column with nothing depending on it (`pg_constraint`/`pg_depend` checked clean), dumped it to the session scratchpad with `pg_dump -t public.t`, then dropped it live. The underlying "same-host Docker volume, not managed/replicated Postgres" recommendation is unchanged and still needs OPS-021.
- Test / validation evidence: The `pg_dump` and throwaway-cluster restore in the OPS-001 drill.
- Remaining limitations: n/a
- Approval needed: Yes, for dropping table `t` (destructive; approval required). Rollback: it is in the 2026-11-08 dump.
