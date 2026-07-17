"""
Routing policies: one per TaskType. Define preferred providers, weights, and constraints.
"""
from dataclasses import dataclass, field
from typing import List, Optional

from core.model_router.task_types import TaskType


@dataclass
class RoutingPolicy:
    task_type:           TaskType
    preferred_providers: List[str]          # in preference order
    quality_weight:      float = 0.5
    cost_weight:         float = 0.3
    latency_weight:      float = 0.2
    max_cost_per_call:   Optional[float] = None   # USD cap; None = no cap
    require_context_min: int = 0                  # minimum context window tokens required


# Default policies — loaded by ModelRouter at startup.
# These are overridable via database (future: per-project policy overrides).
DEFAULT_POLICIES: dict = {
    TaskType.TEST_GENERATION: RoutingPolicy(
        task_type=TaskType.TEST_GENERATION,
        preferred_providers=["anthropic", "openai", "gemini", "groq"],
        quality_weight=0.6, cost_weight=0.2, latency_weight=0.2,
        max_cost_per_call=0.15,
    ),
    TaskType.IMPACT_ANALYSIS: RoutingPolicy(
        task_type=TaskType.IMPACT_ANALYSIS,
        preferred_providers=["anthropic", "openai", "gemini", "groq"],
        quality_weight=0.65, cost_weight=0.2, latency_weight=0.15,
        max_cost_per_call=0.15,
    ),
    TaskType.FDD: RoutingPolicy(
        task_type=TaskType.FDD,
        preferred_providers=["anthropic", "openai", "gemini"],
        quality_weight=0.6, cost_weight=0.2, latency_weight=0.2,
        max_cost_per_call=0.20,
    ),
    TaskType.VIDEO_ANALYSIS: RoutingPolicy(
        task_type=TaskType.VIDEO_ANALYSIS,
        preferred_providers=["gemini", "openai", "anthropic"],
        quality_weight=0.55, cost_weight=0.25, latency_weight=0.2,
    ),
    TaskType.EMBEDDING: RoutingPolicy(
        task_type=TaskType.EMBEDDING,
        preferred_providers=["openai", "gemini"],
        quality_weight=0.4, cost_weight=0.5, latency_weight=0.1,
        max_cost_per_call=0.001,
    ),
    TaskType.EVALUATION: RoutingPolicy(
        task_type=TaskType.EVALUATION,
        preferred_providers=["anthropic", "groq", "openai"],
        quality_weight=0.4, cost_weight=0.5, latency_weight=0.1,
        max_cost_per_call=0.03,
    ),
    TaskType.DEBATE_CRITIQUE: RoutingPolicy(
        task_type=TaskType.DEBATE_CRITIQUE,
        preferred_providers=["groq", "anthropic", "gemini"],
        quality_weight=0.4, cost_weight=0.3, latency_weight=0.3,
        max_cost_per_call=0.05,
    ),
    TaskType.CHAT: RoutingPolicy(
        task_type=TaskType.CHAT,
        preferred_providers=["anthropic", "openai", "gemini", "groq"],
        quality_weight=0.5, cost_weight=0.3, latency_weight=0.2,
        max_cost_per_call=0.10,
    ),
    TaskType.SCENARIO_BUILD: RoutingPolicy(
        task_type=TaskType.SCENARIO_BUILD,
        preferred_providers=["anthropic", "openai", "gemini"],
        quality_weight=0.65, cost_weight=0.2, latency_weight=0.15,
        max_cost_per_call=0.20,
    ),
    TaskType.DOCUMENT_INGEST: RoutingPolicy(
        task_type=TaskType.DOCUMENT_INGEST,
        preferred_providers=["anthropic", "gemini", "groq"],
        quality_weight=0.4, cost_weight=0.5, latency_weight=0.1,
        max_cost_per_call=0.05,
    ),
}
