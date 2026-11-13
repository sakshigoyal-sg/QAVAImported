"""
ModelRouter — task-aware, policy-driven provider and model selection.

Given a TaskType and available provider API keys, scores all candidate
(provider, model) pairs and returns the best match. Respects cost caps
and context window requirements from the routing policy.

Usage:
    from core.model_router import ModelRouter, TaskType

    router = ModelRouter()
    config = router.route(
        task_type=TaskType.TEST_GENERATION,
        available_providers={"anthropic": "sk-ant-...", "groq": "gsk_..."},
        budget_usd=0.10,          # optional hard cap
        require_context_min=50000 # optional minimum context window
    )
    # config = {"provider": "anthropic", "model": "claude-sonnet-4-6",
    #           "api_key": "sk-ant-...", "score": 0.87}
"""
import logging
from typing import Dict, Optional

from core.model_router.task_types import TaskType
from core.model_router.policy import DEFAULT_POLICIES, RoutingPolicy
from core.model_router.registry import KNOWN_MODELS, get_quality_score

logger = logging.getLogger(__name__)


class ModelRouter:

    def __init__(self, policy_overrides: Optional[Dict[TaskType, RoutingPolicy]] = None):
        self._policies = {**DEFAULT_POLICIES, **(policy_overrides or {})}

    def route(
        self,
        task_type: TaskType,
        available_providers: Dict[str, str],   # {provider: api_key}
        budget_usd: Optional[float] = None,
        require_context_min: int = 0,
        preferred_model: Optional[str] = None, # user-specified model hint
    ) -> Optional[dict]:
        """
        Returns the best (provider, model, api_key, score) dict, or None if
        no suitable candidate is available.

        Falls back gracefully: if no policy exists for task_type, uses CHAT policy.
        """
        policy = self._policies.get(task_type, self._policies[TaskType.CHAT])
        cost_cap = budget_usd if budget_usd is not None else policy.max_cost_per_call

        candidates = []

        # PRIV-004: skip a provider that is not on the customer-content
        # allow-list (ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT; unset = every
        # provider, no behaviour change) — same rule as
        # core.enterprise_provider.get_enterprise_providers().
        from core.enterprise_provider import is_provider_allowed_for_customer_content

        for provider in policy.preferred_providers:
            if not is_provider_allowed_for_customer_content(provider):
                continue
            api_key = available_providers.get(provider)
            if not api_key:
                continue  # provider not available

            models = KNOWN_MODELS.get(provider, {})
            for model_name, model_info in models.items():
                # Skip models that don't meet context window requirement
                if require_context_min and model_info["context_window"] < require_context_min:
                    continue

                # Skip if this task type has no quality score for this model
                # (means the model is not intended for this task)
                if task_type.value not in model_info["quality"]:
                    continue

                # Estimate cost for a typical call (~4k input, ~2k output tokens)
                typical_cost = (
                    model_info["cost_per_1k_input"]  * 4 +
                    model_info["cost_per_1k_output"] * 2
                )
                if cost_cap is not None and typical_cost > cost_cap:
                    continue  # exceeds budget

                quality  = model_info["quality"].get(task_type.value, 0.70)
                # Normalize cost and latency (lower is better → invert)
                max_cost    = 0.10   # reference: $0.10/call = 1.0
                max_latency = 5000   # reference: 5s = 1.0
                cost_score    = max(0, 1.0 - typical_cost / max_cost)
                latency_score = max(0, 1.0 - model_info["avg_latency_ms"] / max_latency)

                score = (
                    policy.quality_weight  * quality +
                    policy.cost_weight     * cost_score +
                    policy.latency_weight  * latency_score
                )

                # Boost score if this matches the user-preferred model
                if preferred_model and preferred_model == model_name:
                    score = min(1.0, score + 0.15)

                candidates.append({
                    "provider":  provider,
                    "model":     model_name,
                    "api_key":   api_key,
                    "score":     round(score, 4),
                    "quality":   quality,
                    "est_cost":  round(typical_cost, 6),
                    "latency_ms": model_info["avg_latency_ms"],
                })

        if not candidates:
            logger.warning("ModelRouter: no suitable candidate for %s with providers %s",
                           task_type.value, list(available_providers.keys()))
            return None

        candidates.sort(key=lambda c: -c["score"])
        best = candidates[0]
        logger.debug("ModelRouter: selected %s/%s (score=%.3f) for %s",
                     best["provider"], best["model"], best["score"], task_type.value)
        return best

    def route_from_user(
        self,
        task_type: TaskType,
        user_provider: str,
        user_api_key: str,
        user_model: str = "",
        fallback_providers: Optional[Dict[str, str]] = None,
    ) -> dict:
        """
        Route respecting an explicit user-specified provider/model, with
        automatic fallback to enterprise providers if user key is absent.
        Returns {provider, model, api_key} always — never None.
        """
        if user_api_key and user_provider:
            return {
                "provider": user_provider,
                "model": user_model or self._default_model(user_provider, task_type),
                "api_key": user_api_key,
                "score": 1.0,  # user explicitly chose this
            }

        # Fall back to router with enterprise keys
        available = {k: v for k, v in (fallback_providers or {}).items() if v}
        result = self.route(task_type, available, preferred_model=user_model or None)
        if result:
            return result

        # Last resort: return whatever the user specified even without key
        return {"provider": user_provider or "anthropic", "model": user_model or "", "api_key": "", "score": 0.0}

    def _default_model(self, provider: str, task_type: TaskType) -> str:
        """Pick the highest-quality model for a provider + task."""
        models = KNOWN_MODELS.get(provider, {})
        best_model, best_score = "", 0.0
        for model, info in models.items():
            q = info["quality"].get(task_type.value, 0.0)
            if q > best_score:
                best_score, best_model = q, model
        return best_model

    def get_recommendations(self, task_type: TaskType,
                            available_providers: Dict[str, str],
                            top_n: int = 3) -> list:
        """Return top-N scored candidates for UI display."""
        policy = self._policies.get(task_type, self._policies[TaskType.CHAT])
        all_candidates = []
        for provider, api_key in available_providers.items():
            models = KNOWN_MODELS.get(provider, {})
            for model, info in models.items():
                if task_type.value not in info["quality"]:
                    continue
                quality = info["quality"][task_type.value]
                all_candidates.append({
                    "provider": provider, "model": model,
                    "quality": quality,
                    "est_cost_per_call": round(info["cost_per_1k_input"] * 4 + info["cost_per_1k_output"] * 2, 6),
                    "avg_latency_ms": info["avg_latency_ms"],
                })
        all_candidates.sort(key=lambda c: -c["quality"])
        return all_candidates[:top_n]
