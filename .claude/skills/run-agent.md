# Skill: Run Agent

Use this skill whenever the user asks to run, start, trigger, or schedule the autonomous agent.

## Agent Modes

```bash
# Single full cycle (recommended for testing)
python3 run_agent.py --mode once

# Continuous loop (default 30 min interval)
python3 run_agent.py --mode scheduled --interval 30

# Manager Agent — multi-agent pipeline (USE_NEW_AGENTS=true activates OrchestratorAgent)
python3 run_agent.py --mode manager
```

## Active Feature Flags (all in .env)

| Flag | Current Value | Effect |
|---|---|---|
| `USE_NEW_AGENTS` | true | Routes to OrchestratorAgent + ValidatorAgent loop |
| `ENABLE_AI_VALIDATION` | true | Validates LLM outputs before KB write |
| `ENABLE_REDIS` | true | Hybrid memory (Redis TTL + JSON fallback) |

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
