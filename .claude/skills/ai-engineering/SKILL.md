---
name: ai-engineering
description: Use for designing or reviewing QAVA's runtime AI: agents and orchestration, tool design and permissions, bounded execution, RAG retrieval and grounding, prompt caching, structured outputs, evaluation (Ragas, Promptfoo, DeepEval concepts), cost and observability. Baseline before optimising.
---

Sources read 2026-12-01; gaps at the end. Do not install eval tools without a demonstrated need and approval. Runtime changes need a measured baseline of quality, cost, latency and security first.

## Agents
- Simplest solution first; add agentic loops only for measured gain. Patterns: chaining, routing, parallelisation, orchestrator-workers, evaluator-optimiser. Set stopping conditions, check ground truth each step, add human checkpoints. https://www.anthropic.com/engineering/building-effective-agents
- Permissions are enforced in code outside the model: least-privilege identity, grant each tool only the data and operations it needs (the cited cheat sheet's wording; "no open-ended tools such as shell or URL fetch" is house practice, not stated there), approval bound to the exact operation and arguments, model output untrusted at each downstream use, log and rate-limit. https://genai.owasp.org/llm-top-10/ (LLM06 excessive agency) ; https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html
- QAVA analogue: the FSCR session boundary (`fscr-config-execution`).

## Tools and context
- Small, non-overlapping toolset; return high-signal fields; paginate and truncate with defaults; actionable errors; evaluate on realistic multi-step tasks with a held-out set. https://www.anthropic.com/engineering/writing-tools-for-agents
- Context is finite: compaction, external notes, sub-agents returning short summaries, just-in-time retrieval. https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents

## Caching and structured output (Claude API)
- Static content first, variable last; exact prefix match; max 4 breakpoints; below the model's minimum size it silently does not cache: check `cache_read_input_tokens`. Changing tool definitions invalidates the whole cache; changing `tool_choice` invalidates only the message cache. The minimum cacheable size varies by model (512 to 4,096 tokens). https://platform.claude.com/docs/en/build-with-claude/prompt-caching
- Structured outputs: `additionalProperties:false`; min/max constraints are not enforced by the API, so validate in code. https://platform.claude.com/docs (structured outputs page, last part UNREAD)

## RAG
- Contextual retrieval plus BM25 and reranking cut top-20 retrieval failures from 5.7% to 1.9% in Anthropic's test; passing 20 chunks beat 10. https://www.anthropic.com/engineering/contextual-retrieval
- QAVA has hybrid retrieval and reranking behind flags (`ENABLE_HYBRID_RETRIEVAL`, `ENABLE_RERANKING`); measure before enabling.

## Evaluation
Faithfulness = supported claims / total claims; context precision needs reference answers (Ragas, https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/). Promptfoo: deterministic asserts (`is-json`, `contains`, `latency`, `cost`) plus model-graded, thresholds in CI. DeepEval runs under pytest with per-metric thresholds. All need a stored golden set with references; see `test-engineering`.

## QAVA rules
Every call through `call_ai`; failures reported honestly; sources shown or "ungrounded"; no routing or context cuts without measured quality and security checks. Reviewer: `ai-agent-reviewer`.

UNREAD: OpenTelemetry GenAI attribute names, NIST AI RMF function text, other reranker sources.

## How QAVA implements this (verified in code 2026-12-02; check the line before relying on it)
- **One gateway.** `core/test_generator.py::call_ai` wraps `_call_ai_impl`: fail-closed provider allow-list (`core/enterprise_provider.py::is_provider_allowed_for_customer_content`), a cost/rate check (`core/cost_tracker.py::CostTracker.check_call_budget`, called from the generator and from `core/debate_engine.py`), and per-call tracing (`core/call_trace`). A new LLM path that bypasses `call_ai` bypasses all three. Data minimisation is `core/data_minimization.py::minimize_text`; untrusted document text is wrapped with `core/prompt_safety.py::fence`.
- **Grounding is a value, not a feeling.** `core/copilot/rag/query_engine.py` returns `grounding_status` = `grounded | no_sources_found | retrieval_failed`. An embedding or index failure must surface as `retrieval_failed` (ADR-099: `vector_store.EmbeddingMismatchError`, `embeddings.EmbeddingProviderError`), never as an empty or "grounded" answer, and an embedding vector is never padded or mixed across models.
- **Shared grounding facade.** `core/knowledge_service.py::get_context` gathers taxonomy, vector chunks, graph, release register, durable patterns and (since 2026-12-02) `module_intelligence` (verbatim guide quotes, machine-verified, not SME). `GroundedContext.grounded` keeps its meaning; module intelligence does not set it.
- **Testing without paid calls.** Tests patch `call_ai` (see `tests/test_fdd_review_fixes.py`) or use the `copilot_env` fixture in `tests/test_knowledge_review_fixes.py`. Local retrieval and structure tests (`tests/test_oracle_module_intelligence.py`, `tests/test_embedding_compatibility.py`) prove plumbing and provenance, **not** end-to-end Oracle accuracy. The paid benchmark (`evaluation/oracle_benchmark/`, 60 items, 20 dev / 40 held-out) is deferred by owner decision (2026-12-02): make no accuracy claim from local tests.
- **Known gaps:** no tracing standard beyond `call_trace`; no automatic prompt-cache verification in code (the caching guidance above is API-level, not a QAVA measurement).

## Agent and API-client sessions (demonstrated gap, `agent/portal_client.py`, fixed in `dc94907e`)
- Re-authentication on a 401 is single-flight: one lock, one refresh attempt object per session. Requests that queued behind a refresh reuse its outcome.
- **A failed refresh is an outcome, not a trigger.** Every request that used the same session fails with its original 401 and sends no further login. Only a later, separate request may start a fresh attempt (otherwise N queued requests become N login calls against a down or locked-out service).
- Test it with synchronised mocks: concurrent 401s with a login that fails 401 and 503, then recovery on the next request; assert the login call count, not just the final status.

## Direct SDK paths and the call chokepoint

`core.test_generator.call_ai` applies the allow-list, budget, untrusted-data rule, minimisation, trace and usage record. A path that keeps its own SDK call
(multi-turn tool loops, vision frames, streaming) must call `core.provider_preflight.preflight` before and `record_usage` after, with
`customer_content=False` only for public Oracle material. Before adding a provider call, grep for the SDK shape and check the controls rather than assuming
a call is covered; `docs/engineering/provider-path-trace-2026-12-02.md` lists what is covered and what is open (streaming usage).
