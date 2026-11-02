"""
One JSON-returning LLM call for the configuration platform, over the
existing server-side provider cascade (core/enterprise_provider.py) and the
existing logged call path (core/test_generator.py::call_ai). Nothing new is
invented here: no separate client stack, no new provider keys.

Tests replace `completer` with a fake; real runs never do.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Callable, Optional

logger = logging.getLogger(__name__)

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


class LLMUnavailable(RuntimeError):
    pass


def _default_completer(system: str, user: str, purpose: str, max_tokens: int) -> str:
    from core.enterprise_provider import get_enterprise_providers, mark_provider_failure
    from core.test_generator import call_ai, create_ai_client

    errors = []
    for provider, key, model in get_enterprise_providers():
        try:
            client = create_ai_client(provider, key)
            return call_ai(client, provider, model, system, user, max_tokens=max_tokens,
                           call_purpose=purpose, temperature=0.0)
        except Exception as e:  # try the next configured provider
            mark_provider_failure(provider, str(e))
            errors.append(f"{provider}: {type(e).__name__}")
    raise LLMUnavailable("no LLM provider succeeded (" + "; ".join(errors) + ")" if errors
                         else "no server-side LLM provider is configured")


completer: Callable[[str, str, str, int], str] = _default_completer


def parse_json(text: str):
    text = _FENCE.sub("", (text or "").strip())
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
        end = max(text.rfind("}"), text.rfind("]"))
        if start >= 0 and end > start:
            return json.loads(text[start:end + 1])
        raise


def complete_json(system: str, user: str, purpose: str, max_tokens: int = 8000,
                  fn: Optional[Callable] = None):
    raw = (fn or completer)(system, user, purpose, max_tokens)
    return parse_json(raw)
