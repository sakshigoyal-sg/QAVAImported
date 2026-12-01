<!-- Moved verbatim from CLAUDE.md on 2026-12-01: agent pipelines, Fusion Test Studio summary, KB entry schema, infrastructure, data-flow pointers. -->

## Agent Architecture

### Classic Pipeline (USE_NEW_AGENTS=false)

```
ManagerAgent
  ├─ Phase 1 ──────────── MonitoringAgent   (portal health + all activity)
  ├─ Phase 2 (parallel) ─ QualityAgent      (score jobs, add KB if score < 65/100)
  │                        KnowledgeAgent   (fetch Oracle docs, enrich KB)
  └─ Phase 3 ──────────── ReportAgent       (coverage gaps + markdown report)
```

### New Pipeline (USE_NEW_AGENTS=true)

```
ManagerAgent
  └─ OrchestratorAgent (all 7 tools, MAX_TOOL_ITERATIONS=25)
       Goal → Plan → Execute → ValidatorAgent → Replan (max 2x)

ValidatorAgent (rule-based, no LLM):
  6 checks → score 0–100 → pass if ≥ 60
  [health_check_done, activity_fetched, quality_evaluated,
   kb_enriched, report_generated, result_substantive]
```

All agents share: `PortalClient` · `AgentMemory` · `ToolExecutor` · AI client

---

## Fusion Test Studio (`fusion_test_studio/`)

Standalone record-and-playback test-management module, deliberately isolated from the portal:
no imports from it, never writes `data/portal.db`, its own SQLite DB (`FUSION_STUDIO_DB`, tempdir
default) and its own FastAPI app on port 8090 (`uvicorn fusion_test_studio.api:app --port 8090`),
never mounted into `app.py`. Pipeline: recording (browser extension or managed Chromium) →
semantic normalization → governed DRAFT→READY approval → Playwright playback → suites, plans and
immutable evidence reports. API-key auth with viewer/operator/admin roles (`FUSION_STUDIO_API_KEYS`,
fails closed when unset).

Full design, every hardening pass, and the known-limitations backlog:
[`docs/architecture/fusion-test-studio.md`](docs/architecture/fusion-test-studio.md). Read it before
changing anything under `fusion_test_studio/` — several approaches there (closed-shadow-DOM detection,
a generic ADF locator library) were tried and deliberately dropped.

---

## KB Entry Schema (P1 — post-migration)

```json
{
  "kb_id":             "uuid",
  "entry_type":        "test_generation | impact_analysis | video_analysis",
  "created_at":        "ISO datetime",
  "oracle_version":    "26A",
  "confidence":        0.8,
  "verified_by_human": false,
  "expires_at":        "created_at + 90 days",
  "usage_count":       0,
  "source":            "auto_save",
  "meta":              { "module": "...", "oracle_release": "..." }
}
```

Migration: `python3 scripts/add_kb_metadata.py` (idempotent).

---

## Data Flows and Extension Recipes

Step-by-step flows (Release Impact Analysis, What's New catalog, multi-model debate,
autonomous agent cycle, RAG copilot) and the recipes for adding a sub-agent, tool or
workflow: [`docs/architecture/data-flows.md`](docs/architecture/data-flows.md).

---

## Infrastructure (docker-compose.yml)

```bash
docker compose up -d redis      # P0: agent memory cache (port 6379)
docker compose up -d postgres   # P2: drop-in SQLite → PostgreSQL
docker compose up -d qdrant     # P2: vector DB for RAG (port 6333)
docker compose up -d            # all three
```
