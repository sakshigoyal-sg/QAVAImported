"""
One tool-calling turn for the configuration platform's two agents (the FSCR
session and the Configuration Assistant), over the providers already
configured for this deployment (core/enterprise_provider.py): Anthropic's
Messages API natively, and the OpenAI-compatible providers (Groq, OpenRouter,
Together, Cerebras) through their chat-completions tool calling.

Conversations are kept in one neutral, Anthropic-shaped format:
  {"role": "user"|"assistant", "content": [
      {"type": "text", "text": ...} |
      {"type": "tool_use", "id", "name", "input"} |
      {"type": "tool_result", "tool_use_id", "content", "is_error"?}]}
so a conversation can continue on another provider if the first one stops
answering (usage cap, outage). chat_turn() returns
  {"stop_reason": "tool_use"|"end_turn"|"max_tokens"|"refusal",
   "content": [neutral blocks], "provider", "model"}.

Tests pass their own `llm` callable to the agents instead; this module is
never mocked from inside.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

ANTHROPIC_MODEL = os.environ.get("CONFIG_AGENT_ANTHROPIC_MODEL", "claude-opus-5-5")
TURN_TIMEOUT_S = float(os.environ.get("CONFIG_AGENT_TURN_TIMEOUT_S", "150"))
_OPENAI_COMPATIBLE = ("groq", "openrouter", "togetherai", "cerebras")


class NoToolProvider(RuntimeError):
    pass


def _budget_error_class():
    from core.cost_tracker import DailyBudgetExhausted

    class ToolBudgetExhausted(NoToolProvider, DailyBudgetExhausted):
        """The daily AI cost cap is reached. A NoToolProvider (so existing
        callers stop the conversation cleanly) and a CostLimitError (so it is
        never retried on another provider)."""
    return ToolBudgetExhausted


def _approx_tokens(system: str, messages: list, extra: int = 0) -> int:
    try:
        chars = len(system or "") + len(json.dumps(messages, default=str))
    except (TypeError, ValueError):
        chars = len(system or "")
    return chars // 4 + int(extra or 0)


def _candidates(state: Dict) -> List[tuple]:
    from core.enterprise_provider import get_enterprise_providers, is_provider_circuit_broken

    avail = [(p, k, m) for p, k, m in get_enterprise_providers() if p == "anthropic" or p in _OPENAI_COMPATIBLE]
    avail = [(p, k, ANTHROPIC_MODEL if p == "anthropic" else m) for p, k, m in avail]
    sticky = state.get("provider")
    avail.sort(key=lambda c: (c[0] != sticky, is_provider_circuit_broken(c[0])))
    return avail


def _anthropic_turn(key: str, model: str, system: str, tools: list, messages: list, max_tokens: int) -> Dict:
    import anthropic

    # The SDK default is a 10-minute timeout with 2 retries: a stalled provider would hold a
    # worker thread (and the user's request) for up to half an hour per turn.
    client = anthropic.Anthropic(api_key=key, timeout=TURN_TIMEOUT_S, max_retries=1)
    resp = client.messages.create(model=model, max_tokens=max_tokens, system=system, tools=tools, messages=messages)
    content = []
    for b in resp.content:
        if b.type == "text":
            content.append({"type": "text", "text": b.text})
        elif b.type == "tool_use":
            content.append({"type": "tool_use", "id": b.id, "name": b.name, "input": dict(b.input or {})})
    return {"stop_reason": resp.stop_reason, "content": content}


def _to_openai(system: str, messages: list) -> list:
    out = [{"role": "system", "content": system}]
    for m in messages:
        blocks = m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": m["content"]}]
        if m["role"] == "assistant":
            text = "\n".join(b["text"] for b in blocks if b["type"] == "text")
            calls = [{"id": b["id"], "type": "function",
                      "function": {"name": b["name"], "arguments": json.dumps(b["input"])}}
                     for b in blocks if b["type"] == "tool_use"]
            msg = {"role": "assistant", "content": text or None}
            if calls:
                msg["tool_calls"] = calls
            out.append(msg)
        else:
            for b in blocks:
                if b["type"] == "tool_result":
                    content = b["content"] if isinstance(b["content"], str) else json.dumps(b["content"])
                    out.append({"role": "tool", "tool_call_id": b["tool_use_id"],
                                "content": ("ERROR: " if b.get("is_error") else "") + content})
            texts = [b["text"] for b in blocks if b["type"] == "text"]
            if texts:
                out.append({"role": "user", "content": "\n".join(texts)})
    return out


def _openai_turn(provider: str, key: str, model: str, system: str, tools: list, messages: list,
                 max_tokens: int) -> Dict:
    from core.test_generator import create_ai_client

    client = create_ai_client(provider, key)
    fn_tools = [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                                   "parameters": t["input_schema"]}} for t in tools]
    resp = client.chat.completions.create(model=model, messages=_to_openai(system, messages), tools=fn_tools,
                                          tool_choice="auto", max_tokens=max_tokens, temperature=0,
                                          timeout=TURN_TIMEOUT_S)
    choice = resp.choices[0]
    content = []
    if choice.message.content:
        content.append({"type": "text", "text": choice.message.content})
    for tc in choice.message.tool_calls or []:
        try:
            args = json.loads(tc.function.arguments or "{}")
        except json.JSONDecodeError:
            args = {"_unparseable_arguments": tc.function.arguments}
        content.append({"type": "tool_use", "id": tc.id, "name": tc.function.name, "input": args})
    stop = {"tool_calls": "tool_use", "length": "max_tokens", "content_filter": "refusal"}.get(
        choice.finish_reason, "end_turn")
    if any(b["type"] == "tool_use" for b in content):
        stop = "tool_use"
    return {"stop_reason": stop, "content": content}


def chat_turn(system: str, tools: list, messages: list, state: Optional[Dict] = None,
              max_tokens: int = 8000) -> Dict:
    """One model turn. `state` (per conversation) remembers the provider that
    answered, so a conversation stays on one provider unless it fails."""
    from core.enterprise_provider import mark_provider_failure

    from core.cost_tracker import cost_tracker
    from core.prompt_safety import with_untrusted_rule

    system = with_untrusted_rule(system)   # VAPT-030: documents and tool results are data
    state = state if state is not None else {}
    errors = []
    # VAPT-021: every agent turn counts against MAX_DAILY_COST_USD. Refused
    # before the call when the day's real spend has reached the cap; usage is
    # recorded after it (estimated from text size: the neutral turn format does
    # not carry the provider's own token counts).
    reason = cost_tracker.budget_exhausted()
    if reason:
        raise _budget_error_class()(reason)
    for provider, key, model in _candidates(state):
        try:
            if provider == "anthropic":
                out = _anthropic_turn(key, model, system, tools, messages, max_tokens)
            else:
                out = _openai_turn(provider, key, model, system, tools, messages, max_tokens)
            state["provider"] = provider
            out.update(provider=provider, model=model)
            try:
                cost_tracker.record_llm_call(
                    provider, model, input_tokens=_approx_tokens(system, messages),
                    output_tokens=_approx_tokens("", out.get("content") or []),
                    call_purpose="config_tool_turn", job_type="config_platform")
            except Exception:
                logger.debug("tool turn usage not recorded", exc_info=True)
            return out
        except Exception as e:
            logger.warning("tool turn failed on %s: %s", provider, type(e).__name__)
            mark_provider_failure(provider, str(e))
            errors.append(f"{provider}: {type(e).__name__}")
    raise NoToolProvider("no tool-capable provider answered (" + "; ".join(errors) + ")" if errors
                         else "no tool-capable provider is configured")
