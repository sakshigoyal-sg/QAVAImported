---
name: workflow-engine
description: Use for the named-workflow DAG engine: running workflows via API, adding workflows, built-in names; note it is currently a scaffold (orchestration/, /api/v1/workflows).
---

# Skill: Workflow Engine

Use this skill when the user asks about named workflows, the DAG workflow engine, running workflows via API, adding new workflows, or the built-in workflow names.

---

## What It Does

Executes pre-defined multi-step pipelines (DAGs) via a single API call. Steps can run sequentially, in parallel, or with conditional branching.

**Important — corrected 2026-09-12:** this is currently a scaffold, not a
wired-up feature. All three built-in workflows below (`orchestration/workflow_loader.py`)
are mostly `_noop` placeholder steps ("caller replaces with real analyze
fn") — only `health_check`/`validate_input`-style steps are real. It does
NOT actually invoke portal API endpoints today; don't tell a user "run
workflow X" will do real work until this scaffold is filled in.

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

# Single task — corrected 2026-09-12: no `params` kwarg exists, only
# (name, fn, on_error="fail") — passing params would raise TypeError
task = TaskNode(name="parse_doc", fn=my_async_func, on_error="fail")  # on_error: "fail" | "skip" | "continue"

# Parallel tasks (asyncio.gather)
parallel = ParallelNode(name="parallel_phase", tasks=[task_a, task_b])

# Conditional branch — corrected 2026-09-12: the kwarg is `predicate`, not
# `condition` — the old example would raise TypeError
condition = ConditionNode(
    name="check_quality",
    predicate=lambda ctx: ctx["quality_score"] >= 65,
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

**Corrected 2026-09-12 — verified against `orchestration/workflow_engine.py`:**
- A step's `on_error` (default `"fail"`) controls what happens on exception:
  `"fail"` → workflow status becomes `"failed"`, remaining steps skipped.
  `"skip"`/`"continue"` → execution continues past the failed step and the
  overall status becomes `"partial"`, not `"failed"` — this case wasn't
  documented before.
- Step errors are logged with step name.
- Final result shape is `{"workflow": str, "status": "complete"|"partial"|"failed", "elapsed_s": float, "steps": {name: result}}`
  — there is no `elapsed_seconds` (it's `elapsed_s`), no `steps_completed`,
  and no top-level `context` key.

---


## Supporting reference

File lists, verification, pitfalls and operational detail: [reference.md](reference.md).
