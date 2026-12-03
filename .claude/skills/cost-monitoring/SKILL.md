---
name: cost-monitoring
description: Use for token cost and rate controls: daily spend cap, per-user rate limit, cost dashboard, jobs rejected for cost or rate (core/cost_tracker.py, cost_and_rate_gate).
---

# Skill: Cost & Rate Monitoring

Use this skill when the user asks about token costs, daily spend, rate limits, cost caps, the cost dashboard, or when jobs are being rejected due to cost/rate limits.

---

## What Is Tracked

`core/cost_tracker.py` — singleton `CostTracker`, globally shared across all jobs.

| Metric | Reset | Storage |
|---|---|---|
| `daily_cost_usd` | Midnight UTC | In-memory (resets on restart) |
| `daily_tokens` | Midnight UTC | In-memory |
| `rpm_current` | Rolling 60s window | In-memory deque |

---

## Limits (.env)

| Var | Default | Behaviour when exceeded |
|---|---|---|
| `MAX_DAILY_COST_USD` | 50 | `CostLimitError` raised → job rejected before LLM call |
| `MAX_TOKENS_PER_REQUEST` | 8000 | Hard cap passed to LLM as `max_tokens` |
| `RATE_LIMIT_RPM` | 60 | `CostLimitError` raised → job rejected |

Limits are checked in two separate steps, not one combined call — there is
no `check_and_record()` method:
- `CostTracker.pre_flight(provider, estimated_tokens)` — called BEFORE the
  LLM call. Raises `CostLimitError` if it would breach a limit.
- `CostTracker.record(provider, tokens_used)` / `record_llm_call(provider,
  model, input_tokens, output_tokens, ...)` — called AFTER the call
  completes, to record actual usage.

**On `pre_flight` limit hit:** raises `CostLimitError` → route returns 429.

---

## Live Telemetry

```bash
# Requires auth token
curl -H "Authorization: Bearer <token>" http://localhost:8000/api/cost-stats
```

Response:
```json
{
  "daily_cost_usd": 1.42,
  "daily_tokens": 48000,
  "rpm_current": 3,
  "redis_available": true,
  "limits": {
    "max_daily_cost_usd": 50.0,
    "max_tokens_per_request": 8000,
    "rate_limit_rpm": 60
  }
}
```

---

## Provider Cost Estimates (`core/cost_tracker.py`'s `_COST_PER_1K`)

Actual pricing is a flat blended $/1K-tokens-per-**provider** estimate, not
a per-model input/output table:

| Provider | $ / 1K tokens (blended) |
|---|---|
| `anthropic` | 0.006 (claude-sonnet-4 blended — switched from Opus 2026-07-11) |
| `openai` | 0.010 |
| `gemini` | 0.002 |
| `groq` | 0.001 |
| `openrouter` | 0.002 |
| `togetherai` | 0.002 |
| `cerebras` | 0.001 |
| `oci` | 0.005 |

Unknown provider falls back to `_DEFAULT_COST_PER_1K = 0.010`. This is a
deliberately coarse estimate, not real per-model billing — don't cite it as
exact.

Debate mode uses roughly 3× tokens per job (3 providers × 1 call each in Phase 1, plus critiques and synthesis) — see `debate-engine` for the current same-provider fallback behavior when fewer than 2 providers have keys, which changes this multiplier.

---

## Common Scenarios

**"Job rejected — daily limit":**
```bash
# Check current spend
curl -H "Authorization: Bearer <token>" http://localhost:8000/api/cost-stats
# Raise limit temporarily in .env
MAX_DAILY_COST_USD=100
# Restart server for it to take effect
```

**"Job rejected — rate limit":**
```bash
# Rate limit resets after 60s — just wait
# Or raise in .env: RATE_LIMIT_RPM=120
```

**"Costs too high":**
- Switch to Haiku for monitoring tasks (`TASK_MODELS["monitor"] = "claude-haiku-4-5-20251001"`)
- Disable debate mode: `ENABLE_DEBATE_MODE=false`
- Reduce token cap: `MAX_TOKENS_PER_REQUEST=4000`

---

## Key Files

| File | Role |
|---|---|
| `core/cost_tracker.py` | `CostTracker` singleton — `pre_flight()`, `record()`/`record_llm_call()`, `stats()` |
| `core/settings.py` | Reads `.env` values — `max_daily_cost_usd`, `max_tokens_per_request`, `rate_limit_rpm` |
| `app.py:/api/cost-stats` | Live telemetry endpoint |
