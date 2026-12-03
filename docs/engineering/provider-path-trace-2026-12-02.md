# Provider call-path trace (2026-12-02)

Question: which SDK-shaped provider calls bypass the controls `core.test_generator.call_ai` applies (provider allow-list, per-call and daily budget,
untrusted-data rule, minimisation, trace, actual-usage record)? Method: grep of every SDK call shape under `core/`, `agent/`, `generators/`, then
a per-file check for the controls. Static reading only, no live calls. A call shape is not a defect by itself.

| Path | Control status before | Verdict | Action |
|---|---|---|---|
| `core/test_generator.py` `call_ai` and its client factories | all controls | the chokepoint | none |
| `generators/fdd_generator.py`, `core/debate_engine.py`, `core/copilot/embeddings.py`, `agent/document_memory_agent.py` | reach `call_ai` or check the allow-list and budget themselves | covered | none |
| `core/config_platform/tool_llm.py` (tool turns) | providers filtered through `get_enterprise_providers`, budget checked | covered; separate runtime by design (tool_use turns, sticky provider) | none |
| `agent/agent.py` both loops, `agent/sub_agents.py` | none: no allow-list, no budget, no usage record | **bypass** (agent reads job and KB content) | `preflight` before each turn, `record_usage` after |
| `core/video_analyzer.py` vision calls | minimisation of text only; frames (customer screenshots) went out with no allow-list, budget or usage | **bypass** | same |
| `core/copilot/rag/intent_classifier.py` LLM fallback | none (user question text) | **bypass** | same; refusal falls back to the default intent, logged |
| `core/copilot/ingestion/release_ingester.py` direct Claude path | none, but input is public Oracle material | partial: allow-list not applicable, budget and usage were missing | budget and usage only (`customer_content=False`) |
| `core/copilot/rag/query_engine.py` streaming and per-provider helpers | allow-list and budget at selection; streamed OpenAI call has no usage record | streaming cannot go through `call_ai`; usage gap remains | not changed (needs `stream_options` usage handling; own change) |

## What changed

`core/provider_preflight.py` offers `preflight()` (the same allow-list and budget primitives `call_ai` calls) and `record_usage()` (provider-reported tokens
through `cost_tracker.record_llm_call`). It is deliberately not a second gateway: no dispatch, no retry, no prompt changes, same exceptions
(`ProviderNotAllowedError`, `CostLimitError` subclasses). Public contracts, streaming, cancellation and retry behaviour are untouched.
Tests: `tests/test_provider_preflight.py`; 612 targeted tests passed.

## Not done, and why

- `call_ai` was not refactored to share the helper (about ten duplicated lines; a behaviour-preserving refactor of the chokepoint deserves its own change).
- Streaming usage in `query_engine`, and the stale `claude-haiku-3-5` model id in the classifier fallback, are recorded here, not fixed.
- Prompt-store use for the inline prompts was not assessed.

## Configuration Studio (ADR-087) and domain intelligence

ADR-087 limits the Configuration Assistant to read-only tools over the project's own material, the FSCR catalog and `submit_plan`, with deterministic plan
validation, and no Fusion access. Registry task names, declared load modes and Oracle-named business objects (`setup_intelligence`) are the same kind of
read-only reference as the FSCR catalog. A read-only `find_setup_tasks` tool would not weaken the boundary provided it (1) returns labelled hints that
never reach `submit_plan` validation as evidence, (2) stays behind the ADR-100 gate, and (3) is never an input to an approval or an execution gate.
Not implemented: it changes `agent/config_assistant.py`, whose evidence rules should be reviewed with the owner first.
