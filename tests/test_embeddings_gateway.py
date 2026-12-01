"""G1-2/G1-6 (2026-11-24): core.copilot.embeddings.embed_texts() used to send raw
text straight to OpenAI's embeddings API whenever OPENAI_API_KEY was set, with
no provider allow-list check and no data minimization — the one real
customer-content dispatch point that bypassed both gates core.test_generator
.call_ai() already enforces. Verifies both are now applied at this chokepoint,
and that a disallowed provider degrades to the local model rather than ever
calling OpenAI, mirroring the existing on-failure fallback."""
from unittest.mock import MagicMock, patch

import pytest

from core.copilot import embeddings as emb


@pytest.fixture(autouse=True)
def _reset_openai_client():
    emb._openai_client = None
    yield
    emb._openai_client = None


def _fake_openai_response(vectors):
    resp = MagicMock()
    resp.data = [MagicMock(embedding=v) for v in vectors]
    return resp


def test_applies_data_minimization_before_calling_openai(monkeypatch):
    monkeypatch.setattr(emb, "_USE_OPENAI", True)
    monkeypatch.setenv("ENABLE_DATA_MINIMIZATION", "true")
    seen_inputs = {}

    def _fake_create(model, input):
        seen_inputs["input"] = input
        return _fake_openai_response([[0.1] * 1536 for _ in input])

    fake_client = MagicMock()
    fake_client.embeddings.create.side_effect = _fake_create
    monkeypatch.setattr(emb, "_get_openai_client", lambda: fake_client)

    with patch("core.enterprise_provider.is_provider_allowed_for_customer_content", return_value=True):
        emb.embed_texts(["contact jane.doe@example.com for details"])

    assert "jane.doe@example.com" not in seen_inputs["input"][0]
    assert "[REDACTED_EMAIL]" in seen_inputs["input"][0]


def test_skips_minimization_when_disabled(monkeypatch):
    monkeypatch.setattr(emb, "_USE_OPENAI", True)
    monkeypatch.setenv("ENABLE_DATA_MINIMIZATION", "false")
    seen_inputs = {}

    def _fake_create(model, input):
        seen_inputs["input"] = input
        return _fake_openai_response([[0.1] * 1536 for _ in input])

    fake_client = MagicMock()
    fake_client.embeddings.create.side_effect = _fake_create
    monkeypatch.setattr(emb, "_get_openai_client", lambda: fake_client)

    with patch("core.enterprise_provider.is_provider_allowed_for_customer_content", return_value=True):
        emb.embed_texts(["contact jane.doe@example.com"])

    assert "jane.doe@example.com" in seen_inputs["input"][0]


def test_refuses_to_call_a_disallowed_provider(monkeypatch):
    monkeypatch.setattr(emb, "_USE_OPENAI", True)
    fake_client = MagicMock()
    monkeypatch.setattr(emb, "_get_openai_client", lambda: fake_client)
    fake_local = MagicMock()
    fake_local.encode.return_value = [[0.5, 0.5]]
    monkeypatch.setattr(emb, "_get_local_model", lambda: fake_local)

    with patch("core.enterprise_provider.is_provider_allowed_for_customer_content", return_value=False):
        result = emb.embed_texts(["some text"])

    fake_client.embeddings.create.assert_not_called()
    fake_local.encode.assert_called_once()
    assert len(result[0]) == 1536  # zero-padded, same shape as the on-failure fallback


def test_calls_openai_when_provider_is_allowed(monkeypatch):
    monkeypatch.setattr(emb, "_USE_OPENAI", True)
    fake_client = MagicMock()
    fake_client.embeddings.create.return_value = _fake_openai_response([[0.1] * 1536])
    monkeypatch.setattr(emb, "_get_openai_client", lambda: fake_client)

    with patch("core.enterprise_provider.is_provider_allowed_for_customer_content", return_value=True):
        emb.embed_texts(["some text"])

    fake_client.embeddings.create.assert_called_once()


def test_an_openai_chat_key_alone_does_not_switch_embeddings_to_openai(monkeypatch):
    """ADR-099: stored vectors are 384-dim local; OPENAI_API_KEY (needed for chat) must not change the query embedding dimension."""
    import importlib
    import core.copilot.embeddings as emb
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-real")
    monkeypatch.delenv("EMBEDDING_PROVIDER", raising=False)
    try:
        reloaded = importlib.reload(emb)
        assert reloaded._USE_OPENAI is False and reloaded.EMBEDDING_DIM == 384
        monkeypatch.setenv("EMBEDDING_PROVIDER", "openai")
        reloaded = importlib.reload(emb)
        assert reloaded._USE_OPENAI is True and reloaded.EMBEDDING_DIM == 1536
    finally:
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.delenv("EMBEDDING_PROVIDER", raising=False)
        importlib.reload(emb)
