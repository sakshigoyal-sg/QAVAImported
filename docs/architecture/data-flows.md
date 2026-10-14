# Data Flows and Extension Recipes

> Moved verbatim from CLAUDE.md on 2026-10-01 to cut per-session token load. CLAUDE.md keeps a short index; this file is the full reference — update it alongside the code.

### Release Impact Analysis

```
Upload PDF → POST /impact/analyze → BackgroundTask
  → document_parser.py → raw text
  → impact_analyzer.analyze_release_impact()
      ├── [ENABLE_DEBATE_MODE=false] single LLM call
      ├── [ENABLE_DEBATE_MODE=true]  debate_engine.get_debate_caller()
      │     Phase 1: Anthropic + Groq generate in parallel
      │     Phase 2: cross-critique (severity inflation, missing AI capabilities, module gaps)
      │     Phase 3: primary model synthesizes → final output + _debate_metadata
      ├── _detect_ai_capabilities()    ← KNOWN_AI_AGENTS_BY_RELEASE fallback
      ├── _validate_module_coverage()  ← canonical module diff (data/oracle_module_registry.json)
      ├── _check_severity_calibration()
      ├── _build_opt_in_tracker()
      └── _build_redwood_impacts()
  → validate_impact_output()           ← P0 gate
  → impact_output_builder.py → Excel + Word + JSON
  → knowledge_base.save_impact_analysis() → validate_kb_entry() → write JSON
```

### Release "What's New" Catalog (`core/release_whats_new.py`)

```
GET /api/releases/{release}/whats-new
  → get_release_catalog(release, module, opt_in_only, ai_only)
      → _load_release_file()  ← data/release_features/{release}.json
                                 (built once at ingestion time by
                                  release_ingester.py::_extract_structured_features(),
                                  never re-derived per impact-analysis job)
      → filters by module/opt_in/ai_only
      → get_release_ai_summary()  ← merges KNOWN_AI_AGENTS_BY_RELEASE + is_ai_related features
  → frontend modal (whatsNewOpen/whatsNewOpenLatest in portal.js)

Grounding rule: effort/how_to_enable/how_to_use/benefits are null unless the
source Oracle readiness doc actually stated them — never fabricated from
general LLM knowledge. See data/release_features/{release}.json's own
_meta.extension_policy.
```

### Multi-Model Debate Flow (`core/debate_engine.py`)

```
get_debate_caller(call_ai, client, provider, model, response_type)
  → returns _debate_aware_call (same signature as call_ai — drop-in)

_debate_aware_call(client, provider, model, system_prompt, user_prompt, max_tokens)
  Phase 1 — ThreadPoolExecutor: all providers generate in parallel
  Phase 2 — ThreadPoolExecutor: round-robin cross-critique
    reviewer[i] critiques response[(i+1) % n]
    domain prompt: test_generation | impact_analysis | generic
  Phase 3 — primary model synthesizes all responses + critiques
  → returns synthesized string (parsed downstream by existing _parse_json_with_recovery)

Metadata surfaced in result:
  _debate_metadata.agreement_score   ← Jaccard token overlap (0–1)
  _debate_metadata.key_disagreements ← extracted severity conflicts + missing items
  _debate_metadata.elapsed_seconds   ← total debate wall time

Graceful degradation:
  < 2 providers → returns call_ai unchanged (zero overhead)
  provider call fails → continues with successful responses
  debate fails entirely → falls back to single call_ai call
```

### Autonomous Agent Cycle

```
run_agent.py --mode manager → ManagerAgent.run_once()
  → [USE_NEW_AGENTS=true]  OrchestratorAgent.run_with_replan()
                             → ValidatorAgent.evaluate() → replan if score < 60
  → [USE_NEW_AGENTS=false] 3-phase classic pipeline
  → AgentMemory._save() → JSON (atomic) + Redis push (best-effort)
```

### RAG Copilot Query

```
POST /api/copilot/chat  (session-based — create/resume via POST /api/copilot/sessions)
  → query_rewriter.rewrite()        ← ENABLE_QUERY_REWRITING
  → hybrid_retriever.retrieve()     ← ENABLE_HYBRID_RETRIEVAL (vector + BM25 RRF)
  → reranker.rerank()               ← ENABLE_RERANKING (cross-encoder)
  → query_engine.answer_query()     → LLM answer + citations
```

---

## Design System (InfoBeans)

| Token | Value | Usage |
|---|---|---|
| `--ib-red` | `#ea1b3d` | Primary brand, CTA buttons |
| `--ib-charcoal` | `#2f2f39` | Dark surfaces, modal headers |
| `--ib-red-soft` | `#ffd0d8` | Offset drop-shadows |
| Shadow | `8px 8px 0 var(--ib-red-soft)` | Cards, modals |
| Border radius | `4px` cards / `2px` buttons | Geometric, not rounded |

---

## Python Compatibility

**Target: Python 3.9+**

- Use `Optional[X]` not `X | None` (union syntax requires 3.10+ to evaluate at
  runtime — see the one sanctioned exception below)
- Use `Union[X, Y]` not `X | Y` in type aliases
- Use `List[X]`, `Dict[K, V]` from `typing`
- `asyncio.to_thread()` available from 3.9 ✓
- **Exception:** `core/logging_config.py` uses `X | None` PEP 604 syntax but
  is safe on 3.9 because it has `from __future__ import annotations` (PEP 563)
  at the top of the file, which defers all annotation evaluation to strings —
  confirmed by direct test (`def f(x: str | None = None)` fails with
  `TypeError` on this repo's actual `.venv` 3.9.6 interpreter *without* that
  import, succeeds with it). Don't copy the `X | None` style into a new file
  unless it also carries `from __future__ import annotations` — prefer
  `Optional[X]` for new code regardless, to stay consistent with the rest of
  the codebase.

---

## Adding a New Sub-Agent

1. Extend `SubAgentBase` in `agent/sub_agents.py`
2. Set `TOOL_NAMES` (subset of `TOOL_DEFINITIONS` in `agent/tools.py`)
3. Write focused `SYSTEM_PROMPT`
4. Override `_on_tool_call()` for memory side-effects
5. Wire into `agent/manager_agent.py`

```python
class MyAgent(SubAgentBase):
    TOOL_NAMES = ["tool_a", "tool_b"]
    SYSTEM_PROMPT = "You are..."
    def _on_tool_call(self, tool_name, tool_input):
        if tool_name == "tool_a":
            self._parent.memory.record_run(jobs_analysed=1)
```

## Adding a New Tool

1. Add to `TOOL_DEFINITIONS` in `agent/tools.py`
2. Add `elif tool_name == "your_tool":` in `ToolExecutor.execute()`
3. Add tool name to relevant sub-agent's `TOOL_NAMES`

## Adding a New Workflow

1. Add builder function in `orchestration/workflow_loader.py`
2. Register in `_REGISTRY` dict
3. Available immediately at `POST /api/v1/workflows/run`
