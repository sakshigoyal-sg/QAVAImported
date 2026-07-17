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
                "status":    "complete" | "partial" | "failed",
                "elapsed_s": float,
                "steps":     {step_name: StepResult},
            }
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
                logger.error("[WorkflowEngine] Step %s failed: %s", node.name, exc)
                step_results[node.name] = {"status": "error", "error": str(exc)}
                if getattr(node, "on_error", "fail") == "fail":
                    status = "failed"
                    break
                status = "partial"

        elapsed = round(time.time() - start, 2)
        logger.info("[WorkflowEngine] %s done in %.2fs — status=%s", workflow.name, elapsed, status)
        return {
            "workflow":  workflow.name,
            "status":    status,
            "elapsed_s": elapsed,
            "steps":     step_results,
        }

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
        return {
            t.name: (str(r) if isinstance(r, Exception) else r)
            for t, r in zip(node.tasks, results)
        }

    async def _run_condition(self, node: ConditionNode, ctx: Context, prior: dict) -> Any:
        branch_taken = node.predicate(ctx)
        logger.debug("[WorkflowEngine] Condition %s → %s", node.name, branch_taken)
        target = node.if_true if branch_taken else node.if_false
        if target is None:
            return {"skipped": True, "predicate_result": branch_taken}
        return await self._execute_node(target, ctx, prior)
