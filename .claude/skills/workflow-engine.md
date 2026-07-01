# Skill: Workflow Engine

Use this skill when the user asks about named workflows, the DAG workflow engine, running workflows via API, adding new workflows, or the built-in workflow names.

---

## What It Does

Executes pre-defined multi-step pipelines (DAGs) via a single API call. Steps can run sequentially, in parallel, or with conditional branching. Uses existing portal API endpoints as tasks.

---

## Built-In Workflows

| Name | Steps | Use Case |
|---|---|---|
| `impact_analysis_full` | parse → analyze → export → KB save | Full release impact in one call |
| `test_generation_quick` | extract reqs → generate TCs → validate | Quick test generation from requirements |
| `agent_cycle` | monitoring → quality → knowledge → report | Trigger the 4-phase agent cycle manually |

---

## Node Types (`orchestration/workflow_engine.py`)

```python
from orchestration.workflow_engine import TaskNode, ParallelNode, ConditionNode, Workflow

# Single task
task = TaskNode(name="parse_doc", fn=my_async_func, params={"key": "val"})

# Parallel tasks (asyncio.gather)
parallel = ParallelNode(name="parallel_phase", tasks=[task_a, task_b])

# Conditional branch
condition = ConditionNode(
    name="check_quality",
    condition=lambda ctx: ctx["quality_score"] >= 65,
    if_true=task_pass,
    if_false=task_fail,
)

# Compose into a workflow
wf = Workflow(name="my_workflow", description="Does X then Y", steps=[task, parallel, condition])
```

Each task function receives the **shared context dict** (mutated in-place) and returns an update dict merged back in.

---

## Running via API

```
POST /api/v1/workflows/run
{
  "name": "impact_analysis_full",
  "context": {
    "file_path": "/uploads/release_notes.pdf",
    "module": "HCM",
    "oracle_release": "26A"
  }
}

GET /api/v1/workflows
→ returns list of all registered workflows with descriptions
```

---

## Adding a New Workflow

1. Add builder function to `orchestration/workflow_loader.py`:
```python
def _build_my_workflow() -> Workflow:
    step1 = TaskNode("step1", _my_step1_fn)
    step2 = TaskNode("step2", _my_step2_fn)
    return Workflow(name="my_workflow", description="Does X", steps=[step1, step2])
```

2. Register in `_REGISTRY`:
```python
_REGISTRY: dict = {
    "impact_analysis_full":  _build_impact_full,
    "test_generation_quick": _build_test_quick,
    "agent_cycle":           _build_agent_cycle,
    "my_workflow":           _build_my_workflow,   # ← add here
}
```

Available immediately at `POST /api/v1/workflows/run` — no restart needed (workflows are built at call time).

---

## Error Handling

- If any step raises an exception → workflow status = `"failed"`, remaining steps skipped
- Step errors are logged with step name
- Final result always includes: `status` (completed/failed), `elapsed_seconds`, `steps_completed`, `context` (accumulated outputs)

---

## Key Files

| File | Role |
|---|---|
| `orchestration/workflow_engine.py` | `TaskNode`, `ParallelNode`, `ConditionNode`, `WorkflowEngine.run()` |
| `orchestration/workflow_loader.py` | Registry + 3 built-in workflows |
| `app.py:/api/v1/workflows/run` | API route |
| `app.py:/api/v1/workflows` | List route |
