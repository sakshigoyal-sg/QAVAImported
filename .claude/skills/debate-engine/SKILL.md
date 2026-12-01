---
name: debate-engine
description: Use for multi-model debate mode (ENABLE_DEBATE_MODE): generate, cross-critique, synthesise; agreement scores, provider disagreement, why generation is slow, debate configuration (core/debate_engine.py).
---

# Skill: Multi-Model Debate Engine

Use this skill when the user asks about debate mode, multi-model quality, agreement scores, provider disagreements, why impact/test generation is slow, or how to configure the debate engine.

---

## What It Does

3-phase process that replaces a single LLM call with a consensus-building cycle across multiple providers:

```
Phase 1 — Parallel Generation (ThreadPoolExecutor)
  Anthropic   → response_A
  Groq        → response_B

Phase 2 — Round-Robin Cross-Critique (parallel)
  Anthropic critiques response_B  → issues: severity inflation, missing scenarios, thin steps
  Groq      critiques response_A  → issues: bad navigation paths, generic test data

Phase 3 — Synthesis
  Primary provider reads all responses + all critiques
  → resolves conflicts, fills gaps → final output + _debate_metadata
```

**Graceful degradation (changed since this skill was first written — verified
2026-09-12 against `core/debate_engine.py::_build_engine()`):** with fewer
than 2 distinct providers holding a key, the engine no longer just returns
`call_ai` unchanged. It falls back to a **same-provider multi-role debate**
instead — the same model plays 2 roles (generator + skeptic), or 3 via
`DEBATE_SAME_PROVIDER_ROLES=3` (adds a domain-specific reviewer role, if one
is defined for the response_type — otherwise stays at 2 with a warning
logged). This fallback is on by default; set
`DEBATE_SAME_PROVIDER_FALLBACK=false` to restore the old zero-providers
behavior (skip debate entirely). `DebateResult` carries a `mode` field —
`"cross_provider"` or `"same_provider_roles"` — check it when interpreting a
result, since a same-provider debate's disagreement signal means something
different from a genuine cross-model one. A provider call failing mid-debate
still falls back to continuing with survivors, unchanged.

---

## Configuration (.env)

| Var | Default | Meaning |
|---|---|---|
| `ENABLE_DEBATE_MODE` | false | Master on/off switch |
| `DEBATE_PROVIDERS` | groq | Comma-separated secondary providers. Primary provider is always included automatically |
| `DEBATE_GROQ_MODEL` | llama-3.3-70b-versatile | Model override for Groq in debate |
| `DEBATE_OPENAI_MODEL` | gpt-4o-mini | Model override for OpenAI in debate |
| `DEBATE_GEMINI_MODEL` | gemini-2.0-flash | Model override for Gemini in debate |
| `DEBATE_SAME_PROVIDER_FALLBACK` | true | When <2 providers have keys, debate with the same model in 2-3 roles instead of skipping debate entirely |
| `DEBATE_SAME_PROVIDER_ROLES` | 2 | `2` (generator+skeptic) or `3` (adds a domain reviewer role, if defined) |
| `DEBATE_COST_AWARE_GATING` | true | `core/test_generator.py` — cost-aware gate on whether debate actually runs for a test-generation job, independent of `ENABLE_DEBATE_MODE` |

**Verify against the live `.env` rather than trusting a value here** — as of
2026-09-12 this environment has `ENABLE_DEBATE_MODE=false`.

---

## Enabling for a New Provider

```bash
# In .env
DEBATE_PROVIDERS=groq,gemini    # Anthropic (primary) + Groq + Gemini = 3 participants
```

The engine auto-discovers providers via `_has_key()` — only includes providers whose API key is set. Unknown provider names are silently skipped.

---

## Debate Metadata in Results

Every impacted result includes `_debate_metadata`:

```json
{
  "providers_used": ["anthropic", "groq"],
  "agreement_score": 0.72,
  "key_disagreements": [
    "anthropic→groq: severity — High vs Medium for GL module",
    "groq→anthropic: missing — boundary test for zero quantity"
  ],
  "rounds": 3,
  "elapsed_seconds": 14.2
}
```

**Interpreting agreement_score:**
- `>0.8` — High consensus, confident output
- `0.6–0.8` — Moderate disagreement, synthesis resolved it
- `<0.6` — Significant disagreement — review `key_disagreements` manually

---

## Domain-Specific Critique Prompts

The critique prompt varies by `response_type` param:

| response_type | What reviewers check |
|---|---|
| `test_generation` | Coverage mix (40/30/20/10), step count (≥6), Oracle-specific data, Navigator paths |
| `impact_analysis` | Severity inflation (>60% High = flag), missing AI capabilities, module gap detection |
| `generic` | General completeness and accuracy |

---

## Drop-In Integration

```python
from core.debate_engine import get_debate_caller

_effective_call_ai = get_debate_caller(
    call_ai,            # original function
    provider,           # primary provider name
    model,              # primary model
    "test_generation",  # response_type for domain-specific critique
    max_tokens=6000,    # MUST match the kwarg name exactly — fixed in dc8579c
)
# Use _effective_call_ai exactly like call_ai — same signature
result = _effective_call_ai(client, provider, model, system, user, max_tokens=6000)
```

**Key fix (commit dc8579c):** The inner `_debate_aware_call` parameter was named `_max_tokens` but callers passed `max_tokens=` — this caused a silent fallback to Groq for all impact analysis jobs. Fixed by renaming to `max_tokens`.

---

## Debugging

```bash
# Check if debate is actually running (look for Phase 1 log)
grep "Debate.*Phase" /tmp/oracle_server.log

# Check agreement scores on recent jobs
grep "agreement_score\|elapsed_seconds" /tmp/oracle_server.log

# Confirm providers are being used
grep "providers_used" /tmp/oracle_server.log
```

**If debate silently falls back to single call:**
1. Check `ENABLE_DEBATE_MODE=true` in .env
2. Check secondary provider API key is set
3. Check for billing/quota errors: `grep "billing\|quota\|exhausted" /tmp/oracle_server.log`


## Supporting reference

File lists, verification, pitfalls and operational detail: [reference.md](reference.md).
