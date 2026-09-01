"""
Wave 3 Packet 1A (ADR-076) — profile-aware core/test_generator.py::_nav_resolver_enabled()
gating tests. Pure function tests, no DB/filesystem isolation needed beyond
monkeypatching the module registry cache and settings.
"""
import pytest

import core.settings as _settings_module
import core.test_generator as _tg


@pytest.fixture(autouse=True)
def _reset_registry_cache(monkeypatch):
    """_nav_resolver_enabled caches the parsed registry JSON at module level
    — reset it per test so monkeypatched registry content is always fresh."""
    monkeypatch.setattr(_tg, "_MODULE_REGISTRY_CACHE", None)
    yield
    monkeypatch.setattr(_tg, "_MODULE_REGISTRY_CACHE", None)


def _set_registry(monkeypatch, modules: dict):
    monkeypatch.setattr(_tg, "_MODULE_REGISTRY_CACHE", {"modules": modules})


def test_explicit_classic_profile_skips_resolver_even_with_global_flag_on(monkeypatch):
    monkeypatch.setattr(_settings_module.settings, "enable_nav_resolver", True)
    assert _tg._nav_resolver_enabled(module="Anything", ui_profile="classic_non_redwood") is False


def test_explicit_redwood_profile_overrides_classic_module_default(monkeypatch):
    monkeypatch.setattr(_settings_module.settings, "enable_nav_resolver", True)
    _set_registry(monkeypatch, {"Transportation Management": {"default_ui_profile": "classic_non_redwood"}})
    assert _tg._nav_resolver_enabled(module="Transportation Management", ui_profile="redwood") is True


def test_missing_explicit_profile_falls_back_to_module_default(monkeypatch):
    monkeypatch.setattr(_settings_module.settings, "enable_nav_resolver", True)
    _set_registry(monkeypatch, {"Transportation Management": {"default_ui_profile": "classic_non_redwood"}})
    assert _tg._nav_resolver_enabled(module="Transportation Management") is False


def test_unrelated_module_preserves_existing_global_behavior(monkeypatch):
    _set_registry(monkeypatch, {"Transportation Management": {"default_ui_profile": "classic_non_redwood"}})
    monkeypatch.setattr(_settings_module.settings, "enable_nav_resolver", True)
    assert _tg._nav_resolver_enabled(module="Order Management") is True
    monkeypatch.setattr(_settings_module.settings, "enable_nav_resolver", False)
    assert _tg._nav_resolver_enabled(module="Order Management") is False


def test_no_module_and_no_profile_behaves_like_pre_packet_1a(monkeypatch):
    monkeypatch.setattr(_settings_module.settings, "enable_nav_resolver", True)
    assert _tg._nav_resolver_enabled() is True
    monkeypatch.setattr(_settings_module.settings, "enable_nav_resolver", False)
    assert _tg._nav_resolver_enabled() is False


def test_both_call_sites_behave_identically(monkeypatch):
    """core/test_generator.py has exactly two _nav_resolver_enabled() call
    sites (regular + debate-mode chunk generation) — both must pass
    module=detected_module identically. Source-level check rather than a
    full generation run (which needs a live LLM provider)."""
    import inspect
    src = inspect.getsource(_tg)
    call_sites = [line for line in src.splitlines() if "_nav_resolver_enabled(" in line and "def " not in line]
    assert len(call_sites) == 2, f"expected exactly 2 call sites, found {len(call_sites)}: {call_sites}"
    for line in call_sites:
        assert "module=detected_module" in line, f"call site missing module=detected_module: {line}"


def test_module_default_ui_profile_reads_real_registry_for_transportation_management():
    """End-to-end sanity against the real data/oracle_module_registry.json
    (read-only) — confirms the field this packet added is actually present
    and resolves correctly with no monkeypatching."""
    import core.test_generator as _tg_fresh
    _tg_fresh._MODULE_REGISTRY_CACHE = None
    assert _tg_fresh._module_default_ui_profile("Transportation Management") == "classic_non_redwood"
    assert _tg_fresh._module_default_ui_profile("Order Management") is None
