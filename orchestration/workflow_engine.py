"""
Workflow Engine — executes DAG-defined workflows.

Supports three node types:
  task       — single async function call
  parallel   — multiple tasks executed concurrently (asyncio.gather)
  condition  — branching based on previous step output

Existing APIs are unchanged. This engine is additive infrastructure.
Entry: POST /api/v1/workflows/run  (wired in app.py separately)

Usage:
    from orchestration.workflow_engine import WorkflowEngine
    from orchestration.workflow_loader import load_workflow

    engine = WorkflowEngine()
    wf = load_workflow("impact_analysis_full")
    result = await engine.run(wf, context={"module": "HCM", "release": "26A"})
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Callable, Awaitable, Union

logger = logging.getLogger(__name__)

# ── Type aliases ───────────────────────────────────────────────────────────────

StepResult = dict[str, Any]
Context    = dict[str, Any]
TaskFn     = Callable[[Context], Awaitable[StepResult]]

# ── Node definitions ───────────────────────────────────────────────────────────

class TaskNode:
    """Single async task."""
    def __init__(self, name: str, fn: TaskFn, on_error: str = "fail") -> None:
        self.name     = name
        self.fn       = fn
        self.on_error = on_error  # "fail" | "skip" | "continue"
        self.type     = "task"


class ParallelNode:
    """Run multiple TaskNodes concurrently."""
    def __init__(self, name: str, tasks: list[TaskNode]) -> None:
        self.name  = name
        self.tasks = tasks
        self.type  = "parallel"


class ConditionNode:
    """Branch based on a predicate evaluated against current context."""
    def __init__(
        self,
        name: str,
        predicate: Callable[[Context], bool],
        if_true:  "Node",
        if_false: "Union[Node, None]" = None,
    ) -> None:
        self.name      = name
        self.predicate = predicate
        self.if_true   = if_true
        self.if_false  = if_false
        self.type      = "condition"


Node = Union[TaskNode, ParallelNode, ConditionNode]


# ── Workflow definition ────────────────────────────────────────────────────────

class Workflow:
    """Ordered list of Nodes with a name and optional description."""
    def __init__(self, name: str, steps: list[Node], description: str = "") -> None:
        self.name        = name
        self.steps       = steps
        self.description = description


# ── Engine ─────────────────────────────────────────────────────────────────────

class WorkflowEngine:
    """
    Executes a Workflow DAG.

    Each step receives the shared *context* dict (mutated in-place by tasks).
    Results of all steps are accumulated in the return value.
    """

    async def run(self, workflow: Workflow, context: Context) -> dict:
        """
        Execute the workflow.

        Returns:
            {
                "workflow":  str,
                "status":    "complete" | "partial" | "failed" | "not_implemented",
                "elapsed_s": float,
                "steps":     {step_name: StepResult},
                "not_implemented_steps": [step names]      # only when there are any
            }

        "complete" now means every step that ran did real work. A step whose
        function reports status "not_implemented" (the built-in workflows still ship
        placeholder steps — see workflow_loader._noop) no longer counts as success:
        the workflow is "partial" when it ran real steps alongside placeholders and
        "not_implemented" when it ran nothing but placeholders. A failing task inside
        a parallel node is a failure of that workflow (per the task's on_error) rather
        than being buried as a string in an otherwise "complete" run.
        """
        start = time.time()
        step_results: dict[str, Any] = {}
        status = "complete"
        logger.info("[WorkflowEngine] Starting workflow: %s", workflow.name)

        for node in workflow.steps:
            try:
                result = await self._execute_node(node, context, step_results)
                step_results[node.name] = result
            except Exception as exc:
                # Full detail goes to the log only: step results are returned to the
                # HTTP caller, and an arbitrary exception message can carry paths, SQL
                # or other internals.
                logger.exception("[WorkflowEngine] Step %s failed: %s", node.name, exc)
                step_results[node.name] = {"status": "error", "error": f"{type(exc).__name__} (see server log)"}
                if getattr(node, "on_error", "fail") == "fail":
                    status = "failed"
                    break
                status = "partial"
                continue

            for task in self._failed_parallel_tasks(node, result):
                logger.error("[WorkflowEngine] Parallel task %s (in %s) failed", task.name, node.name)
                if task.on_error == "fail":
                    status = "failed"
                elif status != "failed":
                    status = "partial"
            if status == "failed":
                break

        placeholders = [name for name, res in self._leaf_results(step_results) if res.get("status") == "not_implemented"]
        real = [name for name, res in self._leaf_results(step_results) if res.get("status") != "not_implemented"]
        if status == "complete" and placeholders:
            status = "partial" if real else "not_implemented"

        elapsed = round(time.time() - start, 2)
        logger.info("[WorkflowEngine] %s done in %.2fs — status=%s", workflow.name, elapsed, status)
        out = {
            "workflow":  workflow.name,
            "status":    status,
            "elapsed_s": elapsed,
            "steps":     step_results,
        }
        if placeholders:
            out["not_implemented_steps"] = placeholders
        return out

    @staticmethod
    def _leaf_results(step_results: dict) -> list:
        """(name, result-dict) for every task result in a run, including the tasks
        inside parallel nodes; a failed parallel task (a plain string) is skipped."""
        leaves = []
        for name, res in step_results.items():
            if not isinstance(res, dict):
                continue
            if "status" in res or "_elapsed_s" in res:
                leaves.append((name, res))
            else:
                leaves.extend((k, v) for k, v in res.items() if isinstance(v, dict))
        return leaves

    def _failed_parallel_tasks(self, node: Node, result: Any) -> list:
        """TaskNodes inside `node` (a parallel node, or a condition branch that is
        one) whose entry in `result` is the failure marker _run_parallel leaves."""
        if node.type == "parallel" and isinstance(result, dict):
            return [t for t in node.tasks if isinstance(result.get(t.name), str)]
        if node.type == "condition":
            failed: list = []
            for branch in (node.if_true, node.if_false):
                if branch is not None and branch.type in ("parallel", "condition"):
                    failed.extend(self._failed_parallel_tasks(branch, result))
            return failed
        return []

    async def _execute_node(self, node: Node, ctx: Context, prior: dict) -> Any:
        if node.type == "task":
            return await self._run_task(node, ctx)  # type: ignore[arg-type]
        elif node.type == "parallel":
            return await self._run_parallel(node, ctx)  # type: ignore[arg-type]
        elif node.type == "condition":
            return await self._run_condition(node, ctx, prior)  # type: ignore[arg-type]
        raise ValueError(f"Unknown node type: {node.type}")

    async def _run_task(self, node: TaskNode, ctx: Context) -> StepResult:
        logger.debug("[WorkflowEngine] Task: %s", node.name)
        t0 = time.time()
        result = await node.fn(ctx)
        ctx[f"_result_{node.name}"] = result  # make available to downstream nodes
        return {**result, "_elapsed_s": round(time.time() - t0, 3)}

    async def _run_parallel(self, node: ParallelNode, ctx: Context) -> dict:
        logger.debug("[WorkflowEngine] Parallel: %s (%d tasks)", node.name, len(node.tasks))
        results = await asyncio.gather(
            *[self._run_task(t, ctx) for t in node.tasks],
            return_exceptions=True,
        )
        for t, r in zip(node.tasks, results):
            if isinstance(r, Exception):
                logger.error("[WorkflowEngine] Parallel task %s raised: %r", t.name, r)
        return {
            # a failed task is the string marker _failed_parallel_tasks() looks for; the
            # exception text itself stays in the log (this dict is returned to HTTP callers)
            t.name: (f"{type(r).__name__} (see server log)" if isinstance(r, Exception) else r)
            for t, r in zip(node.tasks, results)
        }

    async def _run_condition(self, node: ConditionNode, ctx: Context, prior: dict) -> Any:
        branch_taken = node.predicate(ctx)
        logger.debug("[WorkflowEngine] Condition %s → %s", node.name, branch_taken)
        target = node.if_true if branch_taken else node.if_false
        if target is None:
            return {"skipped": True, "predicate_result": branch_taken}
        return await self._execute_node(target, ctx, prior)
