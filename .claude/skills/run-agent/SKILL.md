---
name: run-agent
description: Use to run, start, trigger or schedule the autonomous agent (run_agent.py), including manager mode, project and platform-global scopes.
---

# Skill: Run Agent

Use this skill whenever the user asks to run, start, trigger, or schedule the autonomous agent.

## Agent Modes

**Corrected 2026-09-12 — there is no `--mode` flag; verified against
`run_agent.py`'s actual `argparse` block.**

```bash
# Single full cycle (default with no flags — classic pipeline)
python3 run_agent.py

# Continuous loop, N-minute interval
python3 run_agent.py --schedule 30

# Manager Agent pipeline (flag, not a --mode value); USE_NEW_AGENTS=true still
# controls whether it internally uses OrchestratorAgent + ValidatorAgent
python3 run_agent.py --manager
python3 run_agent.py --manager --schedule 30   # scheduled + manager combined

# Other real flags: --status, --report, --ingest-*, --review-config,
# --impact-analysis, --diff-configs — grep the argparse block for the
# current full set rather than trusting a fixed list here.
```

## Active Feature Flags (all in .env)

| Flag | Current Value | Effect |
|---|---|---|
| `USE_NEW_AGENTS` | true | Routes to OrchestratorAgent + ValidatorAgent loop |
| `ENABLE_AI_VALIDATION` | true | Validates LLM outputs before KB write |
| `ENABLE_REDIS` | true | Hybrid memory (Redis TTL + JSON fallback) |

Verify these three against the live `.env` before relying on them — this
table drifts per-environment, same caveat CLAUDE.md gives for its own flag table.

## Agent Pipeline (USE_NEW_AGENTS=false — classic mode)

```
Phase 1 (sequential): MonitoringAgent  → get_portal_health + get_all_activity
Phase 2 (parallel):   QualityAgent     → analyze_job_quality + add_to_knowledge_base
                      KnowledgeAgent   → fetch_and_ingest_url + add_to_knowledge_base
Phase 3 (sequential): ReportAgent      → evaluate_test_coverage + generate_insights_report
```

## Agent Pipeline (USE_NEW_AGENTS=true — new mode)

```
OrchestratorAgent: Goal → Plan → Execute → ValidatorAgent check → Replan (max 2x)
ValidatorAgent:    rule-based, checks 6 gates, score ≥ 60/100 = pass
```

## Key Files

| File | Role |
|---|---|
| `agent/manager_agent.py` | Entry point — orchestrates all sub-agents |
| `agent/orchestrator_agent.py` | New planning loop (USE_NEW_AGENTS=true) |
| `agent/validator_agent.py` | Quality gate for orchestrator |
| `agent/memory.py` | Persistent JSON state + Redis hybrid write |
| `agent/redis_memory.py` | Redis layer (TTL=24h, env-prefixed keys) |
| `agent_memory/agent_state.json` | Persistent agent knowledge store |

## Quality Threshold

Score < 65/100 on any job → agent automatically adds KB training entry.
ValidatorAgent pass threshold: 60/100 (6 weighted checks).

## Monitoring

```bash
tail -f agent_memory/agent.log        # live agent log
cat agent_memory/agent_state.json | python3 -m json.tool   # current memory state
```
