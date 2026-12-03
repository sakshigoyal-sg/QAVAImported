# workflow-engine: supporting reference

Loaded on demand from SKILL.md.

## Key Files

| File | Role |
|---|---|
| `orchestration/workflow_engine.py` | `TaskNode`, `ParallelNode`, `ConditionNode`, `WorkflowEngine.run()` |
| `orchestration/workflow_loader.py` | Registry + 3 built-in workflows |
| `app.py:/api/v1/workflows/run` | API route |
| `app.py:/api/v1/workflows` | List route |
