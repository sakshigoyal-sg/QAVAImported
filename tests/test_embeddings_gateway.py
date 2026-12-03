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


def test_refuses_to_call_a_disallowed_provider_and_does_not_fall_back_to_local(monkeypatch):
    monkeypatch.setattr(emb, "_USE_OPENAI", True)
    fake_client = MagicMock()
    monkeypatch.setattr(emb, "_get_openai_client", lambda: fake_client)
    fake_local = MagicMock()
    monkeypatch.setattr(emb, "_get_local_model", lambda: fake_local)

    with patch("core.enterprise_provider.is_provider_allowed_for_customer_content", return_value=False):
        with pytest.raises(emb.EmbeddingProviderError, match="not an allowed provider"):
            emb.embed_texts(["some text"])

    fake_client.embeddings.create.assert_not_called()
    fake_local.encode.assert_not_called()      # a local vector must never stand in for an OpenAI one (ADR-099)


def test_openai_failure_is_bounded_explicit_and_never_padded(monkeypatch):
    monkeypatch.setattr(emb, "_USE_OPENAI", True)
    monkeypatch.setattr(emb, "_RETRY_DELAY", 0)
    fake_client = MagicMock()
    fake_client.embeddings.create.side_effect = RuntimeError("503")
    monkeypatch.setattr(emb, "_get_openai_client", lambda: fake_client)
    fake_local = MagicMock()
    monkeypatch.setattr(emb, "_get_local_model", lambda: fake_local)

    with patch("core.enterprise_provider.is_provider_allowed_for_customer_content", return_value=True):
        with pytest.raises(emb.EmbeddingProviderError, match="failed after"):
            emb.embed_texts(["some text"])

    assert fake_client.embeddings.create.call_count == emb._RETRY_ATTEMPTS   # bounded
    fake_local.encode.assert_not_called()


def test_wrong_sized_openai_vectors_are_refused(monkeypatch):
    monkeypatch.setattr(emb, "_USE_OPENAI", True)
    fake_client = MagicMock()
    fake_client.embeddings.create.return_value = _fake_openai_response([[0.1] * 384])
    monkeypatch.setattr(emb, "_get_openai_client", lambda: fake_client)
    with patch("core.enterprise_provider.is_provider_allowed_for_customer_content", return_value=True):
        with pytest.raises(emb.EmbeddingProviderError, match="1536"):
            emb.embed_texts(["some text"])


def test_a_transient_openai_error_is_retried_then_succeeds(monkeypatch):
    monkeypatch.setattr(emb, "_USE_OPENAI", True)
    monkeypatch.setattr(emb, "_RETRY_DELAY", 0)
    fake_client = MagicMock()
    fake_client.embeddings.create.side_effect = [RuntimeError("429"), _fake_openai_response([[0.1] * 1536])]
    monkeypatch.setattr(emb, "_get_openai_client", lambda: fake_client)
    with patch("core.enterprise_provider.is_provider_allowed_for_customer_content", return_value=True):
        assert len(emb.embed_texts(["some text"])[0]) == 1536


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
