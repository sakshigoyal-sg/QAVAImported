<!-- Moved verbatim from CLAUDE.md on 2026-12-01 (context diet). Paths in this file are repo-root-relative. -->


## Privacy / Data Governance (PRIV tracker, 2026-11-13 pass)

Tracked at `docs/security/privacy-data-governance-tracker.md`. This pass closed the engineering
half of several PRIV items; the ones with a Legal/Shailesh dependency are unchanged.

- **PRIV-021/022 — keyed pseudonyms, not reversible hashes.** `core/pseudonym.py` has the shared
  HMAC-SHA256 helpers: `ip_pseudonym()` (event-lead `ip_hash`, keyed by `EVENT_IP_HASH_KEY`) and
  `email_pseudonym()` (audit/security-event actor references, keyed by `AUDIT_PSEUDONYM_KEY`). Both
  fall back to a key derived from `PORTAL_JWT_SECRET` when unset, and to the process's ephemeral
  dev key as a last resort — set the dedicated variables in production so rotating the JWT secret
  doesn't also silently change every pseudonym. `core/audit.py::audit_log()` now strips any raw
  email out of `metadata`/`resource_id` before writing (keeping a pseudonym only when there is no
  `user_id` to identify the actor by instead) — a safety net, since every in-repo caller was also
  updated to stop passing one. `GET /api/audit` resolves `user_id → actor_email` at read time via
  `core.audit.attach_actor_emails()` (privileged viewers see every actor; others only their own
  organisation), so the log stays useful without storing the email. `core/security_events.py`
  writes `email_hmac` instead of `email` for an actor with no account id. Existing rows (written
  before this change) are untouched — the audit log's own append-only trigger forbids rewriting them.
- **PRIV-006 (code half)** — `core/seed_accounts.py` and `agent/portal_client.py` log an account id
  (or the account's `password_env` name) instead of an email address. `core/logging_config.py`
  itself (log rotation) is a different agent's item and was not touched.
- **PRIV-007** — `scripts/export_subject_data.py <email> [--out dir]`: read-only, exports one
  person's user row (no password hash), organisation, project memberships/ownership, job history,
  chat sessions, audit rows (by user_id, plus any legacy rows still keyed by email/resource_id) and
  event leads with that email into one JSON file.
- **PRIV-008** — `core/user_deletion.py::delete_user(user_id, dry_run=True)` (+
  `scripts/delete_user.py <email> [--execute] [--reassign-to <email>]`): deletes/anonymises a user
  across Postgres (IDENTITY) and SQLite explicitly — there is no FK cascade across that boundary.
  Audit rows are pseudonymised, never deleted. A project the user owns with other members blocks
  the deletion (clear message) unless `--reassign-to` is given. Sessions are revoked first
  (`core.auth_store.revoke_all_user_tokens`). Dry run is the default; no HTTP route exists, by design.
- **PRIV-009** — `core/knowledge_base.py::KnowledgeBase.purge_expired(grace_days, dry_run=True)`
  deletes entries whose `expires_at` has passed (plus the grace period) via the existing
  `delete_entry()` (so the KG/semantic-index cascade still runs). Wired into the existing
  `app.py::cleanup_old_jobs()` loop, gated by `KB_PURGE_EXPIRED_AFTER_DAYS` — **unset by default**
  (no purge; the retention period is a pending legal decision, same posture as PRIV-013/014).
- **PRIV-010** — `core/data_retention.py::run_lifecycle_sweep()` sweeps `job_history`,
  `copilot_chat_sessions` (explicitly cascading to `copilot_chat_messages` — this module's own
  connections never set `PRAGMA foreign_keys=ON`) and `copilot_client_documents` (+ its file on
  disk), each gated by its own `RETENTION_JOB_HISTORY_DAYS` / `RETENTION_CHAT_DAYS` /
  `RETENTION_CLIENT_DOCS_DAYS` (unset = keep forever) and all still needing `RETENTION_ENABLED=true`,
  same three-levels-of-safe-by-default posture as the existing `POLICIES` engine. Wired into
  `cleanup_old_jobs()` alongside the KB purge above. **Known gap, stated not fixed**:
  `copilot_client_documents` has no `INSERT` anywhere in this codebase today — the real per-project
  client-document text lives in ChromaDB (`client_{project_id}`, chunks tagged `source_type=
  client_doc` + `ingested_at`, see `app.py::_ingest_client_doc_bg`), which this sweep does not reach
  (no document id is stored anywhere to join a DB row to its chunks). Closing that needs either a
  document id in chunk metadata at ingest time, or a decision to sweep ChromaDB directly by
  `ingested_at` instead of through this table — a product decision, not made here.
- **PRIV-003/004/005 — provider policy decided, fully fixed (2026-11-24).** Decision (Shailesh): a
  separate curated allow-list is not required — an admin configuring a platform key for a provider
  via `POST /api/admin/platform-keys` (super_admin only) *is* the approval for customer content.
  `ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT` (comma-separated provider ids; **unset = every configured
  provider, no behaviour change**) still exists as an optional, off-by-default restriction for later
  (e.g. one customer's contract forbidding a specific provider) — it is enforced at
  `core/enterprise_provider.py::get_enterprise_providers()` (the fallback cascade skips a disallowed
  provider instead of calling it) and at explicit single-provider selection (refused with a clear
  error, not silently redirected); `DEBATE_PROVIDERS` is filtered through it before
  `core/debate_engine.py` starts, refusing debate mode outright if fewer than 2 approved providers
  remain. **Real gap found and fixed while implementing the decision**: `get_enterprise_providers()`
  — the shared cascade every actual LLM call goes through (test generation, impact analysis, video,
  nav_resolver, debate mode) — read provider keys only from raw `os.environ`, never from the
  DB-backed `platform_api_keys` table `app.py::_resolve_api_key` already consulted for an explicit
  single-provider pick. An admin setting a key through `/api/admin/platform-keys` therefore did
  nothing for most real traffic. Fixed with a small in-memory write-through cache
  (`core/enterprise_provider.py::set_platform_keys_cache`/`set_platform_key_cache_entry`/
  `clear_platform_key_cache_entry`), primed once at startup in `app.py`'s `lifespan()` and updated
  immediately by both platform-key routes; a platform key now wins over the env var, same
  precedence `_resolve_api_key` already used. A per-project override remains out of scope (a
  separate, future decision if ever needed). Tests: `tests/test_customer_content_provider_allowlist.py`.
- **G1-2 (2026-11-23) — which provider served each request is now durably recorded.**
  `core/test_generator.py::call_ai()` was already the one real dispatch chokepoint for test
  generation, impact analysis, video-step consolidation, `core/nav_resolver.py`,
  `core/chat_router.py`, `core/config_platform/llm.py` and `core/copilot/ingestion/
  release_ingester.py` — but its only record of a call was `core/call_trace.py`'s per-job,
  in-memory trace (discarded unless a job explicitly binds one; never a durable audit source).
  `call_ai()` now also calls `_record_provider_call()` on every attempt, success or failure,
  writing an always-on row to the existing `telemetry_events` table (`event_type="provider_call"`,
  provider/model/job_type/duration_ms/error — no token counts, since call_ai works with
  provider-agnostic text, not each provider's raw usage object; that's `core.cost_tracker
  .record_llm_call`'s separate `event_type="llm_call"` row, already wired in
  `core/config_platform/tool_llm.py` and `core/copilot/rag/query_engine.py`). Best-effort, never
  raises. **`generators/fdd_generator.py`'s vision helpers** (`_describe_image_anthropic`/
  `_describe_image_openai`) still call the provider SDK directly for multimodal image-description
  requests, bypassing `call_ai` — its text-only interface doesn't fit an image content block without
  a larger change; the provider allow-list check for that path was added separately, see the
  2026-11-24 entry below. Tests:
  `tests/test_testgen_review_fixes.py::test_record_provider_call_*`, `test_call_ai_records_a_provider_call_*`.
- **G1-2/G1-6 full gateway enforcement (2026-11-23).** The decision from the readiness review: the
  earlier G1-2/G1-6 work above was real but narrower than those rows actually ask for (durable
  logging, and minimization wired into only 3 document-text call sites) — a mandatory, fail-closed
  gateway and gateway-enforced minimization needed building, not just reporting as a gap. Both are
  now enforced **inside `call_ai()` itself**, the one real dispatch chokepoint every one of the 7
  features above shares:
  - **Provider allow-list (G1-2)**: `call_ai()` now calls
    `core.enterprise_provider.is_provider_allowed_for_customer_content(provider)` before dispatching
    to any provider, raising `core.enterprise_provider.ProviderNotAllowedError` (and recording the
    refusal via `call_trace` + `_record_provider_call`) if it isn't allowed — a hard backstop that
    holds even if a future caller bypasses `get_enterprise_providers()`'s own cascade-level filtering
    entirely. The existing earlier, friendlier checks (`app.py::_resolve_api_key`'s 422,
    `core/debate_engine.py`, `core/model_router/router.py`, `core/copilot/rag/query_engine.py`) are
    unchanged — this is defense in depth, not a replacement.
  - **Data minimization (G1-6)**: `call_ai()` now runs `core.data_minimization.minimize_text()` on
    both `system_prompt` and `user_prompt` before every dispatch — covering every caller (including
    `nav_resolver`/`chat_router`/`config_platform/llm.py`/`release_ingester.py`, which previously had
    none), not only the 3 document-text call sites from the earlier pass (which keep their own
    pre-minimization too — redundant but harmless, since `minimize_text()` is idempotent). Still off
    by default (`ENABLE_DATA_MINIMIZATION`), same posture as before.
  - Tests: `tests/test_testgen_review_fixes.py::test_call_ai_refuses_a_disallowed_provider_even_called_directly`,
    `test_call_ai_allows_a_listed_provider`, `test_call_ai_applies_gateway_data_minimization_when_enabled`,
    `test_call_ai_skips_minimization_when_disabled`.
  - **`generators/fdd_generator.py`'s vision helpers** still bypass `call_ai` entirely (direct SDK
    calls for image description) — minimization doesn't apply there (the payload is image bytes, not
    text); the allow-list gap was closed separately, see the 2026-11-24 entry below.
- **`core/copilot/embeddings.py` gateway closed (2026-11-24).** Found while cross-checking G1-2 for
  the enterprise readiness tracker: `embed_texts()` is the one real embedding dispatch point every
  caller shares (`knowledge_service`, `tc_semantic_index`, `vector_store`, every ingestion module) —
  it sent raw text straight to OpenAI's embeddings API whenever `OPENAI_API_KEY` was set, with
  neither the provider allow-list nor data minimization `call_ai()` already enforces for LLM calls.
  Now checks `is_provider_allowed_for_customer_content("openai")` before dispatching (a disallowed
  provider degrades to the local sentence-transformers model, zero-padded to the configured
  dimension — the same shape as an OpenAI call failure already falls back to, never an actual call
  to a disallowed provider) and runs `minimize_text()` on every input when
  `ENABLE_DATA_MINIMIZATION=true`. The local-model path is untouched (nothing leaves the process on
  that path, so minimization isn't needed there). Tests: `tests/test_embeddings_gateway.py`.
- **`generators/fdd_generator.py`'s vision gateway closed (2026-11-24).** `_describe_image()` — the
  one real image-description dispatch point every FDD source file goes through — called the
  provider SDK directly with no allow-list check, the one real gap left open by the three entries
  above. In practice the provider reaching it was always already validated for the whole job before
  any file is processed (`app.py::_resolve_api_key` for `/fdd/generate`'s single explicit provider,
  `get_enterprise_providers()`'s cascade for `/enterprise/fdd/generate` — both allow-list filtered),
  so this wasn't a live bypass in today's call paths; it's now also checked at the dispatch point
  itself (`is_provider_allowed_for_customer_content(provider)` before building the request, same
  hard-backstop pattern as `call_ai()` and `embeddings.py` above), so a future caller reaching this
  function with an unvalidated provider can't silently send image content to a disallowed one.
  `call_ai`'s text-only interface still doesn't fit an image content block, so this function
  continues to call the provider SDK directly rather than going through `call_ai` itself — closing
  that properly needs the larger multimodal-interface change, still not done. Data minimization
  doesn't apply here (the payload is image bytes, not text). Tests: `tests/test_fdd_vision_gateway.py`.
- **PRIV-013 (2026-11-23) — applied to the real local `data/portal.db`.** Shailesh approved the
  trigger migration and a 1-year `audit_log` retention period
  (`RETENTION_AUDIT_LOG_DAYS=365`, `.env`). `data/portal.db`'s `trg_audit_log_no_delete`/
  `trg_audit_log_no_update` are now the conditional form (a row is deletable only under an
  authorized, archived retention run; ad-hoc `DELETE` still aborts — verified directly). A dry run
  against the real DB reports `eligible_rows: 0` today (every row is under a year old), so nothing
  has actually been purged yet. See `docs/security/privacy-data-governance-tracker.md`'s PRIV-013
  entry for the full detail.
- **PRIV-028 (fixed 2026-11-24)** — `init_db()`'s `CREATE TRIGGER`/`CREATE TABLE` statements in
  `core/database.py` now create the `retention_authorizations` table and the same conditional,
  authorization-gated `trg_audit_log_no_delete`/`trg_event_leads_no_delete` bodies the PRIV-013
  migration already applied live to `data/portal.db` — every *new* database now starts in that
  state directly, no separate per-environment migration needed. Existing databases are unaffected
  (`CREATE TRIGGER IF NOT EXISTS` never recreates an existing differently-bodied trigger). Tests:
  `tests/test_data_retention.py`.
- **VAPT-030 remainder (2026-11-13 pass)** — re-checked every named area. `core/test_generator.py`'s
  requirement-extraction pass and Automation Studio discovery (`core/automation_studio/discovery.py`)
  were already fenced/neutralised on `develop` (ahead of the 2026-11-10 re-verification note, which
  still called them open — that note is now stale). Three builders that still embedded raw text were
  found and wrapped with `core/prompt_safety.py::fence()`: `core/impact_analyzer.py`'s release-notes
  content (both the single-pass and the per-excerpt chunked path), `generators/fdd_generator.py`'s
  `synthesize_content()` (the combined source-file text, before the two-pass extraction), and
  `core/video_analyzer.py`'s `consolidate_to_test_case()` (vision-extracted raw steps — a recorded
  screen can show arbitrary text). `with_untrusted_rule()` already covers the two central call sites
  for the system-prompt-level rule. No prompt's structural format (what its own parser depends on)
  changed — only the embedded text itself is now fenced. FDD's later test-case-generation passes
  (`generate_test_cases_from_frs` and friends) work from already-LLM-extracted structured JSON
  (`functional_requirements`, etc.), not raw document text, and were left as-is, matching the same
  distinction `test_generator.py`'s own extraction-vs-generation split already makes. Config platform's
  `tool_llm.chat_turn` and `core/design_extraction.py` were checked and have no separate raw-text
  embedding path outside the two central call sites. Tests: `tests/test_vapt_030_remainder_fencing.py`.
