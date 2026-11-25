"""PRIV-004/005 — ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT: unset = every
provider (no behaviour change); when set, a disallowed provider is skipped
in every cascade and refused when explicitly chosen."""
import pytest

from core import enterprise_provider as ep


@pytest.fixture(autouse=True)
def _clear_circuit_breaker():
    # get_enterprise_providers also consults the in-memory circuit breaker;
    # keep these tests independent of whatever another test left behind.
    ep._circuit_broken_until.clear()
    yield


@pytest.fixture(autouse=True)
def _clear_platform_keys_cache():
    ep.set_platform_keys_cache({})
    yield
    ep.set_platform_keys_cache({})


def _set_keys(monkeypatch, **provider_keys):
    for provider, env_var in ep._API_KEY_ENVS.items():
        monkeypatch.delenv(env_var, raising=False)
    for provider, key in provider_keys.items():
        monkeypatch.setenv(ep._API_KEY_ENVS[provider], key)


def test_unset_allowlist_is_every_provider_no_change(monkeypatch):
    monkeypatch.delenv("ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT", raising=False)
    assert ep.allowed_providers_for_customer_content() is None
    assert ep.is_provider_allowed_for_customer_content("anthropic") is True
    assert ep.is_provider_allowed_for_customer_content("groq") is True

    _set_keys(monkeypatch, anthropic="sk-a", groq="gsk-g")
    names = [p for p, _, _ in ep.get_enterprise_providers()]
    assert set(names) == {"anthropic", "groq"}


def test_set_allowlist_filters_the_cascade(monkeypatch):
    monkeypatch.setenv("ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT", "anthropic, gemini")
    _set_keys(monkeypatch, anthropic="sk-a", groq="gsk-g", gemini="goog-g")
    names = [p for p, _, _ in ep.get_enterprise_providers()]
    assert "groq" not in names
    assert set(names) == {"anthropic", "gemini"}
    assert ep.is_provider_allowed_for_customer_content("groq") is False
    assert ep.is_provider_allowed_for_customer_content("anthropic") is True


def test_set_allowlist_filters_video_cascade_too(monkeypatch):
    monkeypatch.setenv("ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT", "gemini")
    _set_keys(monkeypatch, anthropic="sk-a", gemini="goog-g")
    names = [p for p, _, _ in ep.get_enterprise_providers(video=True)]
    assert names == ["gemini"]


def test_explicit_provider_selection_is_refused_when_disallowed(monkeypatch):
    import app as _app
    import asyncio
    from fastapi import HTTPException

    monkeypatch.setenv("ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT", "anthropic")
    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(_app._resolve_api_key("", "groq", 1))
    assert exc_info.value.status_code == 422


def test_explicit_allowed_provider_still_resolves(monkeypatch):
    import app as _app
    import asyncio
    monkeypatch.setenv("ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT", "anthropic")
    key = asyncio.run(_app._resolve_api_key("sk-explicit-key", "anthropic", 1))
    assert key == "sk-explicit-key"


def test_debate_build_engine_skips_disallowed_secondary_provider(monkeypatch):
    from core import debate_engine as de
    monkeypatch.setenv("ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT", "anthropic")
    monkeypatch.setenv("DEBATE_PROVIDERS", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-g")
    monkeypatch.setenv("DEBATE_SAME_PROVIDER_FALLBACK", "true")
    engine = de._build_engine("anthropic", "claude-sonnet-4-6", 4000, "generic")
    assert engine is not None
    assert engine.mode == "same_provider_roles"  # groq was skipped — not enough cross-provider participants
    assert all(p.provider == "anthropic" for p in engine._participants)


def test_debate_build_engine_refuses_disallowed_primary(monkeypatch):
    from core import debate_engine as de
    monkeypatch.setenv("ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT", "anthropic")
    engine = de._build_engine("groq", "some-model", 4000, "generic")
    assert engine is None


def test_debate_build_engine_allows_two_approved_providers(monkeypatch):
    from core import debate_engine as de
    monkeypatch.setenv("ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT", "anthropic,groq")
    monkeypatch.setenv("DEBATE_PROVIDERS", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-g")
    engine = de._build_engine("anthropic", "claude-sonnet-4-6", 4000, "generic")
    assert engine is not None
    assert engine.mode == "cross_provider"
    assert {p.provider for p in engine._participants} == {"anthropic", "groq"}


def test_model_router_skips_disallowed_provider(monkeypatch):
    monkeypatch.setenv("ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT", "anthropic")
    from core.model_router.router import ModelRouter
    from core.model_router.task_types import TaskType
    router = ModelRouter()
    config = router.route(
        task_type=TaskType.TEST_GENERATION,
        available_providers={"openai": "sk-openai", "anthropic": "sk-ant"},
    )
    assert config is not None
    assert config["provider"] == "anthropic"


def test_copilot_query_engine_resolve_provider_respects_allowlist(monkeypatch):
    from core.copilot.rag import query_engine as qe
    monkeypatch.setenv("ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT", "anthropic")
    for env_var in qe._KEY_MAP.values():
        monkeypatch.delenv(env_var, raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "gsk-g")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-a")
    provider, model = qe._resolve_provider("groq", "")
    assert provider == "anthropic"  # groq has a key but isn't approved


def test_copilot_query_engine_raises_when_nothing_approved_has_a_key(monkeypatch):
    from core.copilot.rag import query_engine as qe
    monkeypatch.setenv("ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT", "anthropic")
    for env_var in qe._KEY_MAP.values():
        monkeypatch.delenv(env_var, raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "gsk-g")
    with pytest.raises(ValueError):
        qe._resolve_provider("groq", "")


# ── admin-configured platform keys reach the cascade too (2026-11-24) ───────
# Before this, a key a super_admin set via POST /api/admin/platform-keys was
# invisible to get_enterprise_providers() — only an explicit single-provider
# pick (app.py::_resolve_api_key) ever saw it. PRIV-003/004 decision: a
# provider is "allowed for customer content" the moment an admin configures a
# key for it — no separate curated allow-list is required.


def test_platform_configured_key_reaches_the_cascade_with_no_env_var_set(monkeypatch):
    _set_keys(monkeypatch)  # every provider env var cleared, none set
    assert [p for p, _, _ in ep.get_enterprise_providers()] == []
    ep.set_platform_key_cache_entry("anthropic", "sk-admin-set")
    names_and_keys = [(p, k) for p, k, _ in ep.get_enterprise_providers()]
    assert names_and_keys == [("anthropic", "sk-admin-set")]


def test_platform_key_takes_precedence_over_the_env_var(monkeypatch):
    _set_keys(monkeypatch, anthropic="sk-env")
    ep.set_platform_key_cache_entry("anthropic", "sk-admin-set")
    key = dict((p, k) for p, k, _ in ep.get_enterprise_providers())["anthropic"]
    assert key == "sk-admin-set"


def test_clearing_a_platform_key_falls_back_to_the_env_var(monkeypatch):
    _set_keys(monkeypatch, anthropic="sk-env")
    ep.set_platform_key_cache_entry("anthropic", "sk-admin-set")
    ep.clear_platform_key_cache_entry("anthropic")
    key = dict((p, k) for p, k, _ in ep.get_enterprise_providers())["anthropic"]
    assert key == "sk-env"


def test_platform_key_is_still_filtered_by_an_explicit_allowlist(monkeypatch):
    monkeypatch.setenv("ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT", "gemini")
    _set_keys(monkeypatch)
    ep.set_platform_key_cache_entry("anthropic", "sk-admin-set")
    assert [p for p, _, _ in ep.get_enterprise_providers()] == []


def test_set_platform_keys_cache_replaces_the_whole_cache(monkeypatch):
    _set_keys(monkeypatch)
    ep.set_platform_key_cache_entry("anthropic", "sk-old")
    ep.set_platform_keys_cache({"groq": "gsk-new"})
    names_and_keys = dict((p, k) for p, k, _ in ep.get_enterprise_providers())
    assert names_and_keys == {"groq": "gsk-new"}
