# release-ingestion: supporting reference

Loaded on demand from SKILL.md.

## URL Source Strategy

| Source | URL Pattern | Status |
|---|---|---|
| `docs.oracle.com/*/26b/release-guide/` | Release guides (plain HTML) | ✅ Works |
| `docs.oracle.com/*/26b/` | Product docs index | ✅ Works |
| `oracle.com/*/cloud/readiness/26b/` | Readiness "What's New" SPA | ❌ Requires JS (httpx gets 403) |

The readiness URLs are left as commented-out reference in `_RELEASE_SOURCES` — enable if/when a headless browser or static fallback is available.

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
| `core/release_whats_new.py` | Reads `data/release_features/{release}.json` to back `GET /api/releases/{release}/whats-new` — see `impact-analysis` |
| `data/release_features/{release}.json` | Structured feature catalog (`_extract_structured_features()` in `release_ingester.py`) — opt-in/mandatory, `effort`/`how_to_enable`/`how_to_use`/`benefits` (grounded-or-null, never fabricated) |

---

## Cron Schedule

| Job | Default | Env Var |
|---|---|---|
| Full content (YouTube + Oracle docs) | `0 2 * * 0` (Sunday 2am) | `INGESTION_CRON_FULL` |
| Incremental YouTube | `0 3 * * *` (Daily 3am) | `INGESTION_CRON_INCREMENTAL` |
| Release check | `0 6 * * 1` (Monday 6am) | `INGESTION_CRON_RELEASE_CHECK` |
