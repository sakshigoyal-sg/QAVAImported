"""The RAG copilot must fall back to another provider when one is out of quota."""
from core.copilot.rag import query_engine as qe


def test_anthropic_usage_cap_counts_as_billing_error():
    err = Exception("Error code: 400 - {'type': 'error', 'error': {'type': 'invalid_request_error', "
                    "'message': 'You have reached your specified API usage limits. You will regain "
                    "access on 2026-10-01 at 00:00 UTC.'}}")
    assert qe._is_billing_error(err)


def test_ordinary_failure_is_not_a_billing_error():
    assert not qe._is_billing_error(Exception("Connection reset by peer"))


def test_usage_cap_falls_through_to_next_provider(monkeypatch):
    def capped(*_a, **_k):
        raise Exception("You have reached your specified API usage limits.")

    monkeypatch.setattr(qe, "_call_anthropic", capped)
    monkeypatch.setattr(qe, "_call_groq", lambda *a, **k: "answer from groq")
    monkeypatch.setattr(qe, "_has_key", lambda p: p in ("anthropic", "groq"))
    assert qe._call_llm("sys", "user", "anthropic", "claude-sonnet-4-5") == "answer from groq"
