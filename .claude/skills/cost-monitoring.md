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

Limits are checked in `CostTracker.check_and_record()` — called at the start of every LLM call. **On limit hit: logs warning + raises `CostLimitError`** — API returns 429.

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

## Provider Cost Estimates (approximate, per 1K tokens)

| Provider | Input | Output |
|---|---|---|
| Anthropic claude-opus | $0.015 | $0.075 |
| Anthropic claude-haiku | $0.00025 | $0.00125 |
| Groq llama-3.3-70b | ~$0.00059 | ~$0.00079 |
| OpenAI gpt-4o | $0.005 | $0.015 |
| Gemini 2.0 flash | ~$0.000075 | ~$0.0003 |

Debate mode uses 3× tokens per job (3 providers × 1 call each in Phase 1, plus critiques and synthesis).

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
| `core/cost_tracker.py` | `CostTracker` singleton — `check_and_record()`, `get_stats()` |
| `core/settings.py` | Reads `.env` values — `max_daily_cost_usd`, `max_tokens_per_request`, `rate_limit_rpm` |
| `app.py:/api/cost-stats` | Live telemetry endpoint |
