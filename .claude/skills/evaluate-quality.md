# Skill: Evaluate Quality

Use this skill when the user asks about job quality scores, KB improvement, quality thresholds, the evaluation framework, or running benchmarks.

## Quality Rubric (`agent/quality_evaluator.py`)

Each job is scored 0–100 across 4 dimensions:

| Dimension | Weight | What's checked |
|---|---|---|
| Granularity | 25% | Average steps per test case (target ≥6) |
| Test Data Completeness | 25% | Oracle-specific values vs generic placeholders |
| Coverage Balance | 25% | Positive/Negative/Boundary/Security mix (40/30/20/10%) |
| Oracle UI Specificity | 25% | Navigator paths, field names, UI element references |

**Threshold: 65/100** — jobs scoring below trigger automatic KB training.

## Validation Layer (P0 — `validation/`)

```
validate_test_output(result)    → schema + confidence gate for test generation
validate_impact_output(result)  → schema + confidence gate for impact analysis
validate_kb_entry(entry)        → blocks malformed entries before file write

Confidence threshold: 0.7 (AI_VALIDATION_CONFIDENCE env var)
On failure: logs warning + adds _validation_errors to result — never crashes API
```

## Hallucination Detection (`validation/hallucination_detector.py`)

Checks (rule-based, no LLM):
- Release version format (must match `\d{2}[A-D]` e.g. "26A")
- Module names against known Oracle fragments
- Test case step depth (< 2 steps = suspicious)
- Navigator paths must contain ">"

## Evaluation Framework (`evaluation/`)

```bash
# Run benchmark against fixtures
python3 scripts/run_benchmark.py

# Options
python3 scripts/run_benchmark.py --ids tc_001 tc_002   # specific fixtures
python3 scripts/run_benchmark.py --json                  # CI-friendly output

# Exit codes: 0 = pass (mean F1 ≥ 0.5), 1 = fail
```

Metrics per sample:
- **BERTScore** (or token-F1 fallback if bert_score not installed)
- **Hallucination score** (1.0 = clean, -0.2 per issue)
- **Token cost estimate** (USD, by provider)

Fixtures location: `evaluation/fixtures/*.json`
Results written to: `evaluation/results/eval_<timestamp>.json`

## KB Metadata Fields (P1)

Every KB entry now has:
```json
{
  "oracle_version":    "26A",
  "confidence":        0.8,
  "verified_by_human": false,
  "expires_at":        "<created_at + 90 days>",
  "usage_count":       0
}
```

Migration: `python3 scripts/add_kb_metadata.py` — idempotent, safe to re-run.

## Cost Tracking (P0 — `core/cost_tracker.py`)

```bash
# Live stats (requires auth token)
curl -H "Authorization: Bearer <token>" http://localhost:8000/api/cost-stats
```

Returns: `daily_cost_usd`, `daily_tokens`, `rpm_current`, `redis_available`, `limits`

Limits (set in .env):
- `MAX_TOKENS_PER_REQUEST=8000`
- `MAX_DAILY_COST_USD=50`
- `RATE_LIMIT_RPM=60`

## ValidatorAgent (P1 — `agent/validator_agent.py`)

6 quality checks (each = ~17 points):
1. `health_check_done` — portal health was verified
2. `activity_fetched` — all user activity retrieved
3. `quality_evaluated` — at least one job quality check ran
4. `kb_enriched` — at least one KB entry added/fetched
5. `report_generated` — insights report produced
6. `result_substantive` — result text ≥ 200 chars

**Pass = score ≥ 60** → triggers replan if below (max 2 replans).

## Multi-Model Debate Engine (P1 — `core/debate_engine.py`)

Replaces single LLM calls with a 3-phase cycle for higher quality outputs.

```
Phase 1 — Generate (parallel):
  Anthropic → response_A
  Groq      → response_B

Phase 2 — Cross-critique (parallel, round-robin):
  Anthropic critiques response_B  → issues: missing scenarios, severity inflation, hallucinations
  Groq      critiques response_A  → issues: thin steps, generic data, bad navigation

Phase 3 — Synthesize:
  Primary model reads both responses + both critiques
  → resolves conflicts, fills gaps, improves granularity
  → final output + _debate_metadata
```

**Feature flag**: `ENABLE_DEBATE_MODE=true` in `.env`
**Providers**: `DEBATE_PROVIDERS=groq` (comma-separated, primary always included)
**Model overrides**: `DEBATE_GROQ_MODEL=llama-3.3-70b-versatile`

Output includes `_debate_metadata`:
```json
{
  "providers_used": ["anthropic", "groq"],
  "agreement_score": 0.72,
  "key_disagreements": ["anthropic→groq: severity — High, Medium", "groq→anthropic: missing — boundary test for zero quantity"],
  "rounds": 3,
  "elapsed_seconds": 14.2
}
```

**Domain-specific critique prompts** — each response_type gets targeted review:
- `test_generation`: checks coverage mix, step count, Oracle-specific data, Navigator paths
- `impact_analysis`: checks severity inflation, missing AI capabilities, module gaps, opt-in items

**Graceful degradation**: if only 1 provider responds, result returns normally (no debate).
