"""
Workflow Loader — provides named built-in workflows.

New workflows can be added here without modifying the engine.
All workflows use existing portal API endpoints via async HTTP (aiohttp/httpx)
or directly call core engine functions — they don't bypass existing contracts.

Available workflows:
  impact_analysis_full    — parse → analyze → export → KB save
  test_generation_quick   — extract reqs → generate TCs → validate
  agent_cycle             — monitoring → quality → knowledge → report
"""
from __future__ import annotations

import os
from typing import Any

from .workflow_engine import (
    Workflow, TaskNode, ParallelNode, ConditionNode, Context
)

# ── Shared task helpers ────────────────────────────────────────────────────────

async def _noop(ctx: Context) -> dict:
    return {"status": "ok", "note": "placeholder"}


async def _health_check(ctx: Context) -> dict:
    """Ping portal health endpoint."""
    import aiohttp
    url = ctx.get("portal_url", os.environ.get("PORTAL_URL", "http://localhost:8000"))
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(f"{url}/health", timeout=aiohttp.ClientTimeout(total=5)) as r:
                return {"status": "ok" if r.status == 200 else "degraded", "http_status": r.status}
    except Exception as exc:
        return {"status": "error", "error": str(exc)}


async def _validate_context_keys(ctx: Context) -> dict:
    required = ctx.get("_required_keys", [])
    missing = [k for k in required if k not in ctx]
    return {"valid": not missing, "missing_keys": missing}


# ── Built-in workflow: impact_analysis_full ────────────────────────────────────

def _build_impact_full() -> Workflow:
    return Workflow(
        name="impact_analysis_full",
        description="Full release impact analysis: health-check → validate input → analyze → save KB",
        steps=[
            TaskNode("health_check", _health_check, on_error="skip"),
            TaskNode("validate_input", _validate_context_keys, on_error="fail"),
            ConditionNode(
                "skip_if_invalid",
                predicate=lambda ctx: ctx.get("_result_validate_input", {}).get("valid", True),
                if_true=TaskNode("analyze", _noop),   # caller replaces with real analyze fn
                if_false=None,
            ),
            TaskNode("save_kb", _noop, on_error="skip"),
        ],
    )


# ── Built-in workflow: test_generation_quick ──────────────────────────────────

def _build_test_quick() -> Workflow:
    return Workflow(
        name="test_generation_quick",
        description="Extract requirements, generate test cases, validate output",
        steps=[
            TaskNode("health_check", _health_check, on_error="skip"),
            ParallelNode("prereqs", [
                TaskNode("validate_input", _validate_context_keys, on_error="fail"),
            ]),
            TaskNode("generate", _noop, on_error="fail"),  # caller injects real fn
            TaskNode("validate_output", _noop, on_error="skip"),
        ],
    )


# ── Built-in workflow: agent_cycle ────────────────────────────────────────────

def _build_agent_cycle() -> Workflow:
    return Workflow(
        name="agent_cycle",
        description="Full autonomous agent cycle: monitoring → quality+knowledge → report",
        steps=[
            TaskNode("monitoring",  _noop, on_error="fail"),
            ParallelNode("phase2", [
                TaskNode("quality",   _noop, on_error="skip"),
                TaskNode("knowledge", _noop, on_error="skip"),
            ]),
            TaskNode("report", _noop, on_error="skip"),
        ],
    )


# ── Registry + loader ──────────────────────────────────────────────────────────

_REGISTRY: dict[str, Any] = {
    "impact_analysis_full":  _build_impact_full,
    "test_generation_quick": _build_test_quick,
    "agent_cycle":           _build_agent_cycle,
}


def load_workflow(name: str) -> Workflow:
    """
    Load a named workflow by key.

    Args:
        name: Workflow identifier (see _REGISTRY keys above)

    Returns:
        Workflow instance ready for WorkflowEngine.run()

    Raises:
        KeyError: if workflow name is not registered
    """
    builder = _REGISTRY.get(name)
    if builder is None:
        available = list(_REGISTRY.keys())
        raise KeyError(f"Unknown workflow {name!r}. Available: {available}")
    return builder()


def list_workflows() -> list[dict]:
    """Return metadata for all registered workflows."""
    return [
        {"name": name, "description": builder().description}
        for name, builder in _REGISTRY.items()
    ]
