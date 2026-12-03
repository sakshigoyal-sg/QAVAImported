"""Shared pre-call checks and actual-usage recording for the provider paths that cannot go through core.test_generator.call_ai.

call_ai() is the dispatch chokepoint for single-shot text generation: allow-list, per-call budget, untrusted-data rule, minimisation, trace and
usage. Some paths legitimately keep their own SDK call because call_ai cannot express them (multi-turn tool loops, vision frames, streaming).
They used to skip the controls as a result. This module is NOT a second gateway: it calls the same primitives call_ai calls
(core.enterprise_provider allow-list, core.cost_tracker budget and record_llm_call) so a refusal and a usage row mean the same thing on
every path, and it does not change what any caller sends or receives.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Optional

logger = logging.getLogger(__name__)


def preflight(provider: str, model: str, call_purpose: str, system_prompt: str = "", user_prompt: str = "", max_tokens: int = 0,
              customer_content: bool = True) -> None:
    """Raise ProviderNotAllowedError (provider not on ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT) or a CostLimitError subclass (per-call cap or
    daily budget) before a direct SDK call. customer_content=False skips the allow-list for calls that only carry public Oracle material."""
    from . import call_trace
    from .cost_tracker import CostLimitError, cost_tracker
    from .enterprise_provider import ProviderNotAllowedError, is_provider_allowed_for_customer_content
    if customer_content and not is_provider_allowed_for_customer_content(provider):
        err = ProviderNotAllowedError(f"Provider '{provider}' is not on ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT and was refused before the call ({call_purpose}).")
        call_trace.record_call(ts=time.time(), event="provider_not_allowed", provider=provider, model=model, call_purpose=call_purpose,
                               error=str(err), error_type=type(err).__name__)
        raise err
    try:
        cost_tracker.check_call_budget(provider, cost_tracker.estimate_call_tokens(system_prompt, user_prompt, max_tokens))
    except CostLimitError as err:
        call_trace.record_call(ts=time.time(), event="budget_refused", provider=provider, model=model, call_purpose=call_purpose,
                               error=str(err), error_type=type(err).__name__)
        raise


def usage_of(response: Any) -> tuple:
    """(input_tokens, output_tokens, cache_read, cache_write) as the provider reported them; zeros when the response carries none."""
    u = getattr(response, "usage", None)
    if u is not None:
        if hasattr(u, "input_tokens"):  # Anthropic
            return (int(getattr(u, "input_tokens", 0) or 0), int(getattr(u, "output_tokens", 0) or 0),
                    int(getattr(u, "cache_read_input_tokens", 0) or 0), int(getattr(u, "cache_creation_input_tokens", 0) or 0))
        if hasattr(u, "prompt_tokens"):  # OpenAI-compatible
            return int(getattr(u, "prompt_tokens", 0) or 0), int(getattr(u, "completion_tokens", 0) or 0), 0, 0
    g = getattr(response, "usage_metadata", None)  # Gemini
    if g is not None:
        return int(getattr(g, "prompt_token_count", 0) or 0), int(getattr(g, "candidates_token_count", 0) or 0), 0, 0
    return 0, 0, 0, 0


def record_usage(provider: str, model: str, response: Any, call_purpose: str, started: Optional[float] = None, job_type: str = "") -> None:
    """Write the provider-reported usage through cost_tracker.record_llm_call. Never raises: accounting must not break the call it describes."""
    try:
        from .cost_tracker import cost_tracker
        i, o, cr, cw = usage_of(response)
        cost_tracker.record_llm_call(provider, model, i, o, call_purpose=call_purpose, job_type=job_type,
                                     duration_ms=int((time.time() - started) * 1000) if started else 0, cache_read_tokens=cr, cache_write_tokens=cw)
    except Exception:  # noqa: BLE001
        logger.warning("usage accounting failed for %s/%s (%s)", provider, model, call_purpose, exc_info=True)
