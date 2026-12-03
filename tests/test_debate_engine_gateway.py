"""SEC-080 (2026-11-23): debate mode's own dispatch point (core.debate_engine
._call_provider) used to bypass the cost/budget gate and data minimization
entirely — core.test_generator.call_ai's gateway only covers callers that go
through call_ai, and a debate's per-participant/per-phase calls never did.
Verifies both are now enforced at that one real dispatch point."""
import pytest

from core import debate_engine as de


@pytest.fixture(autouse=True)
def _clear_circuit_breaker():
    from core import enterprise_provider as ep
    ep._circuit_broken_until.clear()
    yield


def test_call_provider_refuses_when_per_call_token_cap_exceeded(monkeypatch):
    monkeypatch.setenv("MAX_TOKENS_PER_CALL", "10")
    called = {"n": 0}
    monkeypatch.setattr(de, "_call_anthropic", lambda *a, **k: called.__setitem__("n", called["n"] + 1) or "x")

    with pytest.raises(Exception) as exc_info:
        de._call_provider("anthropic", "claude-sonnet-4-6", "system prompt text", "user prompt text", 4000)

    from core.cost_tracker import CallTooLarge
    assert isinstance(exc_info.value, CallTooLarge)
    assert called["n"] == 0  # the provider SDK call itself was never reached


def test_call_provider_refuses_when_daily_budget_exhausted(monkeypatch):
    monkeypatch.delenv("MAX_TOKENS_PER_CALL", raising=False)
    called = {"n": 0}
    monkeypatch.setattr(de, "_call_anthropic", lambda *a, **k: called.__setitem__("n", called["n"] + 1) or "x")

    from core.settings import settings
    import core.cost_tracker as tracker_module
    monkeypatch.setattr(settings, "max_daily_cost_usd", 0.0001, raising=False)
    tracker = tracker_module.CostTracker()
    monkeypatch.setattr(tracker_module, "cost_tracker", tracker)

    # The estimate alone exceeds the tiny cap. Check both the immediate refusal
    # and the latched checkpoint refusal on this test's own tracker.
    with pytest.raises(tracker_module.DailyBudgetExhausted):
        de._call_provider("anthropic", "claude-sonnet-4-6", "system", "user", 4000)
    assert tracker.budget_exhausted()
    assert called["n"] == 0


def test_call_provider_applies_data_minimization_when_enabled(monkeypatch):
    monkeypatch.delenv("MAX_TOKENS_PER_CALL", raising=False)
    monkeypatch.delenv("MAX_DAILY_COST_USD", raising=False)
    monkeypatch.setenv("ENABLE_DATA_MINIMIZATION", "true")
    seen = {}

    def _fake_call(system, user, model, max_tokens):
        seen["system"] = system
        seen["user"] = user
        return "ok"

    monkeypatch.setattr(de, "_call_anthropic", _fake_call)
    de._call_provider(
        "anthropic", "claude-sonnet-4-6",
        "contact jane.doe@example.com for details",
        "card 4111 1111 1111 1111 was used",
        4000,
    )
    assert "jane.doe@example.com" not in seen["system"]
    assert "[REDACTED_EMAIL]" in seen["system"]
    assert "4111 1111 1111 1111" not in seen["user"]


def test_call_provider_skips_minimization_when_disabled(monkeypatch):
    monkeypatch.delenv("MAX_TOKENS_PER_CALL", raising=False)
    monkeypatch.delenv("MAX_DAILY_COST_USD", raising=False)
    monkeypatch.setenv("ENABLE_DATA_MINIMIZATION", "false")
    seen = {}

    def _fake_call(system, user, model, max_tokens):
        seen["system"] = system
        return "ok"

    monkeypatch.setattr(de, "_call_anthropic", _fake_call)
    de._call_provider("anthropic", "claude-sonnet-4-6", "contact jane.doe@example.com", "user", 4000)
    assert "jane.doe@example.com" in seen["system"]
