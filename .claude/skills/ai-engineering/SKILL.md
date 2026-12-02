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
