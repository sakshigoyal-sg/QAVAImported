# Skill: Oracle Release Background Ingestion

Use this skill when the user asks about ingesting a new Oracle release (26B, 26C, etc.), checking ingestion status, adding a new release to the auto-ingest list, configuring the cron schedule, or understanding how the portal stays current with Oracle's What's New content.

---

## What It Does

On every server startup, the system automatically detects whether each configured Oracle release has been ingested. If not, it fetches Oracle documentation pages in a background thread and stores:

1. **KB entries** — `knowledge_base/impact_analysis/kb_*_<module>_<release>.json` — used directly by impact analysis jobs as few-shot examples
2. **ChromaDB chunks** — embedded release content for the RAG Copilot (requires `OPENAI_API_KEY` for embeddings)
3. **Discovered agents** — `data/discovered_agents_<RELEASE>.json` — AI agents found in release text, merged with the hardcoded registry at runtime
4. **State file** — `data/release_ingestion_state.json` — tracks which releases are done, prevents re-fetching

---

## Automatic Behaviour

```
Server startup
  → scheduler.startup_release_check()  (background thread, non-blocking)
      → for each release in AUTO_INGEST_RELEASES:
          → if not ingested → run_release_ingestion(release)

Weekly cron (Monday 6am UTC, INGESTION_CRON_RELEASE_CHECK)
  → run_release_check()
      → same loop — picks up new releases or re-runs incomplete ones
```

**Currently configured:** `AUTO_INGEST_RELEASES=26B,26C` (env var, comma-separated — default per `core/copilot/ingestion/scheduler.py`)

---

## Adding a New Release (e.g. 26C)

1. **Add source URLs** in `core/copilot/ingestion/release_ingester.py`:
```python
_RELEASE_SOURCES["26C"] = [
    ("Financials Release Guide", "Finance", "https://docs.oracle.com/en/cloud/saas/financials/26c/release-guide/"),
    ("HCM Release Guide",        "HCM",     "https://docs.oracle.com/en/cloud/saas/human-resources/26c/release-guide/"),
    # ... etc
]
```

2. **Add known AI agents** in `core/impact_analyzer.py` → `KNOWN_AI_AGENTS_BY_RELEASE["26C"] = [...]`

3. **Update .env**:
```bash
AUTO_INGEST_RELEASES=26B,26C
```

4. Restart server — 26C ingestion starts automatically.

---

## Manual Trigger via API

```bash
# Trigger 26B ingestion in background
curl -X POST -H "Authorization: Bearer <token>" \
  -F "oracle_release=26B" -F "force=false" \
  http://localhost:8000/api/release-ingestion/trigger

# Check status of all releases
curl -H "Authorization: Bearer <token>" \
  http://localhost:8000/api/release-ingestion/status
```

Status response:
```json
{
  "ingestion_running": false,
  "releases": {
    "26B": {
      "ingested": true,
      "last_ingested_at": "2026-06-29T13:32:03Z",
      "pages_fetched": 10,
      "chunks_created": 0,
      "kb_entries_saved": 5,
      "ai_agents_found": 2
    }
  }
}
```

---

## How 26B Content Feeds Impact Analysis

```
Oracle 26B pages fetched
  → knowledge_base/impact_analysis/kb_*_<module>_26B.json  (5 entries, one per module)

User runs impact analysis on a 26B release notes PDF
  → kb.retrieve_impact_examples("HCM", "26B")
      → scores all KB entries → top 3 returned as few-shot examples
      → injected into impact_analyzer prompt

KNOWN_AI_AGENTS_BY_RELEASE["26B"]  (7 hardcoded agents)
  + data/discovered_agents_26B.json (agents found in fetched pages)
  → merged at runtime by _detect_ai_capabilities()
  → authoritative fallback when LLM misses AI agents in release notes
```

---

## URL Source Strategy

| Source | URL Pattern | Status |
|---|---|---|
| `docs.oracle.com/*/26b/release-guide/` | Release guides (plain HTML) | ✅ Works |
| `docs.oracle.com/*/26b/` | Product docs index | ✅ Works |
| `oracle.com/*/cloud/readiness/26b/` | Readiness "What's New" SPA | ❌ Requires JS (httpx gets 403) |

The readiness URLs are left as commented-out reference in `_RELEASE_SOURCES` — enable if/when a headless browser or static fallback is available.

---

## ChromaDB vs KB-Only Mode

| Condition | ChromaDB | KB JSON | Impact Analysis |
|---|---|---|---|
| `OPENAI_API_KEY` set | ✅ Chunks embedded | ✅ Saved | ✅ Full |
| No `OPENAI_API_KEY` | ❌ Skipped | ✅ Saved | ✅ Full (KB only) |

KB JSON entries are the primary value for impact analysis — ChromaDB is for the RAG Copilot. The system works fully without `OPENAI_API_KEY`, just without semantic search in the copilot.

---

## State & Re-runs

```bash
# Check current ingestion state
cat data/release_ingestion_state.json | python3 -m json.tool

# Check discovered agents
cat data/discovered_agents_26B.json | python3 -m json.tool

# Force re-ingest (picks up new pages)
curl -X POST -H "Authorization: Bearer <token>" \
  -F "oracle_release=26B" -F "force=true" \
  http://localhost:8000/api/release-ingestion/trigger

# Delete state and re-run from scratch
rm data/release_ingestion_state.json
# restart server → auto-ingest fires
```

---

## Key Files

| File | Role |
|---|---|
| `core/copilot/ingestion/release_ingester.py` | Fetching, parsing, KB save, agent discovery |
| `core/copilot/ingestion/scheduler.py` | `startup_release_check()`, `run_release_ingestion()`, cron |
| `core/impact_analyzer.py` → `KNOWN_AI_AGENTS_BY_RELEASE` | Hardcoded agent registry (26A, 26B) |
| `core/impact_analyzer.py` → `_load_discovered_agents()` | Loads `discovered_agents_<release>.json` at runtime |
| `data/release_ingestion_state.json` | Tracks ingested releases + URL hashes |
| `data/discovered_agents_26B.json` | AI agents found by ingester (auto-generated) |
| `knowledge_base/impact_analysis/kb_*_26B.json` | Module KB entries (Finance, HCM, Procurement, SCM, Projects) |
| `core/release_whats_new.py` | Reads `data/release_features/{release}.json` to back `GET /api/releases/{release}/whats-new` — see `impact-analysis.md` |
| `data/release_features/{release}.json` | Structured feature catalog (`_extract_structured_features()` in `release_ingester.py`) — opt-in/mandatory, `effort`/`how_to_enable`/`how_to_use`/`benefits` (grounded-or-null, never fabricated) |

---

## Cron Schedule

| Job | Default | Env Var |
|---|---|---|
| Full content (YouTube + Oracle docs) | `0 2 * * 0` (Sunday 2am) | `INGESTION_CRON_FULL` |
| Incremental YouTube | `0 3 * * *` (Daily 3am) | `INGESTION_CRON_INCREMENTAL` |
| Release check | `0 6 * * 1` (Monday 6am) | `INGESTION_CRON_RELEASE_CHECK` |
