# Privacy and Data Governance Tracker (Workstream B)

Owner: Workstream B (privacy and data governance). Started 2026-11-08. ID range PRIV-001..PRIV-049.

**This tracker does not claim GDPR (or any other) compliance.** It records technical controls that exist or
were added, technical gaps, and the legal, contractual and organisational items that only Legal and Shailesh can
close (DPA, lawful basis, RoPA, DPIA, sub-processor list, retention schedule approval, DSAR process, privacy
notice wording). Those are marked **Owner: Legal / Shailesh** and are not engineering deliverables.

Status vocabulary: Open → In Progress → Fixed → Tested → Verified. "Verified" is set only by the coordinator.
App line numbers are approximate: `app.py` and `core/database.py` were being edited in parallel when this was written.
Function names are the stable reference.

**Update 2026-11-13 (coordinator pass):** engineering-half fixes landed on `develop` for PRIV-021,
PRIV-022, PRIV-006 (code half), PRIV-007, PRIV-008, PRIV-009 (mechanism, unset by default),
PRIV-010 (mechanism, unset by default), PRIV-004/005 (engineering half). Combined targeted suite
(490 tests, including this tracker's new test files) passes; merged via per-commit cherry-pick
after an earlier merge attempt silently dropped real fix content without flagging a conflict —
caught by diffing the file tree against the source branch, not by trusting a "clean" merge.
PRIV-028 was explicitly left untouched (PRIV-013 is not yet approved). Every item with a
Legal/Shailesh or Ops dependency is unchanged — see each row.

## Summary

**Updated 2026-11-24** — Status column re-synced against each row's own detail section below (one
row, PRIV-013, had gone stale since its 2026-11-23 update). Added the **Why** column: filled only for
a row that is not fully closed (Open, In Progress, partial/"mechanism only", or a hand-off nobody has
picked up yet) — left blank for anything Fixed/Tested/Verified/Reference with no further action
pending. "Why" names the blocker, not a plan — see each row's own section for the fix detail.

**Same day, later pass:** PRIV-028 closed — `init_db()` now creates fresh databases with the
already-approved PRIV-013 conditional triggers directly, no separate migration needed per
environment. See that row's own section for detail and test evidence.

**Same day, later pass still:** PRIV-003 decided (Shailesh: an admin-configured platform key is
itself the approval — no separate curated provider allow-list needed) and PRIV-004 fully closed as
a result — implementing that decision surfaced a real gap: `get_enterprise_providers()` (the
cascade every actual LLM call goes through) never saw an admin-configured platform key at all, only
raw env vars, so the admin UI silently did nothing for most traffic. Fixed with a small in-memory
cache in `core/enterprise_provider.py`. See PRIV-003/PRIV-004's own sections.

| ID | Title | Severity | Owner | Status | Why (if not fully closed) |
|---|---|---|---|---|---|
| PRIV-001 | Personal data inventory | Medium | Engineering | Fixed (documented) | |
| PRIV-002 | Lawful basis, RoPA and DPIA | High | Legal / Shailesh | Open | No RoPA, lawful-basis mapping or DPIA has been commissioned yet — organisational work only Legal/Shailesh can start. |
| PRIV-003 | DPAs, sub-processor list, LLM provider retention and training terms | Low | Shailesh | **Decided, 2026-11-24** | A curated allow-list is no longer required — an admin configuring a platform key for a provider is the approval. Per-provider DPA/retention/training-opt-out confirmation itself is still not done, if Legal wants it later, but nothing here blocks engineering. |
| PRIV-004 | Customer content sent to up to 6 LLM providers, no redaction, no per-tenant control | High | Engineering | **Fixed, 2026-11-24** | |
| PRIV-005 | Debate mode sends the same prompt to several providers | Low | Engineering | Fixed | |
| PRIV-006 | Personal data in prompts, responses and logs; app.log never rotated | Medium | Engineering + Ops | Fixed | |
| PRIV-007 | No data-subject export (access or portability) capability | Medium | Engineering + Legal | Fixed (engineering half) | The export script is built, but Legal hasn't defined what a DSAR response must legally contain, and customer documents inside Chroma/KB files still aren't indexed by person (a manual follow-up would be needed for those). |
| PRIV-008 | No user deletion. FK cascades do not cross the Postgres/SQLite boundary | Medium | Engineering | Fixed | |
| PRIV-009 | KB `expires_at` is honoured on read only. Expired entries are never purged | Low | Engineering | Fixed (mechanism) | The purge mechanism exists but is unset by default (`KB_PURGE_EXPIRED_AFTER_DAYS`) — nothing is actually purged until Legal/Shailesh approve a retention period (PRIV-015). |
| PRIV-010 | Upload, output, job and chat lifecycle | Low | Engineering | Fixed (mechanism) | Same as PRIV-009 — periods unset by default pending PRIV-015; plus a known, separate gap: `copilot_client_documents` has no real rows to sweep yet (the actual client-doc text lives in ChromaDB with no document id to join it to this table). |
| PRIV-011 | Uploaded file ownership | Low | Engineering | Open (reference) | Informational only — no fix is owed here beyond what PRIV-012 (tenant isolation) already covers; nobody needs to act on this row specifically. |
| PRIV-012 | Cross-project leakage, referenced from the isolation workstream | n/a | Engineering (SEC isolation) | Reference | Tracked and closed under the separate SEC-isolation workstream (SEC-040..045 in the security tracker), not re-done here. |
| PRIV-013 | Append-only triggers on `audit_log` and `event_leads` block any retention | Medium | Engineering + Shailesh | **Fixed for `audit_log`** (migration applied 2026-11-23, approved by Shailesh); **`event_leads` still open** | `event_leads`' own retention period was never approved (that's PRIV-015, still open) — its trigger is migration-ready but no period exists to make anything in it purgeable yet. Archive-key custody and off-host archive storage are also still an open Ops decision (same open question as the backup passphrase, OPS-031). |
| PRIV-014 | Telemetry, webhook, ingestion and lockout tables grow forever | Medium | Engineering + Shailesh | Tested | Mechanism built and tested (dry-run only, 20/20 tests pass), but nobody has run `scripts/apply_retention.py --execute` for real — that needs Shailesh's approval and PRIV-015's periods first. No automated schedule exists yet either. |
| PRIV-015 | Retention schedule (periods) not approved | Medium | Legal / Shailesh | Open | Proposed starting values exist (see this row's own detail) but Legal has not approved any of them — this is the single dependency blocking PRIV-009/010/013/014 from actually deleting anything. |
| PRIV-016 | Configuration Review dataset bound to a reusable numeric project id | High | Engineering | Tested | Core fix is in, tested and live on the committed demo dataset; one optional hardening step remains — wiring `project.get("created_at")` through two `app.py` call sites for the strongest (id, created_at) check in every environment — not yet done, not blocking. |
| PRIV-017 | Event booth privacy notice is a placeholder | High | Legal / Shailesh | Open | None of the 12 items this row lists (controller identity, lawful basis, retention period, etc.) has Legal-approved wording yet — nothing has been drafted. |
| PRIV-018 | Consent text promises an email summary that is never sent | Medium | Shailesh (approval) + Legal | Open (wording prepared) | Replacement wording is written and ready; it just hasn't been approved to publish to the live page yet. |
| PRIV-019 | Marketing consent is a condition of seeing the booth results | Medium | Legal / Shailesh | Open | Legal has not yet decided whether gating access behind consent is acceptable under the regimes that apply — no decision made either way. |
| PRIV-020 | Public booth pages load Google Fonts, which sends visitor IPs to Google | Low | Engineering (static owner) + Legal | Open (hand-off) | A ready, low-effort fix (self-host the font files) — nobody has picked it up yet; alternatively Legal could just disclose it in PRIV-017 instead. |
| PRIV-021 | Event lead `ip_hash` is reversible (unsalted SHA-256 of an IP address) | Medium | Engineering | Fixed | |
| PRIV-022 | Emails written into the undeletable `audit_log` | Medium | Engineering + Legal | Fixed (engineering half) | Code fix is complete for everything written going forward; existing historic rows can't be redacted (the no-update trigger forbids it, by design) and whether a DSAR must legally reach audit records at all is still an open Legal question. |
| PRIV-023 | Agent memory, referenced from the SEC-070 range | n/a | Engineering (SEC agent memory) | Reference | Tracked and closed under the separate SEC-070..079 workstream, not re-done here. |
| PRIV-024 | Raw source in exports, referenced from the SEC-080 range | n/a | Engineering (SEC surface) | Reference | Tracked under the separate SEC-080..109 workstream, not re-done here. |
| PRIV-025 | Third-party sharing: Jira, Slack, CRM stub | Low | Engineering + Legal | Open | No action needed unless the CRM stub is ever activated — and activating it needs PRIV-003 and PRIV-017 updated first, which hasn't happened. |
| PRIV-026 | Data residency: where the data and LLM calls actually go | Medium | Legal / Shailesh + Ops | Open | Ops has not recorded the production host's region, and Legal has not stated which transfer mechanism (e.g. SCCs) applies to the LLM calls that leave the region — neither has been done. |
| PRIV-027 | DSAR handling process | Medium | Legal / Shailesh + Ops | Open | No intake channel, identity-verification step, deadline tracker or response procedure has been written; it also still needs PRIV-007/008 (built) and PRIV-013/022 (built) wired into one documented process, which hasn't been done. |
| PRIV-028 | Fresh databases still get the unconditional triggers | Low | Engineering (database.py owner) | **Fixed on develop, 2026-11-24** | |

Count by severity (28 rows): High 5 (002, 003, 004, 016, 017). Medium 13 (001, 006, 007, 008, 013, 014, 015, 018, 019, 021, 022,
026, 027). Low 7 (005, 009, 010, 011, 020, 025, 028). Reference 3 (012, 023, 024).

---

### PRIV-001 — Personal data inventory
- Workstream: B   - Severity: Medium — the assessor and any customer DPA questionnaire will ask for it. Before this, no inventory existed.
- Description: Where personal data is collected and stored today, based on the schema and the code.

  | Store | Personal data | Where | Retention today |
  |---|---|---|---|
  | `users` (IDENTITY, Postgres in this env) | email, username, bcrypt hash, created_at, last_login | `core/database.py` init_db `users` | indefinite, no deletion route |
  | `login_lockouts` (SYSTEM, SQLite) | every email that failed a login, including unknown or mistyped ones | `core/auth_store.py::_ensure_tables` | indefinite → PRIV-014 |
  | `revoked_tokens` | jti only | `core/auth_store.py` | self-prunes on expiry (verified, line ~172) |
  | `event_leads` (SYSTEM) | work email, optional full_name/company, ip_hash, selections | init_db `event_leads`; `app.py::event_lead_capture` | append-only, indefinite → PRIV-013 |
  | `audit_log` (GOVERNANCE, SQLite) | user_id; **emails** in LOGIN (676 rows), LOGIN_FAILED (8), EVENT_LEAD_CAPTURED (27, email in resource_id + company) | `core/audit.py::audit_log`; `app.py` login + lead routes | append-only, indefinite → PRIV-013/022 |
  | `telemetry_events` | user_id, project_id, provider/model, error text | `core/database.py::record_telemetry_event_sync` | indefinite → PRIV-014 |
  | `job_history` | user_id, params_json (file names, options), message/error | init_db `job_history` | indefinite |
  | `copilot_chat_sessions/messages` | user prompts and answers (free text) | init_db | until the user deletes the session |
  | Uploaded documents (FDD, requirements, video) | whatever the customer document holds (names, org data) | `uploads/` temp files; `copilot_client_documents` + ChromaDB `chroma_db/` (154 MB) | temp swept at 24h; client docs and Chroma indefinite |
  | KB JSON (`knowledge_base/`, 51 MB, **committed to git**) | generated test cases/impact output derived from customer docs | `core/knowledge_base.py` | `expires_at` read-gate only → PRIV-009 |
  | Job outputs (`outputs/`) | generated Excel/Word/JSON derived from customer docs | `app.py::cleanup_old_jobs` | deleted after `JOB_EXPIRY_SECONDS` (default 172800 = 2 days) |
  | Configuration datasets | customer BU configuration | `data/configuration_review/project_{id}.json` | indefinite, committed |
  | `app.log` | seed-account emails (208 lines), request paths, exception text | `start_server.sh` (`>> app.log`) | never rotated → PRIV-006 |
  | Redis agent memory (`ENABLE_REDIS=true` here) | agent run state | `agent/redis_memory.py` (24h TTL) + JSON fallback | → PRIV-023 |
  | Booth browser `sessionStorage` `evt26d.v2` | selections; email only until submitted | `event-26d-impact/app.js::snapshot` | tab lifetime |
- Evidence / affected files: listed above. Read-only counts on 2026-11-08: `sqlite3 -readonly data/portal.db` → event_leads 27 (first 2026-10-25), audit_log 961, telemetry_events 566, copilot_ingestion_logs 52; `du -sh` for chroma_db/knowledge_base/outputs.
- Root cause: no data-governance artefact existed.
- Fix (implemented or recommended): inventory documented here. Keep it current when a table or field is added (suggest a CLAUDE.md line, see report).
- Dependencies: PRIV-002 (RoPA uses this as input).
- Owner: Engineering
- Status: Fixed (documented)
- Test / validation evidence: schema read in `core/database.py` init_db and `core/auth_store.py`. Counts from read-only queries.
- Remaining limitations: Postgres `users` row count not taken. Free-text fields (chat, documents) can hold any category of data, including special-category data, and that cannot be inventoried statically.
- Approval needed: none

### PRIV-002 — Lawful basis, RoPA and DPIA
- Workstream: B   - Severity: High — personal data is processed (public lead capture, customer documents sent to third-party AI) with no documented lawful basis, record of processing or impact assessment.
- Description: Organisational, not technical. No Record of Processing Activities, no lawful-basis mapping per purpose (account management, security logging, lead follow-up, AI processing of customer documents), and no DPIA. A DPIA is likely needed for large-scale AI processing of customer documents through multiple sub-processors.
- Evidence / affected files: no such documents in `docs/` (searched `docs/`, `docs/architecture/`, `docs/enterprise-assurance/`).
- Root cause: not yet commissioned.
- Fix (implemented or recommended): Legal drafts the RoPA (input: PRIV-001), the lawful basis per purpose, and a DPIA covering PRIV-004/026.
- Dependencies: PRIV-001, PRIV-003, PRIV-026.
- Owner: Legal / Shailesh
- Status: Open
- Test / validation evidence: n/a
- Remaining limitations: engineering cannot close this.
- Approval needed: Legal sign-off on each document.

### PRIV-003 — DPAs, sub-processor list, LLM provider retention and training terms
- Workstream: B   - Severity: High → **Low, policy decided 2026-11-24** — customer content reaches
  up to 7 external AI providers (PRIV-004). Whether each provider keeps or trains on it is unknown
  in the repo.
- Description: Needed: a DPA with each customer (InfoBeans as processor) and with each AI provider; a published sub-processor list; confirmation of each provider's retention period, training opt-out and zero-data-retention availability. Providers found in code: Anthropic, Google (Gemini), Groq, OpenRouter, Together AI, Cerebras, OpenAI (explicit only). OpenRouter is a router that forwards to further upstream providers, so its sub-processor chain is variable. Also Jira and Slack (PRIV-025) and Google Fonts (PRIV-020).
- Evidence / affected files: `core/enterprise_provider.py::_API_KEY_ENVS` and `_PROVIDER_ORDER` (lines ~12, ~124); `core/test_generator.py` base_urls (~364-389); `core/debate_engine.py` (~232-244).
- Root cause: providers were added for capacity and fallback without a contractual review.
- Fix (implemented or recommended): Legal confirms terms per provider. Engineering then restricts customer-content calls to approved providers (PRIV-004).
- Dependencies: PRIV-004.
- Owner: Shailesh (decision made)
- Status: **Decided, 2026-11-24** — Shailesh: a separate curated allow-list is not needed.
  Whichever provider an admin has configured a platform key for (`POST /api/admin/platform-keys`,
  super_admin only) is the de facto approved list — the admin action of adding a key *is* the
  approval. `ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT` stays as an available, unused-by-default
  restriction mechanism for the future (e.g. a specific customer's contract forbidding a provider),
  not as a blocking prerequisite. See PRIV-004 below for the code fix this made necessary.
- Test / validation evidence: n/a (a policy decision, not a code change).
- Remaining limitations: provider terms (retention, training opt-out) are still not individually
  confirmed per provider — that part of this row is unchanged and still open if Legal wants it
  later. Nothing here blocks engineering any more.
- Approval needed: none — decided.

### PRIV-004 — Customer content sent to up to 6 LLM providers, no redaction, no per-tenant control
- Workstream: B   - Severity: High — uploaded customer documents (FDD/TDD, requirements, release text, video frames, KB context, config design documents) go to whichever provider is first healthy in the fallback cascade. A customer cannot restrict this, and nothing is redacted.
- Description: `get_enterprise_providers()` returns every provider with a configured key, in `_PROVIDER_ORDER`. When the primary fails (rate limit or quota, which CLAUDE.md records as routine), the same prompt goes to the next provider. Logging redaction (`core/logging_config.py::_redact`) covers API keys and auth headers only. There is no PII or customer-content redaction before an LLM call. The circuit breaker deprioritises a provider but never excludes it.
- Evidence / affected files: `core/enterprise_provider.py:12,124-192`; `core/logging_config.py:24-60`; grep for `redact|anonymi|scrub` in `core/ app.py agent/ validation/` found only key redaction and `core/test_generator.py::_redact_kb_leak` (a KB-leak guard, not PII).
- Root cause: provider choice optimised for availability, not data governance.
- Fix (implemented): (1) `ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT` (2026-11-13) enforced inside
  `get_enterprise_providers()` for every customer-content task type, plus the same filter in
  `core/model_router/` policies and `core/debate_engine.py`; (2) **2026-11-24, following PRIV-003's
  decision** — a real functional gap was found and fixed while implementing that decision: a key a
  super_admin set via `POST /api/admin/platform-keys` reached an *explicit* single-provider pick
  (`app.py::_resolve_api_key`, which already read `core.database.get_platform_api_keys()`) but was
  completely invisible to `get_enterprise_providers()` — the shared cascade every actual caller
  (test generation, impact analysis, video, nav_resolver, debate mode) goes through — because that
  function only ever read raw `os.environ` via `_API_KEY_ENVS`, never the DB-backed platform-key
  table. An admin adding a key through the UI therefore did nothing for most real traffic. Fixed
  with a small in-memory write-through cache in `core/enterprise_provider.py`
  (`set_platform_keys_cache`/`set_platform_key_cache_entry`/`clear_platform_key_cache_entry`),
  primed once at startup (`app.py`'s `lifespan()`) and updated immediately by both platform-key
  routes — a platform key now wins over the env var in the cascade, same precedence
  `_resolve_api_key` already used. A per-project override and deterministic PII redaction remain
  not built (per the finding's own scope).
- Dependencies: PRIV-003 — **resolved by decision, 2026-11-24** (see that row).
- Owner: Engineering
- Status: **Fixed, 2026-11-24.** Both halves now closed: the allow-list enforcement (2026-11-13)
  and the platform-key cascade gap found and fixed while implementing PRIV-003's decision.
- Test / validation evidence: `tests/test_customer_content_provider_allowlist.py` (16 tests,
  5 new: platform key reaches the cascade with no env var set, takes precedence over the env var,
  clearing it falls back to the env var, it's still filtered by an explicit allow-list if one is
  ever set, and a full cache replacement works). `tests/test_secret_hygiene.py`,
  `test_security_review_fixes.py`, `test_api_authz_matrix.py`, `test_vapt_batch2_roles_config.py`,
  `test_security_hardening.py` (164 tests) re-run clean.
- Remaining limitations: the video path (`_VIDEO_PROVIDER_ORDER`) was confirmed covered via the
  shared cascade; a per-project override and deterministic PII redaction are not built.
- Approval needed: none — PRIV-003's decision already covers this.

### PRIV-005 — Debate mode sends the same prompt to several providers
- Workstream: B   - Severity: Low — off here (`ENABLE_DEBATE_MODE=false`, `DEBATE_PROVIDERS=groq`). When it is on, every request deliberately reaches 2 or more providers.
- Description: `core/debate_engine.py` runs parallel generation across N providers, then cross-critique. That multiplies the processors for one document.
- Evidence / affected files: `core/debate_engine.py:7-36,232-267`; `.env` flags (values read, not secrets).
- Root cause: by design.
- Fix (implemented or recommended): apply the PRIV-004 allow-list to `DEBATE_PROVIDERS`, and refuse to enable debate when fewer than 2 approved providers exist.
- Dependencies: PRIV-004.
- Owner: Engineering
- Status: **Fixed, 2026-11-13.** `DEBATE_PROVIDERS` is filtered through the PRIV-004 allow-list before `core/debate_engine.py` starts; debate mode is refused outright if fewer than 2 approved providers remain.
- Test / validation evidence: `tests/test_customer_content_provider_allowlist.py`.
- Remaining limitations: none — PRIV-004's allowed-provider question is now a decided, non-blocking policy (PRIV-003).
- Approval needed: none

### PRIV-006 — Personal data in prompts, responses and logs; app.log never rotated
- Workstream: B   - Severity: Medium — the logs hold emails and exception text and grow without limit. Prompts and responses can carry customer personal data to providers (PRIV-004) and into stored job results.
- Description: `start_server.sh` appends to `app.log` (`python3 app.py >> app.log`) with no rotation (940 KB today, 8,114 lines, 208 lines with emails, all seed-account notices). The logging formatter redacts keys and tokens only. No log line was found that writes raw prompt or response text (grep for log calls with raw/response/content slices in the generator, impact, query-engine and provider modules). Model responses are stored as job outputs and KB entries (PRIV-009/010).
- Evidence / affected files: `start_server.sh:35`; `core/logging_config.py`; `core/seed_accounts.py` (the email log line).
- Root cause: no log-retention policy.
- Fix (implemented or recommended): Ops: rotate `app.log` (logrotate or `RotatingFileHandler`, for example 10 × 10 MB, 30 days). Engineering: log account ids instead of emails in `core/seed_accounts.py`.
- Dependencies: PRIV-015 (log retention period).
- Owner: Engineering + Ops
- Status: **Fixed, 2026-11-13.** `app.log` now rotates by size (`LOG_MAX_MB`=50, `LOG_BACKUP_COUNT`=10, gated on `LOG_FILE`; files created 0600) via `core/logging_config.py`; `start_server.sh` and the new `start_studio_worker.sh` set `LOG_FILE`. `core/seed_accounts.py` and `agent/portal_client.py` now log an account id (or `password_env` name) instead of an email; two other `app.py` log lines fixed the same way.
- Test / validation evidence: `tests/test_log_rotation.py`.
- Remaining limitations: provider-side logging of prompts is still governed by PRIV-003 terms, not this fix.
- Approval needed: none — coordinated with the server-stability watchdog rule (the watchdog's own restart behaviour is unchanged).

### PRIV-007 — No data-subject export (access or portability) capability
- Workstream: B   - Severity: Medium — an access request today would need manual SQL across Postgres, SQLite, JSON files and Chroma.
- Description: No route or script exports one person's data (user row, jobs, chats, audit entries, telemetry, leads).
- Evidence / affected files: `grep -n "@app.delete\|export_user"` in app.py → no user export. Only `/api/event/26d-impact/leads/export` exists (all leads, privileged).
- Root cause: not built.
- Fix (implemented or recommended): `scripts/export_subject_data.py --email X` that collects users/job_history/copilot_chat_*/audit_log (by user_id and email)/telemetry (by user_id)/event_leads/login_lockouts into one JSON file. Admin-run, audited. Scoped at about 1 day. Not built in this pass.
- Dependencies: PRIV-027 (process), PRIV-022 (where emails live).
- Owner: Engineering + Legal
- Status: **Fixed (engineering half), 2026-11-13.** `scripts/export_subject_data.py <email> [--out dir]` — read-only; exports the user row (no password hash), organisation, project memberships/ownership, job history, chat sessions, audit rows (by user_id, plus any legacy rows still keyed by email/resource_id), event leads, and Automation Studio records created by that user into one JSON file.
- Test / validation evidence: `tests/test_export_subject_data.py`, run against an isolated temp DB.
- Remaining limitations: customer documents inside Chroma and KB files are still not indexed by person — a true access request would still need a manual follow-up for that content.
- Approval needed: none to build (done). Legal still defines what a response must contain.

### PRIV-008 — No user deletion. FK cascades do not cross the Postgres/SQLite boundary
- Workstream: B   - Severity: Medium — an erasure request cannot be met through the product, and a manual delete leaves orphaned personal data.
- Description: No route deletes a user. `scripts/seed_users.py` runs `DELETE FROM users` (every user, through SQLite). In SQLite the schema declares `ON DELETE CASCADE` from `users` to job_history, copilot_projects (and on to their children), project_members, copilot_chat_sessions and webhook_sources. But with `DATABASE_BACKEND_IDENTITY=postgres`, the live `users` table is in Postgres. A deletion there cascades nothing in SQLite: the SQLite FKs point at a stale local copy (the same issue as the CLAUDE.md IDENTITY-join rule). The following are never cascaded in either case: audit_log (user_id, no FK), telemetry_events (user_id, no FK), login_lockouts (email), KB JSON files, Chroma chunks, outputs/.
- Evidence / affected files: init_db FKs (`job_history`, `copilot_chat_sessions` ... `REFERENCES users(id) ON DELETE CASCADE`); `.env` `DATABASE_BACKEND_IDENTITY=postgres`; `scripts/seed_users.py:33`.
- Root cause: cross-domain storage split without a deletion orchestrator.
- Fix (implemented or recommended): a `delete_user(user_id)` service that deletes in each domain explicitly (Postgres identity rows; SQLite job_history/chats/members/telemetry/lockouts; KB/Chroma rows owned only by that user's projects). It keeps audit_log entries per PRIV-013 policy but pseudonymises them, per PRIV-022. About 2 days of work, plus tests on the temp DB and the isolated Postgres DB.
- Dependencies: PRIV-022, PRIV-027; database.py owner.
- Owner: Engineering
- Status: **Fixed, 2026-11-13.** `core/user_deletion.py::delete_user(user_id, dry_run=True, reassign_to=None)` + `scripts/delete_user.py <email> [--execute] [--reassign-to <email>]`. Dry run by default. Revokes sessions first; a solo-owned project (no other members) is deleted in full (client documents+files, project-scoped KB entries via the existing KG-cascading `delete_entry`, its ChromaDB client collection, the project row); a project with other members is reassigned if `--reassign-to` is given, otherwise the whole deletion is blocked with a clear message (the owner-leaving rule this finding flagged as missing). Explicit per-table cleanup everywhere (`job_history`, chat sessions+messages, `project_members`, `telemetry_events`, `login_lockouts`) since declared FKs never fire across the Postgres/SQLite boundary. `audit_log` is never touched — its append-only triggers make that impossible — counted and reported, not deleted, per PRIV-013/022. No HTTP route, by design.
- Test / validation evidence: `tests/test_user_deletion.py`, isolated temp DB only.
- Remaining limitations: none beyond the above.
- Approval needed: none to build (done). Running it (`--execute`) on production data is still per-request.

### PRIV-009 — KB `expires_at` is honoured on read only. Expired entries are never purged
- Workstream: B   - Severity: Low — expired entries are hidden from reads but stay on disk, in git (`knowledge_base/` is committed) and in Chroma.
- Description: `core/knowledge_base.py::_entry_expired` (~629) gates `_entry_in_scope` and `_entry_visible_to`. No job deletes expired files or their Chroma and KG rows.
- Evidence / affected files: `core/knowledge_base.py:629-649,988`.
- Root cause: retention implemented as visibility, not deletion.
- Fix (implemented or recommended): extend `core/data_retention.py` with a `kb_expired` step that calls `KnowledgeBase.delete_entry` (which already cascades to KG nodes) for entries expired more than N days. Dry-run by default. Not done here because KB deletion semantics and git-committed KB files need an owner decision.
- Dependencies: PRIV-015.
- Owner: Engineering
- Status: **Fixed (mechanism), 2026-11-13.** `KnowledgeBase.purge_expired(grace_days, dry_run=True)` deletes entries whose `expires_at` has passed (plus the grace period) via the existing `delete_entry()` (so the KG/semantic-index cascade still runs). Wired into `app.py::cleanup_old_jobs()`, gated by `KB_PURGE_EXPIRED_AFTER_DAYS` — **unset by default, so no purge happens yet**; the retention period is still the pending legal decision this row names.
- Test / validation evidence: `tests/test_data_retention.py`.
- Remaining limitations: KB files committed to git still stay in git history even after a purge — unchanged by this fix.
- Approval needed: the retention period (`KB_PURGE_EXPIRED_AFTER_DAYS`) itself, and separately whether customer-derived KB content should be committed to git at all.

### PRIV-010 — Upload, output, job and chat lifecycle
- Workstream: B   - Severity: Low — temporary uploads and outputs are controlled. Job metadata, chats and client documents are kept indefinitely.
- Description: Verified: `app.py::_sweep_stale_uploads` (~1983) deletes temp uploads (`uuid_*`, `cp_<project>_*`) older than `UPLOAD_RETENTION_HOURS` (24). `cleanup_old_jobs` deletes output files after `JOB_EXPIRY_SECONDS` (2 days). Not swept: `job_history` rows (params, messages), `copilot_chat_messages`, `copilot_client_documents` and their Chroma chunks, `uploads/studio/<project>/`.
- Evidence / affected files: `app.py::_sweep_stale_uploads`, `app.py::cleanup_old_jobs`; `core/settings.py:79`.
- Root cause: no retention period defined for those tables.
- Fix (implemented or recommended): add policies to `core/data_retention.py` once PRIV-015 sets the periods. The mechanism already supports one-line additions to `POLICIES`.
- Dependencies: PRIV-015.
- Owner: Engineering
- Status: **Fixed (mechanism), 2026-11-13.** `core/data_retention.py::run_lifecycle_sweep()` now covers `job_history`, `copilot_chat_sessions` (cascading to `copilot_chat_messages`) and `copilot_client_documents` (+ its file on disk), each gated by its own `RETENTION_JOB_HISTORY_DAYS` / `RETENTION_CHAT_DAYS` / `RETENTION_CLIENT_DOCS_DAYS` (unset = keep forever) plus `RETENTION_ENABLED=true` — **safe by default, nothing is deleted until periods are set**, per PRIV-015.
- Test / validation evidence: `tests/test_data_retention.py`.
- Remaining limitations: **known gap, stated not fixed** — `copilot_client_documents` has no `INSERT` anywhere in the codebase today; the real per-project client-document text lives in ChromaDB (`client_{project_id}`), which this sweep does not reach (no document id is stored anywhere to join a DB row to its chunks). Closing that needs either a document id in chunk metadata at ingest time, or a decision to sweep ChromaDB directly by `ingested_at` — a product decision, not made here.
- Approval needed: the retention periods themselves (PRIV-015).

### PRIV-011 — Uploaded file ownership
- Workstream: B   - Severity: Low — informational. Ownership is carried by name prefix and project FK.
- Description: Temp uploads are named `uuid_<name>` / `cp_<project>_<name>`. Client documents carry `project_id` (FK, cascade). Studio uploads sit under `uploads/studio/<project>/`. Access checks are the isolation workstream's scope (PRIV-012).
- Evidence / affected files: `app.py::_UPLOAD_TEMP_NAME`; init_db `copilot_client_documents`.
- Root cause: n/a
- Fix (implemented or recommended): none beyond PRIV-012.
- Dependencies: PRIV-012.
- Owner: Engineering
- Status: Open (reference)
- Test / validation evidence: code read.
- Remaining limitations: none
- Approval needed: none

### PRIV-012 — Cross-project leakage, referenced from the isolation workstream
- Workstream: B   - Severity: n/a — owned by the SEC isolation agent (`sec-isolation`). Not duplicated here.
- Description: Tenant scoping (`core/scope_context.py`, `project_members`, KG scoped views) is reviewed in the SEC isolation range. PRIV-016 is the one privacy-owned cross-project fix, for Configuration Review datasets.
- Evidence / affected files: CLAUDE.md "Tenant-Scope Enforcement".
- Root cause: n/a
- Fix (implemented or recommended): see the SEC isolation rows.
- Dependencies: n/a
- Owner: Engineering (SEC isolation)
- Status: Reference
- Test / validation evidence: n/a
- Remaining limitations: n/a
- Approval needed: n/a

### PRIV-013 — Append-only triggers on `audit_log` and `event_leads` block any retention
- Workstream: B   - Severity: Medium — personal data (lead emails, login emails) is kept forever by design, and an erasure request for a booth visitor is impossible. No exploit path.
- Description: init_db creates `trg_audit_log_no_delete` and `trg_event_leads_no_delete` (`BEFORE DELETE ... RAISE(ABORT)`), so neither table can ever lose a row. Retention has to keep the legally required audit trail and still allow (a) audit rows older than N years to be archived, then deleted, and (b) leads to be deleted after a set period or on request.
- Evidence / affected files: `core/database.py` init_db (`trg_audit_log_no_delete` ~137, `trg_event_leads_no_delete` ~528).
- Root cause: append-only was implemented as "never delete" rather than "never delete without authorisation".
- Fix (implemented or recommended): **Implemented** `core/data_retention.py`:
  - `run_retention()` is a dry run by default. A deletion needs both `dry_run=False` and `RETENTION_ENABLED=true`. Each policy is off until its `RETENTION_*_DAYS` is set.
  - It never drops or edits a trigger. While the original triggers exist, the protected tables report `blocked_by_trigger`.
  - Prepared migration `PROPOSED_TRIGGER_MIGRATION_SQL` (printed by `scripts/apply_retention.py --print-migration-sql`). It creates the append-only `retention_authorizations` table (no-update/no-delete triggers) and replaces both delete triggers **under the same names** with conditional ones. A delete is then allowed only for rows covered by an authorisation row. For audit_log that means `reason='retention'`, a non-empty `archive_sha256`, and `OLD.id <= max_row_id`. For event_leads it means a retention authorisation, or an `erasure_request` naming that row. Ad-hoc `DELETE` still aborts, and the no-UPDATE triggers are untouched. Keeping the names means init_db's `CREATE TRIGGER IF NOT EXISTS` does not recreate the unconditional version.
  - audit_log purge: one contiguous id range only (it stops at the first row younger than the cutoff). Rows are exported to a Fernet-encrypted JSONL file (`RETENTION_ARCHIVE_KEY_FILE`, separate from `data/.fernet_key`), written 0600, then read back from disk, decrypted and verified (row count plus sha256) **before** the authorisation and delete run in the same transaction. A manifest is written next to it. Without a key, the result is `archive_key_missing` and nothing is deleted.
  - `erase_event_leads(email)` handles an erasure request. It is a dry run by default and records a `data_retention_purge` audit row that holds a sha256 prefix, never the email. It reports how many audit_log rows still contain the email (PRIV-022).
  - Every real purge appends a `data_retention_purge` audit_log row.
  - CLI: `scripts/apply_retention.py` (dry run unless `--execute`; `--erase-lead`; `--print-migration-sql`/`--print-rollback-sql`). It never applies the migration. `apply_trigger_migration(approved=True)` exists for tests and for an approved run.
- Dependencies: PRIV-015 (periods), PRIV-028 (fresh DBs), hand-off to add `data/retention_archives/` to `.gitignore`.
- Owner: Engineering + Shailesh (approval)
- Status: **Migration applied, 2026-11-23** (Shailesh approved). audit_log's own period (1 year) also
  approved; event_leads' period is still open (PRIV-015).
- **2026-11-23:** `data/portal.db` backed up to `data/manual_backups/` (gitignored), then
  `core.data_retention.apply_trigger_migration(approved=True)` run against it. Verified directly: the
  live `trg_audit_log_no_delete` trigger body now reads the conditional `WHEN NOT EXISTS (...
  retention_authorizations ...)` form, and an ad-hoc `DELETE FROM audit_log` still raises
  `IntegrityError` as before — only an authorized, archived retention run can remove a row.
  `data/.gitignore` updated for `data/.retention_archive_key`, `data/retention_archives/` and
  `data/manual_backups/` (closes this row's own gitignore hand-off). A Fernet archive key was
  generated at `data/.retention_archive_key` (0600) so a real purge can actually run when one becomes
  due. `RETENTION_AUDIT_LOG_DAYS=365` set in `.env`; a dry run against the real DB reports
  `eligible_rows: 0` (every row is under a year old) — nothing was purged, and nothing needed to be.
  event_leads has no approved period yet and its migration-enabled deletability is otherwise
  unchanged (still needs PRIV-015's period before anything there is purgeable either).
- Test / validation evidence: `tests/test_data_retention.py` (27 passed, unaffected by the real-DB
  migration — tests use isolated temp DBs). Live verification on `data/portal.db` as described above.
- Remaining limitations: archive key custody and the archive storage location (off-host, WORM) are
  still open Ops decisions (same open question as OPS-031's backup passphrase — for now, only on this
  local machine). A DB user with write access could still insert an authorisation row, but that
  leaves a permanent trace (the authorisations table is append-only) and needs the same access as
  dropping the trigger. SQLite only (the module refuses if SYSTEM, GOVERNANCE or JOBS is moved to
  another backend). No automated purge schedule — a person runs `scripts/apply_retention.py` when
  something is actually due.
- Approval needed: none further for audit_log. event_leads' period is still Legal/Shailesh's call
  (PRIV-015).

### PRIV-014 — Telemetry, webhook, ingestion and lockout tables grow forever
- Workstream: B   - Severity: Medium — unbounded growth (a reliability and storage risk), and two of the tables hold personal data (`login_lockouts` keeps every failed-login email, `telemetry_events` keeps user_id plus error text).
- Description: Tables with no purge: `telemetry_events` (566 rows), `execution_webhook_events` (0 here, one row per delivery in production), `copilot_ingestion_logs` (52), `login_lockouts` (no expiry for expired locks). `revoked_tokens` already self-prunes, so it is excluded.
- Evidence / affected files: init_db (`telemetry_events` ~158, `execution_webhook_events` ~989, `copilot_ingestion_logs` ~928); `core/auth_store.py:36-45`.
- Root cause: no retention policy.
- Fix (implemented or recommended): **Implemented** in `core/data_retention.py::POLICIES`, configurable through `RETENTION_TELEMETRY_DAYS`, `RETENTION_WEBHOOK_EVENTS_DAYS`, `RETENTION_INGESTION_LOGS_DAYS` and `RETENTION_LOGIN_LOCKOUT_DAYS`, plus the global `RETENTION_ENABLED` (default false). Guards: webhook rows are purged only in a terminal state (PROCESSED/FAILED/REJECTED), never RECEIVED or PROCESSING. Ingestion logs are purged only when completed. Lockouts only when the lock has expired. Deletes run in batches of 5,000 inside one transaction, with a purge audit row.
- Dependencies: PRIV-015 (periods); runtime owner for scheduling (hand-off: a daily call from the `cleanup_old_jobs` loop, still dry-run unless enabled).
- Owner: Engineering + Shailesh (approval)
- Status: Tested
- Test / validation evidence: `tests/test_data_retention.py`: default dry run with policies off; the dry run counts without deleting; `--execute` without the enable flag deletes nothing; only old rows are purged and audited; in-flight webhook rows are kept; active locks are kept; invalid day counts are refused. 20/20 pass. Read-only dry run on the real DB printed counts only.
- Remaining limitations: a provider retry older than the webhook period would be processed again (idempotency row gone). Pick a period much longer than the provider's retry window. Not scheduled automatically yet.
- Approval needed: **Run `scripts/apply_retention.py --execute` against data/portal.db with `RETENTION_ENABLED=true`.** Impact: permanent deletion of rows older than the configured periods. Rollback: restore from the DB backup taken immediately before. Approval: Shailesh, after PRIV-015 sets the periods.

### PRIV-015 — Retention schedule (periods) not approved
- Workstream: B   - Severity: Medium — the mechanism (PRIV-013/014) exists, but no period is configured, because periods are a legal and business decision.
- Description: Proposed starting values **for Legal review only. These are not recommendations of legal adequacy**: telemetry 180 days; webhook events 90 days; ingestion logs 365 days; login_lockouts 30 days; event leads 12 months after the event, or sooner on request; audit_log retained for the period Legal sets (for example, the contractual or statutory security-log period), then archived and deleted; app.log 30 days; job_history and chats per customer contract.
- Evidence / affected files: `core/data_retention.py::POLICIES`.
- Root cause: no retention schedule exists.
- Fix (implemented or recommended): Legal approves a schedule. Ops sets the env vars.
- Dependencies: PRIV-002.
- Owner: Legal / Shailesh
- Status: Open
- Test / validation evidence: n/a
- Remaining limitations: n/a
- Approval needed: Legal approval of every period.

### PRIV-016 — Configuration Review dataset bound to a reusable numeric project id
- Workstream: B   - Severity: High — any authenticated user whose project got a reused id (a re-import, or a rebuilt or restored DB) could read another customer's business-unit configuration. That is a cross-project read.
- Description: `resolve_dataset_id()` served `project_{id}.json` to whichever project currently had id N. `copilot_projects` has no uuid or slug. Its immutable pair is (`id`, `created_at`): created_at is set once at INSERT.
- Evidence / affected files: `core/configuration_review.py::resolve_dataset_id` (before the fix); `app.py::_configuration_review_project`; init_db `copilot_projects`.
- Root cause: file name used as the only ownership proof.
- Fix (implemented or recommended): **Implemented** in `core/configuration_review.py`: a `_meta.binding` block with `instances: [{project_id, created_at}]` (the strong check: a matching id with a different created_at is refused, and renames still work) and `project_name` (the portable check, for environments without an instance record, because the same committed demo dataset is id 685 in one environment and id 2 in another). Legacy unbound files fall back to the name that `_project_aliases.json` records for that dataset id. A file with neither is refused (fail closed, logged). On the alias path, the alias target must also be bound to the project, and the alias path is tried when the project's own-id file belongs to someone else. `bind_dataset_instance()` is a non-destructive metadata migration: dry run by default, it adds `_meta.binding` keys only, writes atomically, and refuses to re-point a dataset bound to a different name. The committed `data/configuration_review/project_685.json` gained `_meta.binding.project_name` (metadata only). Verified that the live project 685 has that name, so the demo still resolves.
- Dependencies: hand-off to the app.py owner to pass `project.get("created_at")` as `project_created_at` in `_configuration_review_project` and `configuration_review_projects`. Without it, the name check still blocks reuse by a differently named project, but the (id, created_at) check is not used.
- Owner: Engineering
- Status: Tested
- Test / validation evidence: new `tests/test_configuration_review_binding.py` (11 tests): reused id with another name refused; reused id with the same name but a different created_at refused; instance match survives a rename; legacy alias-derived binding; unbound file fails closed; cross-environment alias still works; alias fallback when the own-id file belongs to someone else; bind is dry run by default, non-destructive and idempotent; bind refuses re-pointing; committed demo file is bound. Route test `test_reused_project_id_does_not_see_previous_owners_dataset` → 404. Two existing tests updated to the new contract (fixture names now match the bound name; the direct-file test now writes a bound file). `pytest tests/test_configuration_review*.py` → 61 passed.
- Remaining limitations: environments where no instance has been recorded rely on an exact name match (weaker: a second project with the identical name and the same reused id would pass). Run `bind_dataset_instance(..., dry_run=False)` once per environment to close that. Writing instances into the committed file creates per-environment git churn, so a gitignored sidecar binding file is the cleaner long-term home.
- Approval needed: none (metadata-only change to a committed dataset file). Per-environment `bind_dataset_instance` runs are optional and non-destructive.

### PRIV-017 — Event booth privacy notice is a placeholder
- Workstream: B   - Severity: High — a public, no-login page collects personal data with a notice that says on its face it is a placeholder pending legal review.
- Description: `privacy.html` says it is a placeholder, says data is not shared with any third party (but the page itself loads Google Fonts, PRIV-020), and gives no controller identity, lawful basis or retention period. **Legal input needed, item by item (no legal wording drafted here):**
  1. Controller identity: legal entity name, registered address and, if applicable, the EU/UK representative.
  2. Lawful basis per purpose: (a) showing the personalised view, (b) follow-up marketing (consent?), (c) security and abuse logging (ip_hash, audit log).
  3. Purposes, exhaustively (including whether lead data feeds a CRM later: `plugins/crm` stub).
  4. Categories of data: work email; optional full name and company (the API accepts them, the current form does not ask); selected industries, pillars and modules; the release items shown; timestamp; ip_hash (pseudonymous); audit-log copy of the email and company (PRIV-022).
  5. Retention period for leads and for the audit copy (PRIV-015).
  6. Recipients and processors: hosting, Google Fonts, any CRM, InfoBeans sales staff.
  7. International transfers and safeguards (Google Fonts to the US; server location, PRIV-026).
  8. Data-subject rights and how to exercise them (access, erasure, objection, withdrawal of consent), the response time, and the right to complain to a supervisory authority.
  9. Contact: the privacy@infobeans.com address the page names — confirm it exists and is monitored, and add DPO contact if one is appointed.
  10. Cookies and storage: the page sets no cookies; it uses `sessionStorage` key `evt26d.v2` (selections; the email only until submitted) and Google Fonts requests. Legal decides whether ePrivacy notice or consent applies.
  11. Whether providing data is required to see the results, and the consequence of not providing it (PRIV-019).
  12. Whether the page should still be live after the event (2026-10-25). If not, disable lead capture.
- Evidence / affected files: `static/marketing/oracle-ai-site/event-26d-impact/privacy.html:25-52`; `app.js::snapshot` (~209-219); `app.py::EventLeadRequest`.
- Root cause: page shipped before legal review.
- Fix (implemented or recommended): Legal supplies the approved text, or the page links to the approved InfoBeans policy. Live text is not changed here.
- Dependencies: PRIV-002, 015, 018, 019, 020, 026.
- Owner: Legal / Shailesh
- Status: Open
- Test / validation evidence: file read.
- Remaining limitations: none for engineering until the text arrives.
- Approval needed: Legal-approved wording. Publishing it changes live customer-facing text, which needs Shailesh's approval.

### PRIV-018 — Consent text promises an email summary that is never sent
- Workstream: B   - Severity: Medium — the consent is not specific or accurate. It asks the visitor to agree to "receive this summary", and no summary is ever sent. The backend error also refers to a summary.
- Description: Exact live text, `app.js::renderStep4` (~686): checkbox label "I agree to receive this summary and relevant follow-up from InfoBeans about Oracle Fusion. See our privacy notice." Validation (~727): "Tick the box so we can follow up. We only use your email for that." Server, `app.py::event_lead_capture`: `HTTPException(400, "Consent is required before a summary can be stored")`. **No email-sending capability exists in the repo**: grep for smtp, sendgrid, mailgun, smtplib, aiosmtplib, postmark, ses or send_email across `app.py core plugins agent scripts` found nothing. `plugins/crm` is an inert stub.
- Evidence / affected files: above.
- Root cause: copy written ahead of a feature that was never built.
- Fix (implemented or recommended): **Recommended: correct the wording (Option A).** Proposed text, for approval, not applied:
  - Sub-heading (~678): "Your personalised 26D impact view opens on the next screen."
  - Checkbox label: "I agree that InfoBeans may contact me at this email address about Oracle Fusion and QAVA. See our privacy notice."
  - Validation: "Tick the box to continue." (Or remove it if PRIV-019 makes consent optional.)
  - If PRIV-019 unbundles consent: "Yes, InfoBeans may email me about Oracle Fusion and QAVA (optional)." Then show the view regardless.
  - Server message (app.py hand-off): "Consent is required before your details can be stored".
  Option B (implement sending), scoped but not recommended now: choose a provider with a DPA (Microsoft 365 Graph, SES or SendGrid); SPF/DKIM/DMARC for the sending domain; a template rendering the shown changes; a queue with retry and bounce handling; an unsubscribe link and suppression list; **double opt-in, because a public no-login form that emails any address it is given is a spam and harassment vector**; a per-recipient rate limit; and audit without storing message bodies. About 3–5 engineering days, plus Legal review and a new sub-processor.
- Dependencies: PRIV-017, PRIV-019. The static owner (a11y agent) applies the wording after approval.
- Owner: Shailesh (approval) + Legal
- Status: Open (wording prepared)
- Test / validation evidence: grep results above. `tests/test_event_leads.py` (12 tests) still passes, unchanged.
- Remaining limitations: none
- Approval needed: change to live customer-facing consent text (Option A wording above). Rollback: revert the commit.

### PRIV-019 — Marketing consent is a condition of seeing the booth results
- Workstream: B   - Severity: Medium — under consent-based regimes, consent that is a condition of access may not be freely given. That is a legal question, flagged here, not decided.
- Description: The form will not submit without the consent box ("Tick the box so we can follow up"), and the server rejects `consent=false` with 400. The personalised view opens only after that.
- Evidence / affected files: `app.js` (~724-732, ~794 `consent: true`); `app.py::event_lead_capture` (`if not body.consent: raise HTTPException(400, ...)`).
- Root cause: the lead-capture design ties access to consent.
- Fix (implemented or recommended): Legal decides. If consent must be optional: store `consent=false` leads (or none) and still show the view. That needs a frontend change (static owner) and a backend change (app.py owner).
- Dependencies: PRIV-017, PRIV-018.
- Owner: Legal / Shailesh
- Status: Open
- Test / validation evidence: code read.
- Remaining limitations: n/a
- Approval needed: Legal decision. Then a change to live consent behaviour, which needs Shailesh's approval.

### PRIV-020 — Public booth pages load Google Fonts, which sends visitor IPs to Google
- Workstream: B   - Severity: Low — a third-party transfer of visitor IP addresses that the privacy notice does not disclose (it says data is not shared with any third party).
- Description: `index.html:9-15` and `privacy.html:8` load `fonts.googleapis.com` and `fonts.gstatic.com`.
- Evidence / affected files: as above.
- Root cause: CDN font convenience.
- Fix (implemented or recommended): self-host the Lexend woff2 files under the booth directory and drop the preconnects (hand-off to the static owner). Alternatively, Legal discloses it in PRIV-017.
- Dependencies: PRIV-017.
- Owner: Engineering (static owner) + Legal
- Status: Open (hand-off)
- Test / validation evidence: grep.
- Remaining limitations: the marketing site may have the same pattern elsewhere. Not surveyed.
- Approval needed: none for self-hosting (no wording change).

### PRIV-021 — Event lead `ip_hash` is reversible (unsalted SHA-256 of an IP address)
- Workstream: B   - Severity: Medium — `sha256(ip)[:16]` over the 2^32 IPv4 space can be brute-forced in seconds, so this is personal data, not an anonymous value.
- Description: `app.py::event_lead_capture` → `hashlib.sha256(ip.encode()).hexdigest()[:16]`.
- Evidence / affected files: `app.py::event_lead_capture`.
- Root cause: hashing mistaken for anonymisation.
- Fix (implemented or recommended): hand-off: `hmac.new(_lead_ip_key(), ip.encode(), hashlib.sha256).hexdigest()[:16]` with a secret from env (`EVENT_LEAD_IP_HMAC_KEY`, generated once, never committed). Or drop the column if nothing reads it (grep found no reader besides the CSV export). Existing rows keep old hashes until PRIV-013 retention removes them.
- Dependencies: app.py owner.
- Owner: Engineering
- Status: **Fixed, 2026-11-13.** `core/pseudonym.py::ip_pseudonym()` — keyed HMAC-SHA256, keyed by `EVENT_IP_HASH_KEY` (falls back to a key derived from `PORTAL_JWT_SECRET`, then the dev ephemeral key — set the dedicated variable in production so rotating the JWT secret doesn't also silently change every pseudonym). `app.py::event_lead_capture` now uses it. Existing rows keep their old unsalted hashes, as this row's own fix note anticipated — they are not retroactively rehashed.
- Test / validation evidence: `tests/test_event_leads.py`.
- Remaining limitations: none beyond the above.
- Approval needed: none

### PRIV-022 — Emails written into the undeletable `audit_log`
- Workstream: B   - Severity: Medium — even after a lead or user is erased, their email stays in the append-only audit log (27 lead rows, 676 LOGIN rows, 8 LOGIN_FAILED rows today). LOGIN_FAILED also stores whatever was typed in the email field, including mistyped addresses and occasionally passwords typed into the wrong field.
- Description: `app.py::event_lead_capture` → `audit_log(EVENT_LEAD_CAPTURED, resource_id=body.work_email, metadata={"company": ...})`. Login → `metadata={"email": user["email"]}`. Login failure → `metadata={"email": req.email, ...}`.
- Evidence / affected files: `app.py` login handler (~2645, ~2664) and lead route; read-only count query.
- Root cause: audit entries keyed by a natural identifier.
- Fix (implemented or recommended): hand-off to the app.py owner. Lead: `resource_id=f"event_lead:{lead['id']}"`, metadata without company. LOGIN: drop the email (user_id is already there). LOGIN_FAILED: `{"email_hmac": hmac(email)[:16], "known_user": bool(user)}`. Historic rows: retained until the PRIV-013 audit period ends. Whether a DSAR must reach audit records is a Legal question (security logs are often retained under a separate basis).
- Dependencies: PRIV-013, PRIV-027.
- Owner: Engineering + Legal
- Status: **Fixed (engineering half), 2026-11-13.** `core/audit.py::audit_log()` now strips any raw email out of `metadata`/`resource_id` before writing (keeping a pseudonym only when there is no `user_id` to identify the actor by instead) — a safety net, since every in-repo caller was also updated to stop passing one. `GET /api/audit` resolves `user_id → actor_email` at read time via `core.audit.attach_actor_emails()` (privileged viewers see every actor; others only their own organisation), so the log stays useful without storing the email. `core/security_events.py` writes `email_hmac` instead of `email` for an actor with no account id. Existing rows (written before this change) are untouched — the append-only trigger forbids rewriting them, exactly as this row anticipated.
- Test / validation evidence: `tests/test_audit_governance.py`, `tests/test_event_leads.py`.
- Remaining limitations: existing rows cannot be redacted (no-update trigger) — intentional, unchanged. Whether a DSAR must reach audit records is still the Legal question this row names.
- Approval needed: none for the code change (done). Legal still decides on the historic rows.

### PRIV-023 — Agent memory, referenced from the SEC-070 range
- Workstream: B   - Severity: n/a — owned by the agent-memory security agent (`sec-agentmem`, SEC-070..).
- Description: `agent/memory.py` / `agent/redis_memory.py` have no tenant scoping (CLAUDE.md known gap). Redis is enabled in this environment (24h TTL, JSON fallback with no TTL). Privacy angle: the JSON fallback is an unbounded store, and it should get a retention policy once SEC-070 settles its shape.
- Evidence / affected files: CLAUDE.md "Known gap"; `.env` `ENABLE_REDIS=true`.
- Root cause: n/a
- Fix (implemented or recommended): see SEC-070.
- Dependencies: n/a
- Owner: Engineering (SEC agent memory)
- Status: Reference
- Test / validation evidence: n/a
- Remaining limitations: n/a
- Approval needed: n/a

### PRIV-024 — Raw source in exports, referenced from the SEC-080 range
- Workstream: B   - Severity: n/a — owned by the SEC surface agent (SEC-080..).
- Description: Exports (Excel/Word/JSON, lead CSV) can carry raw customer source text. The privacy angle is minimisation: exports should include only the fields needed. The lead CSV export is privileged-only, audited (`AuditEvent.EXPORT`) and formula-neutralised.
- Evidence / affected files: `app.py` `/api/event/26d-impact/leads/export`.
- Root cause: n/a
- Fix (implemented or recommended): see SEC-080.
- Dependencies: n/a
- Owner: Engineering (SEC surface)
- Status: Reference
- Test / validation evidence: n/a
- Remaining limitations: n/a
- Approval needed: n/a

### PRIV-025 — Third-party sharing: Jira, Slack, CRM stub
- Workstream: B   - Severity: Low — sharing is user-initiated or configured, goes through the pinned outbound-URL guard, and the CRM is inert.
- Description: Jira export (`core/jira_exporter.py`) sends generated test cases (derived from customer docs) to the customer's own Jira. The Slack plugin and job webhooks send the job title, status and `job.message` text. `plugins/crm` is registered but inert and is not called by the lead route. The booth notice states no third-party sharing, which is true for leads today apart from Google Fonts (PRIV-020).
- Evidence / affected files: `plugins/slack/__init__.py:60-90`; `app.py::_send_notifications`; `plugins/crm/__init__.py` docstring.
- Root cause: n/a
- Fix (implemented or recommended): activating the CRM must update PRIV-003 (sub-processor) and PRIV-017 (notice) first. Keep Slack messages free of document content. Today they carry the job title and message only.
- Dependencies: PRIV-003, PRIV-017.
- Owner: Engineering + Legal
- Status: Open
- Test / validation evidence: code read.
- Remaining limitations: Jira and Slack destinations are configured by customers. Their terms are the customer's responsibility, but that should be stated in the customer DPA.
- Approval needed: none

### PRIV-026 — Data residency: where the data and LLM calls actually go
- Workstream: B   - Severity: Medium — customers will ask, and LLM calls leave the hosting region (mostly to the US) with no regional pinning.
- Description: Observed in this environment: `data/portal.db` (SQLite, all non-identity domains) on the app host's local disk; Postgres (identity) at `POSTGRES_HOST=localhost`; ChromaDB at `chroma_db/` on local disk (`CHROMA_PERSIST_DIR`); Redis at `localhost:6379`; Qdrant only through docker-compose (not observed in use); KB JSON in the git repo (so also wherever the git remote is hosted); LLM calls to Anthropic, Google, Groq, OpenRouter (plus its upstreams), Together and Cerebras public endpoints, with no region parameter set; Google Fonts from the booth page. The production host location is not recorded in the repo.
- Evidence / affected files: `.env` (hosts only; secrets not printed); `core/copilot/vector_store.py:23`; base_urls in `core/test_generator.py` and `core/debate_engine.py`.
- Root cause: residency never specified.
- Fix (implemented or recommended): Ops records the production host region. Legal states transfer mechanisms (SCCs and similar). Engineering adds region-pinned endpoints where providers offer them, and stops committing customer-derived KB content to git (PRIV-009).
- Dependencies: PRIV-003, PRIV-004.
- Owner: Legal / Shailesh + Ops
- Status: Open
- Test / validation evidence: config read.
- Remaining limitations: n/a
- Approval needed: Legal decision on transfer mechanisms.

### PRIV-027 — DSAR handling process
- Workstream: B   - Severity: Medium — there is no documented intake, identity verification, deadline tracking or response procedure. The tooling exists only for event-lead erasure.
- Description: Needed: an intake channel (the privacy@ address on the booth page), identity verification, a log of requests, response deadlines, and tooling. Tooling today: `scripts/apply_retention.py --erase-lead` (event leads, after the PRIV-013 migration). Missing: user export (PRIV-007) and user deletion (PRIV-008).
- Evidence / affected files: as above.
- Root cause: not yet commissioned.
- Fix (implemented or recommended): Legal and Ops write the procedure. Engineering delivers PRIV-007 and PRIV-008.
- Dependencies: PRIV-007, PRIV-008, PRIV-013, PRIV-022.
- Owner: Legal / Shailesh + Ops
- Status: Open
- Test / validation evidence: n/a
- Remaining limitations: n/a
- Approval needed: Legal sign-off on the procedure.

### PRIV-028 — Fresh databases still get the unconditional triggers
- Workstream: B   - Severity: Low — after the PRIV-013 migration, a newly created environment still starts with the "never delete" triggers, so the migration has to be repeated per environment.
- Description: init_db creates the original triggers and has no `retention_authorizations` table.
- Evidence / affected files: `core/database.py` init_db.
- Root cause: the migration is prepared outside init_db (database.py is owned by the isolation agent).
- Fix (implemented): **2026-11-24** — `core/database.py::init_db()`'s `executescript` now creates
  `retention_authorizations` (+ its own append-only guard triggers) and the two conditional,
  authorization-gated `trg_audit_log_no_delete`/`trg_event_leads_no_delete` bodies directly — the
  same trigger text `core/data_retention.py::PROPOSED_TRIGGER_MIGRATION_SQL` already applied live to
  `data/portal.db` on 2026-11-23, now the schema every *new* database starts with. A fresh DB no
  longer needs `apply_trigger_migration()` run against it separately; `trg_audit_log_no_update`/
  `trg_event_leads_no_update` (always-forbidden) are unchanged. Existing databases are unaffected —
  `CREATE TRIGGER IF NOT EXISTS` never touches an already-differently-bodied trigger.
- Dependencies: PRIV-013 approval (satisfied 2026-11-23).
- Owner: Engineering (database.py owner)
- Status: **Fixed on develop, 2026-11-24.**
- Test / validation evidence: a fresh `init_db()` database was built from scratch and verified
  directly — `retention_authorizations` exists, both delete triggers report `delete_guard_state ==
  "authorized"`, an unauthorized delete on either table aborts, and an authorized retention/erasure
  row allows the matching delete through. Two now-stale tests rewritten to match the new default
  (`test_fresh_database_already_has_the_authorized_trigger`,
  `test_erasure_works_on_a_fresh_database_without_a_separate_migration` in `tests/test_data_retention.py`,
  which previously asserted a fresh DB starts `blocked_by_trigger` — that was exactly what this fix
  changes). All 27 tests in that file pass, plus `test_event_leads.py`/`test_event_catalogue.py`/
  `test_audit_governance.py` (34 tests) re-run clean.
- Remaining limitations: n/a
- Approval needed: none — this applies the already-approved PRIV-013 migration to new databases, it
  does not introduce a new retention decision.
