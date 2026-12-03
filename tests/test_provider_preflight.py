"""Direct SDK call paths (agent loops, vision frames, intent classifier, release extraction) honour the same allow-list, budget and usage
accounting as core.test_generator.call_ai. Deterministic fakes, no network."""
from types import SimpleNamespace as NS

import pytest

from core import provider_preflight as pf
from core.cost_tracker import CostLimitError
from core.enterprise_provider import ProviderNotAllowedError


def test_disallowed_provider_is_refused_for_customer_content_only(monkeypatch):
    monkeypatch.setattr("core.enterprise_provider.is_provider_allowed_for_customer_content", lambda p: p == "anthropic")
    pf.preflight("anthropic", "m", "t")
    with pytest.raises(ProviderNotAllowedError):
        pf.preflight("groq", "m", "t")
    pf.preflight("groq", "m", "t", customer_content=False)  # public Oracle material: allow-list does not apply


def test_oversized_call_is_refused_by_the_shared_budget(monkeypatch):
    from core import cost_tracker as ct
    monkeypatch.setattr(ct, "per_call_token_cap", lambda: 1000)
    with pytest.raises(CostLimitError):
        pf.preflight("anthropic", "m", "t", "x" * 40000, "", 100)


def test_usage_shapes_for_each_provider_family():
    assert pf.usage_of(NS(usage=NS(input_tokens=5, output_tokens=7, cache_read_input_tokens=2, cache_creation_input_tokens=1))) == (5, 7, 2, 1)
    assert pf.usage_of(NS(usage=NS(prompt_tokens=3, completion_tokens=4))) == (3, 4, 0, 0)
    assert pf.usage_of(NS(usage_metadata=NS(prompt_token_count=9, candidates_token_count=1))) == (9, 1, 0, 0)
    assert pf.usage_of(NS()) == (0, 0, 0, 0)


def test_record_usage_writes_provider_reported_tokens_and_never_raises(monkeypatch):
    seen = []
    from core import cost_tracker as ct
    monkeypatch.setattr(ct.cost_tracker, "record_llm_call", lambda *a, **k: seen.append((a, k)))
    pf.record_usage("openai", "gpt", NS(usage=NS(prompt_tokens=3, completion_tokens=4)), "x")
    assert seen[0][0][2:4] == (3, 4)
    monkeypatch.setattr(ct.cost_tracker, "record_llm_call", lambda *a, **k: 1 / 0)
    pf.record_usage("openai", "gpt", NS(usage=NS(prompt_tokens=1, completion_tokens=1)), "x")


def test_intent_classifier_refused_provider_falls_back_to_default_without_calling_sdk(monkeypatch):
    from core.copilot.rag import intent_classifier as ic
    monkeypatch.setattr("core.enterprise_provider.is_provider_allowed_for_customer_content", lambda p: False)
    called = []
    monkeypatch.setitem(__import__("sys").modules, "openai", NS(OpenAI=lambda **k: called.append(1)))
    assert ic._classify_with_llm("how do I set up AP?", "openai") == ic.DEFAULT_INTENT
    assert called == []


def test_vision_batch_is_refused_before_any_frame_leaves(monkeypatch):
    import inspect
    from core import video_analyzer as va
    src = inspect.getsource(va)
    assert src.index("preflight(provider, model, \"video_vision\"") < src.index("return _call_vision_anthropic(client, model, batch")


def test_agent_loops_preflight_before_each_turn():
    import inspect
    from agent import agent, sub_agents
    assert inspect.getsource(agent).count("preflight(") == 2  # Anthropic loop and OpenAI-compatible loop
    assert inspect.getsource(sub_agents).count("preflight(") == 1
    a = inspect.getsource(agent)
    assert a.index('preflight("anthropic"') < a.index("self._ai_client.messages.create")
    assert a.index("preflight(self.provider") < a.index("self._ai_client.chat.completions.create")
