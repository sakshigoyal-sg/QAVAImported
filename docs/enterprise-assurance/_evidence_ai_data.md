# Evidence: AI/LLM Providers, Data Flow, Retention, Knowledge Sharing

Repo: oracle_test_framework · Branch: develop · Commit assessed: `25f6c81e8bab3bcac36eaa6704c107b80fc16f64`
Read-only investigation. No code was changed to produce this file.

Status labels used below: **IMPLEMENTED AND VERIFIED**, **IMPLEMENTED, NOT LIVE-VERIFIED**, **PARTIALLY IMPLEMENTED**, **DESIGNED / PLANNED**, **NOT IMPLEMENTED**, **UNKNOWN / REQUIRES CONFIRMATION**.

---

## 1. LLM / embedding providers actually wired into code

Single factory function, `create_ai_client(provider, api_key)` at `core/test_generator.py:309-396`. This is the one chokepoint every generation/analysis feature uses to get a provider client. Verified by reading the function body directly (not inferred from docs):

| Provider | Evidence | Client construction |
|---|---|---|
| `anthropic` | `core/test_generator.py:312-317` | `anthropic.Anthropic(api_key=api_key, timeout=300.0)` |
| `openai` | `core/test_generator.py:319-324` | `openai.OpenAI(api_key=api_key, timeout=300.0)` |
| `groq` | `core/test_generator.py:326-333` | `openai.OpenAI(api_key=api_key, base_url="https://api.groq.com/openai/v1", ...)` — OpenAI-SDK-compatible endpoint. Comment at line 329-330 states "Groq ToS: API data is never used for model training" — **this is an unverified comment, not a technical control**; classify as UNKNOWN/REQUIRES CONFIRMATION, see §13.
| `cerebras` | `core/test_generator.py:335-340` | `openai.OpenAI(..., base_url="https://api.cerebras.ai/v1", ...)` |
| `togetherai` | `core/test_generator.py:342-347` | `openai.OpenAI(..., base_url="https://api.together.xyz/v1", ...)` |
| `openrouter` | `core/test_generator.py:349-364` | `openai.OpenAI(..., base_url="https://openrouter.ai/api/v1", default_headers={"X-Title": "Oracle Test Framework", "HTTP-Referer": "https://localhost"})`. Comment: "opt out of prompt training/logging where supported" — again a comment/intent, **not an enforced header** (no `X-OpenRouter-...-opt-out` or documented zero-retention param is actually sent). UNKNOWN/REQUIRES CONFIRMATION. |
| `oci` (Oracle Cloud Infrastructure Generative AI) | `core/test_generator.py:366-393` | Uses `oci.generative_ai_inference.GenerativeAiInferenceClient`; `api_key` param is actually a JSON blob of OCI config fields (user, fingerprint, tenancy, region, key_file/key_content), not a bearer token. |
| `gemini` | `core/test_generator.py:384-393` | `google.genai.Client(...)` (Google GenAI SDK) |

**8 providers confirmed wired today**, matching CLAUDE.md's list exactly: Anthropic, OpenAI, Groq, OpenRouter, Together, Cerebras, Gemini, OCI. Status: **IMPLEMENTED AND VERIFIED** (code path exists and is directly callable; whether a given deployment has any of these keys configured is a separate, deployment-specific question — see §5).

`core/model_router/registry.py` (`KNOWN_MODELS` dict) separately hardcodes cost/quality/latency metadata for a curated subset of models (Anthropic Claude Sonnet/Opus/Haiku, OpenAI GPT-4o/mini + text-embedding-3-small, Groq's two `openai/gpt-oss-*` models, Gemini 2.5/2.0 Flash) used only for `ModelRouter.route()`'s scoring — this is a cost/quality optimizer, not a second provider-wiring path; actual API calls still go through `create_ai_client`. Note the registry's own code comment at `core/model_router/registry.py:72-78`: two Groq model IDs were silently retired by Groq in 2026-09 (one real impact-analysis job 404'd) and the cost/quality figures for the replacement IDs are carried over **unverified, not re-benchmarked** — flag as a live operational caveat, not a security issue per se.

`core/config_platform/tool_llm.py:30,41-42,48-113` is a **separate**, narrower LLM entry point used only by the Configuration Assistant (ADR-087, see §3c): it calls either `anthropic.Anthropic` directly (default model `claude-opus-5-5`, overridable via `CONFIG_AGENT_ANTHROPIC_MODEL`) or, via `core.test_generator.create_ai_client`, any OpenAI-compatible enterprise provider from `get_enterprise_providers()` (`core/enterprise_provider.py`).

---

## 2. Debate mode — same prompt sent to multiple distinct external providers

`core/debate_engine.py`. Gated by `ENABLE_DEBATE_MODE` (checked at `core/debate_engine.py:731`) and `DEBATE_PROVIDERS` (parsed at `core/debate_engine.py:778-793`).

**Confirmed: yes, debate mode fans the identical prompt out to every configured participant provider in parallel, and later phases pass the raw model outputs themselves (not just the original prompt) to other providers.**

Phase 1 — parallel generation (`core/debate_engine.py:574-593`):
```python
def _parallel_generate(self, system_prompt: str, user_prompt: str) -> Dict[str, str]:
    results: Dict[str, str] = {}
    def _call(p: Participant) -> Tuple[str, str]:
        raw = _call_provider(p.provider, p.model, system_prompt, user_prompt,
                              self._max_tokens, p.role_system_prompt)
        return p.role_id, raw
    with ThreadPoolExecutor(max_workers=len(self._participants)) as pool:
        futures = {pool.submit(_call, p): p for p in self._participants}
        ...
```
The **same** `system_prompt`/`user_prompt` — which, for test-generation or impact-analysis debate, is built from the customer's uploaded document text or release-impact context (see §3) — is sent concurrently to every `Participant.provider` configured in `DEBATE_PROVIDERS` (e.g. `anthropic` + `groq` simultaneously).

Phase 2 — cross-critique (`core/debate_engine.py:597-630`): each participant is additionally sent **another** participant's full raw response as the body of a critique prompt:
```python
prompt = template.format(response=raw_responses[target_role_id])
raw = _call_provider(reviewer.provider, reviewer.model, "You are an expert AI output reviewer...", prompt, 2000, ...)
```
So Provider A's complete generated output (which may itself echo back customer document content it was given in Phase 1) is forwarded verbatim to Provider B for critique. This is a second, distinct customer-data-to-multiple-providers path beyond the Phase 1 fan-out.

**Status: IMPLEMENTED AND VERIFIED** (code is real and unconditional once the flag/env var are set) — this is the single most material "data goes to N external companies simultaneously" fact in the codebase and should be called out explicitly and prominently in the governance document, including the Phase 2 cross-contamination detail (not just Phase 1 fan-out), since most readers will assume "debate mode" means only the first phase.

No code path found that restricts which project/customer may trigger debate mode, or that redacts/strips customer content before the Phase-1/Phase-2 calls — it runs on whatever `system_prompt`/`user_prompt` the calling feature already built.

---

## 3. What actually goes into prompts — three traced flows

### (a) Test-case generation from an uploaded FDD/TDD/BRD

`core/test_generator.py:extract_requirements()` (line 1120 on). The uploaded document is parsed (`core/document_parser.py`, not read in depth here) into `parsed.raw_text` — the **full extracted text of the customer's document** — then:

```python
full_text = parsed.raw_text
SECTION_SIZE = 28000  # ~7k tokens per section
...
for i in range(0, len(full_text), SECTION_SIZE):
    sections.append(full_text[i:i + SECTION_SIZE])
```//`core/test_generator.py:1131,1132,1166-1167`

Each 28,000-character section of the **actual customer document content** (not a summary, not metadata) is sent as the user prompt body to whichever provider/model the project or user has configured (`core/test_generator.py:_extract_section`, not traced further, but it is the function that actually calls the provider client built by `create_ai_client`). There is no redaction, anonymization, or PII-stripping step observed between `parsed.raw_text` and the outbound LLM call.

**Status: IMPLEMENTED AND VERIFIED.** Full document text (potentially containing employee names, supplier names, business-process detail, org-specific terminology) is sent to the external LLM provider configured for that generation run.

### (b) Release impact analysis

`core/impact_analyzer.py:analyze_release_impact()` (line 2707 on). Input is `release_text` — truncated to the first 32,000 characters (`_smart_truncate(release_text or "", max_chars=32_000)`, line 2797) plus an 8,000-character pre-scan (line 2768). In the demo/release-intelligence flows this text is normally Oracle's own public release notes (not customer-confidential), but the parameter accepts arbitrary pasted text from the calling UI — if a user pastes customer-specific commentary into the release-text box, that text is sent to the LLM verbatim, truncated only by length, with no content-based filtering.

Separately, `project_integration_rows` (customer integration metadata — names of the customer's actual configured integrations) is passed into this function (line 2715) but **is only used in deterministic, local Python post-processing** (`_apply_evidence_classification`, line ~3128-3141) to classify findings against a grounded catalog — it is **never included in the LLM prompt itself**. This is a positive finding: customer integration names stay local to this specific flow.

**Status: IMPLEMENTED AND VERIFIED** for the release-text-to-LLM path (classify as customer-data-bearing only when the user pastes customer-specific release commentary, which the UI does not prevent); **IMPLEMENTED AND VERIFIED, no LLM exposure** for the integration-rows path specifically.

### (c) Configuration Assistant (ADR-087, project-scoped Fusion planning assistant)

Route: `POST /api/config-platform/projects/{id}/assistant/chat` (`core/config_platform/routes.py:372-378`) → `agent/config_assistant.py:chat()` (line 154).

This is the most sensitive of the three flows: the assistant is **tool-using** and one of its tools reads real Fusion configuration data:

```python
def _snapshot(project_id: int, environment_id: int) -> Optional[dict]:
    s = store.latest_snapshot(project_id, environment_id, "PER_MANAGE_DEPARTMENT")
    ...
    return {"snapshot_id": s["id"], "captured_at": s["captured_at"], "rows": s["rows"][:200]}
```
(`agent/config_assistant.py:120-124`) — `get_snapshot` is one of the two tools exposed to the model (`agent/config_assistant.py:72-75`). When invoked, up to 200 rows of a customer's actual Fusion Departments configuration (department names, hierarchy, business-unit data — read back from a real connected Fusion environment, per `core/fscr/`) are serialized into the tool-result content and fed back into the conversation:

```python
out = dispatch(project_id, user_id, b["name"], dict(b["input"] or {}), created)
results.append({"type": "tool_result", "tool_use_id": b["id"], "content": json.dumps(out, default=str)[:50000]})
```
(`agent/config_assistant.py:181-184`)

The model backing this (`core/config_platform/tool_llm.py:30,41-42`) defaults to Anthropic (`claude-opus-5-5`, overridable via `CONFIG_AGENT_ANTHROPIC_MODEL`), but falls back to any OpenAI-compatible provider in the server's enterprise-key pool (`get_enterprise_providers()`) if Anthropic is unavailable — meaning this customer Fusion configuration data could, depending on server-side key availability at call time, be routed to a provider other than Anthropic without the customer being told which provider actually served a given turn (the response does carry `provider`/`model` fields back to the caller, `agent/config_assistant.py:177`, so it is at least auditable after the fact, just not guaranteed stable across turns).

**Status: IMPLEMENTED AND VERIFIED.** Real Fusion configuration-record data (when an environment is connected and a snapshot has been read) is sent to an external LLM provider as part of this assistant's planning loop. This is the single most important "Fusion data → external AI provider" fact for the governance document's Section 9/10 and must be flagged clearly, including the non-deterministic provider-selection-at-fallback-time detail.

---

## 4. Embeddings

`core/copilot/vector_store.py` — ChromaDB, `chromadb.PersistentClient(path=CHROMA_DIR)` (line 32). Collections (line 15-18):

| Collection | Purpose |
|---|---|
| `global_oracle_knowledge` (`COLLECTION_ORACLE`) | Oracle docs / YouTube ingestion — shared, not project-scoped |
| `global_oracle_redwood` (`COLLECTION_REDWOOD`) | Redwood navigation — shared |
| `client_{project_id}` (`COLLECTION_CLIENT`) | **Per-project** — confirmed project-id-scoped collection naming, a real isolation boundary at the Chroma-collection level |
| `kg_test_cases` (`COLLECTION_KG_TC`) | Semantic index of generated test cases (not raw customer docs) |

Embedding generation — `core/copilot/embeddings.py:1-70`:
```python
_USE_OPENAI = bool(os.environ.get("OPENAI_API_KEY", "").strip())
...
def embed_texts(texts: list) -> list:
    if _USE_OPENAI:
        client = _get_openai_client()
        ... response = client.embeddings.create(model=OPENAI_MODEL, input=batch) ...
    # else: local sentence-transformers all-MiniLM-L6-v2, no network call
```

**This is a global switch, not limited to the local-corpus ingestion path.** CLAUDE.md's "Local-corpus RAG... (2026-10-05)" section states the 26D local-corpus ingestion specifically used "local sentence-transformers embeddings, zero network, zero LLM call" — that description is accurate **only when `OPENAI_API_KEY` is unset in the deployment's environment**. The same `embed_texts()` function is the **only** embedding function used by:
- `core/copilot/ingestion/*.py` (Oracle docs, GitHub, YouTube, release notes — all public/Oracle content)
- `core/tc_semantic_index.py` (internal generated test cases)
- **`app.py:_ingest_client_doc_bg()` (line 8605-8630+) — real customer-uploaded project documents**, confirmed below.

```python
def _ingest_client_doc_bg(file_path, project_id, original_name, user_id):
    """Background task: parse → chunk → embed → upsert to client collection."""
    ...
    parsed = parse_document(file_path)
    raw_text = parsed.get("full_text", "") or "\n".join(...)
    chunks = chunk_text(raw_text)
    embeddings = embed_texts(chunks)
    ...
```
(`app.py:8605-8619`) — fed from `POST /api/.../upload` (line ~8577-8602: accepts `.pdf/.docx/.xlsx/.txt`, 20 MB hard cap, saved under `UPLOAD_DIR`, then embedded).

**Status: PARTIALLY IMPLEMENTED / environment-dependent.** Whether real customer document chunks are embedded locally (no network call) or sent to OpenAI's embeddings API is determined entirely by whether `OPENAI_API_KEY` happens to be set in the server's `.env` — which this read-only review of the committed repo cannot determine (no `.env` file is committed, and per the "Credential Materialization" sandbox rule this session does not read live `.env` contents). **This must be surfaced to the reader as UNKNOWN / REQUIRES CONFIRMATION FROM DEPLOYMENT CONFIG, not asserted either way** — it is a real, binary fork in the data-flow diagram depending on one environment variable, and the document should show both branches explicitly rather than picking one.

---

## 5. Credential storage for LLM provider keys

Per-user keys: `api_keys` table, `core/database.py` (DDL ~line 215, `encrypted_key TEXT NOT NULL`). Write path `core/database.py:2324-2334` (`encrypt_api_key(raw_key.strip())` before INSERT, `ON CONFLICT ... encrypted_key = excluded.encrypted_key`). Read path `core/database.py:2338-2347` (`decrypt_api_key(row["encrypted_key"])`). Both use the shared Fernet key machinery (`_init_fernet()`, `core/database.py:33-56`, key material at `data/.fernet_key`).

Exposed to the frontend via login/`/auth/me`-style responses as `saved_keys` (masked, `_mask_saved_keys()`, `app.py:2395`) and `saved_providers` (bare provider-name list, no secret material) — confirmed at `app.py:2443,2457-2458,2464,2473-2474`. A real login response captured this session shows exactly this shape: `"saved_keys":{},"saved_providers":[]` for an account with none configured — consistent with the code.

Server-side "enterprise" (InfoBeans-managed) keys used as the fallback pool (`core/enterprise_provider.py:get_enterprise_providers()`) are environment-variable-sourced (not traced further here — separate from the per-user Fernet-encrypted `api_keys` table).

**Status: IMPLEMENTED AND VERIFIED** for per-user key storage (Fernet-encrypted at rest in SQLite, masked on read).

---

## 6. Agent memory (tenant scoping, Redis)

`agent/memory.py` — the file's **own header comment is the most authoritative evidence here**:
> "no project/tenant scoping of any kind — quality_scores (keyed by job_id) and ... core.scope_context before trusting a payload project_id, the same way ... cross-tenant leak the moment it's reachable." (`agent/memory.py:6-20`, paraphrased/truncated by the file's own prose — read directly for exact wording)

Also directly stated: `agent/memory.py:12` — "never imported by app.py" — i.e. the whole `AgentMemory` module is reachable only via `run_agent.py` (the standalone CLI autonomous-agent entry point), **not via any HTTP route**. This independently corroborates CLAUDE.md's "Known gap, stated not fixed" claim (G1-1 section) rather than merely repeating it.

`agent/redis_memory.py` — `_ENABLED = os.environ.get("ENABLE_REDIS", "false").lower() in ("1","true","yes")` (line 28), i.e. off by default. `agent/memory.py:309-311` confirms the write path is wrapped as "hybrid write to Redis (no-op when ENABLE_REDIS=false or Redis unavailable)" — consistent with the "Redis is best-effort, JSON is always source of truth" architectural claim in CLAUDE.md.

**Status: IMPLEMENTED AND VERIFIED** — no tenant scoping exists in AgentMemory, confirmed by the module's own code comments; real-world exposure today is low because the module has no HTTP-reachable caller, but this is an architectural landmine for any future mesh/agent capability that does wire it up (as CLAUDE.md already flags).

---

## 7. Data retention / deletion — enforced vs. merely-declared

| Data category | Deletion/retention mechanism found | Status |
|---|---|---|
| Generated job outputs (Excel/JSON/Word/PDF under `outputs/`) | `app.py:cleanup_old_jobs()` (line 1861-1920+), a background `while True` loop: deletes `job.output_*_path` files once `now - job.created_at > JOB_EXPIRY_SECONDS`, also auto-fails stalled jobs (>600s in "processing"), evicts oldest jobs once `JOB_STORE` exceeds `MAX_JOB_STORE_SIZE`. **This operates on an in-memory `JOB_STORE` dict**, not a persisted DB table — job *metadata* itself is process-lifetime only (lost on restart) in addition to being time-expired. | IMPLEMENTED AND VERIFIED (for output files + in-memory job records) |
| Uploaded source documents (`UPLOAD_DIR`, e.g. customer FDD/TDD/BRD originals) | **No deletion code found anywhere.** `UPLOAD_DIR` is written at 3 sites (`app.py:1630,4435,8589`); grepped the whole of `app.py` for any corresponding `os.remove`/cleanup tied to `UPLOAD_DIR` and found none. Files persist on local disk indefinitely once uploaded. | **NOT IMPLEMENTED** |
| Knowledge Base entries (`knowledge_base/*.json`) | `expires_at` field is written on every new KB entry (`core/knowledge_base.py:170,460`, `_KB_TTL_DAYS` from creation time) **but is never read back anywhere as a filter or cleanup trigger** — grepped for any `expires_at` comparison/cleanup logic outside the auth-token table and found none for KB. The field is set and then ignored; no cron/cleanup job purges expired entries. Manual deletion exists: `DELETE /kb/entries/{kb_id}` (`app.py:3944-3948`, privileged-only), so deletion is possible but only on explicit admin action, never automatic. | **PARTIALLY IMPLEMENTED** (manual delete yes; automatic TTL enforcement despite the field's name — no) |
| Chat / copilot sessions | `DELETE /api/copilot/sessions/{session_id}` exists (`app.py:7985-7986`) — explicit, user/admin-triggered. No automatic expiry found. | PARTIALLY IMPLEMENTED (manual only) |
| Vector DB / embeddings (ChromaDB) | No deletion code found tied to KB-entry delete or session delete — i.e. deleting a KB entry or chat session does **not** appear to cascade-delete any corresponding Chroma vectors (not exhaustively traced into every ingestion path, but no cascade call was found from either DELETE handler into `core/copilot/vector_store.py`). | **UNKNOWN / likely NOT IMPLEMENTED** — flag as an open item rather than asserting absence with full certainty, since this was not traced through every ingestion function. |
| Audit log (`core/audit.py` / its backing table) | No DELETE route or cleanup job found for audit records. Consistent with "append-only" intent, but note §Security-evidence-file for whether this is cryptographically tamper-evident or just an un-pruned plain table — that distinction belongs in the auth/security evidence file, not here. | NOT IMPLEMENTED (no deletion — by design, but also no retention-driven purge, so storage grows unbounded) |
| Agent memory (`agent/memory.py`'s JSON-backed store) | Not traced for expiry in this pass — flag UNKNOWN. | UNKNOWN |
| Revoked JWT tokens | **Only category with a real, enforced TTL-based cleanup**: `core/auth_store.py:116` — `DELETE FROM revoked_tokens WHERE expires_at < ?` | IMPLEMENTED AND VERIFIED |
| Backups | See §9 — none exist, so "backup retention" is not applicable; there is nothing to retain or expire. | NOT IMPLEMENTED (no backups at all) |

**Headline finding for the document:** of all the data categories inventoried, only (a) revoked-token rows and (b) time-boxed in-memory job output files have real, automatic, enforced deletion. Everything else — most importantly the raw uploaded customer documents — persists indefinitely with no automatic retention/deletion control, despite one field (`expires_at` on KB entries) visually suggesting otherwise to a casual code reader.

---

## 8. Knowledge-sharing / global-promotion model

`core/knowledge_base.py` — every entry-creation call site sets the triad of scoping fields to the same fixed, narrowest values, with **no variation observed anywhere in the file**:
```python
"scope_level": "project",
"knowledge_tier": "private",
"provenance_status": "resolved",   # or "quarantined" for legacy-migrated entries
```
(repeated verbatim at `core/knowledge_base.py:163-165, 453-455, 519-521, 975-977, 1030-1032`, and again at 1137-1139 with a comment that removes any ambiguity:)
```python
# scope_level beyond "project" has no write path yet.
"scope_level": entry.get("scope_level", "project"),
```
(`core/knowledge_base.py:1135-1137`)

Searched `core/knowledge_base.py` and `core/knowledge_graph/` for `"global"`, `"shared"`, `"promote"` — the only global-scope writer found is `core/knowledge_graph/producers/release_relationships.py`'s `GOVERNED_GLOBAL` entities (CLAUDE.md's documented, pre-vetted Oracle release-relationships ingestion, sourced from an already-QC'd **external** file, not from any customer's data) — this is a separate, Oracle-reference-data pipeline, not a customer-knowledge-promotion mechanism.

**Status: NOT IMPLEMENTED.** There is no code path today — automatic or human-approved — that takes a customer-specific KB entry and elevates its `scope_level`/`knowledge_tier` to anything broader than `project`/`private`. The "Candidate shared learning → Approved shared learning" promotion pipeline described conceptually in governance planning documents does not exist in code yet; it is purely a future design, correctly described in CLAUDE.md as "no write path yet." This is good news for the governance document's customer-isolation claims, but should be stated plainly as **DESIGNED / PLANNED, not built**, so Section 5 of the main document doesn't imply a promotion workflow with review gates exists when it doesn't.

---

## 9. Backups

`docker-compose.yml` — read in full. Three services: `redis`, `postgres`, `qdrant`, all bound to `127.0.0.1` only (a real, confirmed network-exposure control, called out in the file's own header comment: "none of these services has authentication strong enough to sit on a network interface"). **No backup service, no scheduled dump, no S3/object-storage sync, no `pg_dump` cron job anywhere in the compose file or in `scripts/`.**

Notably, Redis is started with `--save ""` (`docker-compose.yml`, redis service `command:`), which **explicitly disables Redis's own RDB snapshot persistence** — i.e. not only is there no external backup of Redis, Redis itself is configured to not even persist to its own disk across restarts. This is a deliberate choice (Redis holds a best-effort cache per CLAUDE.md, "JSON is always source of truth"), but it does mean Redis content is always ephemeral by design, which the document should state as a design feature, not a gap, for that specific store.

SQLite (`data/portal.db`, the primary datastore for JOBS/AUTOMATION/KNOWLEDGE/SYSTEM domains per CLAUDE.md) and the Fernet key file (`data/.fernet_key`) have **no backup mechanism found anywhere** in this repository — no `scripts/backup_*.py`, no cron reference, no documented external backup procedure.

**Status: NOT IMPLEMENTED.** No backup, restore-testing, or disaster-recovery automation exists in the codebase for any datastore. This should be stated as a flat, unqualified gap in Section 13 (Business Continuity) — do not infer an assumed infrastructure-level backup (e.g. "the hosting provider probably snapshots the disk") without separate confirmation from whoever operates the actual deployment; that is CUSTOMER-DEPENDENT / INFOBEANS-DEPENDENT infrastructure information this repository cannot answer.

---

## 10. File uploads — type/size controls, malware scanning, storage location

Confirmed at `app.py` (the project-document-upload route feeding `_ingest_client_doc_bg`, ~line 8577-8602):
```python
allowed = {".pdf", ".docx", ".xlsx", ".txt"}
suffix = Path(file.filename or "").suffix.lower()
if suffix not in allowed:
    raise HTTPException(400, ...)
...
if len(content) > 20 * 1024 * 1024:   # 20 MB hard cap
    raise HTTPException(413, "File too large (max 20 MB)")
async with aiofiles.open(save_path, "wb") as fh:
    await fh.write(content)
```
- Extension allowlist: enforced (extension check only — **not** a magic-byte/content-type verification; a file renamed to `.pdf` with different actual content would pass this check).
- Size cap: enforced, 20 MB.
- Storage: local disk only, under `UPLOAD_DIR` (a path under the application server's own filesystem — confirmed no S3/Azure Blob/GCS integration anywhere in `app.py` or `core/` for uploaded files).
- Malware/antivirus scanning: **no scanning library, no ClamAV integration, no external scan-API call found anywhere in the upload path or `core/document_parser.py`.** Grepped for `clamav`, `virus`, `malware`, `scan` near upload handling — no hits.
- The separate `kb_upload` route (`app.py:3950-3966`) reuses a similar size-limited read (`_read_upload_limited`, `MAX_FILE_SIZE_MB`) but is `require_privileged()`-gated (admin-only), somewhat narrowing exposure for that specific ingestion path.

**Status: PARTIALLY IMPLEMENTED.** Extension allowlist and size cap are real, enforced controls (good baseline hygiene). Content-type/magic-byte validation and malware scanning are both **NOT IMPLEMENTED** — any malicious payload disguised with an allowed extension (e.g. a macro-laden `.docx` or a crafted `.pdf`) would be accepted, stored to local disk, and handed to the document-parsing library with no scan step.

---

## Summary table for quick reference in the main document

| # | Claim | Status |
|---|---|---|
| 1 | 8 LLM providers wired (Anthropic/OpenAI/Groq/OpenRouter/Together/Cerebras/Gemini/OCI) | IMPLEMENTED AND VERIFIED |
| 2 | Debate mode sends identical prompt to 2+ providers in parallel, then cross-forwards raw outputs between providers | IMPLEMENTED AND VERIFIED |
| 3a | Full uploaded-document text (28k-char chunks) sent to LLM for test generation | IMPLEMENTED AND VERIFIED |
| 3b | Release-impact prompt uses pasted release text (32k-char truncation); customer integration metadata stays local, never in-prompt | IMPLEMENTED AND VERIFIED (split claim) |
| 3c | Configuration Assistant can read real Fusion snapshot rows (up to 200) and feed them to an LLM, with non-deterministic provider fallback | IMPLEMENTED AND VERIFIED |
| 4 | Embeddings for real customer-uploaded documents go to OpenAI's API vs. stay fully local, decided solely by whether `OPENAI_API_KEY` is set | UNKNOWN / REQUIRES CONFIRMATION FROM DEPLOYMENT CONFIG |
| 5 | Per-user LLM keys Fernet-encrypted at rest, masked on API responses | IMPLEMENTED AND VERIFIED |
| 6 | AgentMemory has zero tenant scoping; not reachable via any HTTP route today | IMPLEMENTED AND VERIFIED (both the gap and the current low-exposure mitigation) |
| 7 | Automatic retention/deletion exists ONLY for revoked tokens and time-boxed in-memory job output files; uploaded source documents and KB entries persist indefinitely | PARTIALLY IMPLEMENTED (two narrow exceptions; everything else is a gap) |
| 8 | No code path promotes customer-private KB data to a globally shared tier | NOT IMPLEMENTED (by design intent, confirmed absent in code — good for isolation claims, bad if the doc implies a promotion workflow exists) |
| 9 | No backups exist for any datastore (SQLite, Fernet key, Postgres, Qdrant); Redis explicitly disables even its own local persistence | NOT IMPLEMENTED |
| 10 | Uploads: extension allowlist + 20MB cap enforced; no magic-byte check, no malware scanning | PARTIALLY IMPLEMENTED |

## Note on provider data-retention/training claims

Nowhere in the codebase is there a technical control (header, API parameter, or configuration) that verifiably enforces zero-retention or no-training behavior from any provider — the only artifacts found were two source-code **comments** (Groq ToS claim, OpenRouter "opt out where supported" claim) asserting an intent, not a verified, enforced mechanism. Any statement in the final document about a provider's retention or training policy must be sourced from that provider's own current, dated Terms of Service / DPA — not from these comments — and marked UNKNOWN / REQUIRES CONFIRMATION until legal/procurement verifies the current provider agreements.
