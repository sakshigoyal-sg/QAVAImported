"""
Wave 3 Packet 1A (ADR-076) — retrieval-choke-point gating tests:
search_test_cases_sync / get_full_tc_by_name_sync / find_tests_by_feature_tags_sync,
plus core/kb_quarantine_inspection.py. Isolated temp-DB fixtures only.
"""
import json

import pytest

import core.database as _database
import core.settings as _settings_module
import core.knowledge_base as _kb_module
import core.kb_eligibility as _elig
from core.database import (
    index_test_cases_sync, search_test_cases_sync, get_full_tc_by_name_sync,
    find_tests_by_feature_tags_sync,
)
from core.kb_quarantine_inspection import list_quarantined_test_cases


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_kb_eligibility_retrieval_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    tg_dir = tmp_path / "kb" / "test_generation"
    tg_dir.mkdir(parents=True)
    monkeypatch.setattr(_kb_module, "SUBDIR_TG", tg_dir)
    monkeypatch.setattr(_kb_module, "SUBDIR_IA", tmp_path / "kb" / "impact_analysis")
    monkeypatch.setattr(_kb_module, "SUBDIR_VA", tmp_path / "kb" / "video_analysis")
    monkeypatch.setattr(_kb_module, "SUBDIR_TR", tmp_path / "kb" / "training")
    monkeypatch.setattr(_elig, "OVERRIDES_FILE", tmp_path / "overrides.json")
    _database.init_kb_index()
    yield {"tg_dir": tg_dir}


def _index(kb_id, module, tc_name, feature_tags=None):
    index_test_cases_sync(
        kb_id, module, "AUTO", "Proc",
        [{
            "tc_name": tc_name, "test_type": "Positive", "feature_tags": feature_tags or [],
            "steps": [
                {"action": "Navigate to the relevant work area screen.",
                 "expected_result": "Work area loads correctly as expected."},
                {"action": "Enter required test data values into the form.",
                 "expected_result": "Data is accepted without any validation errors."},
            ],
            "expected_result": "The final expected business outcome occurs exactly as specified here.",
        }],
        "",
    )


def _make_one_eligible_one_quarantined(tg_dir, module="Transportation Management"):
    kb_eligible = "ret-eligible-1"
    kb_quarantined = "ret-quarantined-1"
    (tg_dir / f"kb_{kb_eligible[:8]}_T_AUTO.json").write_text(
        json.dumps({"kb_id": kb_eligible, "verified_by_human": True, "review_status": "approved"})
    )
    _index(kb_eligible, module, "Create Sales Order Eligible", feature_tags=["feat-1"])
    _index(kb_quarantined, module, "Create Sales Order Quarantined", feature_tags=["feat-1"])
    _elig.sync_eligibility_for_kb_entry(kb_eligible)
    _elig.sync_eligibility_for_kb_entry(kb_quarantined)
    return kb_eligible, kb_quarantined


def test_enforcement_off_returns_everything(_isolated_env, monkeypatch):
    monkeypatch.setattr(_settings_module.settings, "enforce_kb_eligibility", False)
    monkeypatch.setattr(_settings_module.settings, "kb_eligibility_enforced_modules", [])
    _make_one_eligible_one_quarantined(_isolated_env["tg_dir"])
    results = search_test_cases_sync("Create Sales Order", module="Transportation Management")
    names = {r["tc_name"] for r in results}
    assert "Create Sales Order Eligible" in names
    assert "Create Sales Order Quarantined" in names  # unfiltered — Stage A, inert


def test_search_test_cases_sync_excludes_quarantined_when_enforced(_isolated_env, monkeypatch):
    monkeypatch.setattr(_settings_module.settings, "enforce_kb_eligibility", True)
    _make_one_eligible_one_quarantined(_isolated_env["tg_dir"])
    results = search_test_cases_sync("Create Sales Order", module="Transportation Management")
    names = {r["tc_name"] for r in results}
    assert "Create Sales Order Eligible" in names
    assert "Create Sales Order Quarantined" not in names


def test_search_test_cases_sync_module_widen_fallback_still_excludes_quarantined(_isolated_env, monkeypatch):
    """The <5-rows widen-to-all-modules fallback must also respect the
    eligibility filter — otherwise it could reintroduce quarantined content."""
    monkeypatch.setattr(_settings_module.settings, "enforce_kb_eligibility", True)
    kb_eligible, kb_quarantined = _make_one_eligible_one_quarantined(
        _isolated_env["tg_dir"], module="Some Rare Module"
    )
    # Only 2 rows total in this module (<5) -> triggers the widen fallback.
    results = search_test_cases_sync("Create Sales Order", module="Some Rare Module")
    names = {r["tc_name"] for r in results}
    assert "Create Sales Order Quarantined" not in names


def test_get_full_tc_by_name_sync_returns_none_for_quarantined_when_enforced(_isolated_env, monkeypatch):
    monkeypatch.setattr(_settings_module.settings, "enforce_kb_eligibility", True)
    _make_one_eligible_one_quarantined(_isolated_env["tg_dir"])
    eligible_row = get_full_tc_by_name_sync("Create Sales Order Eligible", module="Transportation Management")
    quarantined_row = get_full_tc_by_name_sync("Create Sales Order Quarantined", module="Transportation Management")
    assert eligible_row is not None
    assert quarantined_row is None  # same as "not indexed" to every caller's `if full:` check


def test_find_tests_by_feature_tags_sync_excludes_quarantined_when_enforced(_isolated_env, monkeypatch):
    monkeypatch.setattr(_settings_module.settings, "enforce_kb_eligibility", True)
    _make_one_eligible_one_quarantined(_isolated_env["tg_dir"])
    results = find_tests_by_feature_tags_sync("Transportation Management", ["feat-1"])
    names = {r["tc_name"] for r in results}
    assert "Create Sales Order Eligible" in names
    assert "Create Sales Order Quarantined" not in names


def test_quarantined_row_never_consumes_a_limit_slot(_isolated_env, monkeypatch):
    """Regression for the specific 'quarantine displaces an eligible result'
    failure mode — filtering happens in SQL before LIMIT, not after."""
    monkeypatch.setattr(_settings_module.settings, "enforce_kb_eligibility", True)
    tg_dir = _isolated_env["tg_dir"]
    for i in range(3):
        kb_id = f"limit-quarantined-{i}"
        _index(kb_id, "Transportation Management", f"Quarantined Order TC {i}")
        # no backing entry -> QUARANTINED via sync
        _elig.sync_eligibility_for_kb_entry(kb_id)
    kb_eligible = "limit-eligible-1"
    (tg_dir / f"kb_{kb_eligible[:8]}_T_AUTO.json").write_text(
        json.dumps({"kb_id": kb_eligible, "verified_by_human": True, "review_status": "approved"})
    )
    _index(kb_eligible, "Transportation Management", "Eligible Order TC")
    _elig.sync_eligibility_for_kb_entry(kb_eligible)

    results = search_test_cases_sync("Order TC", module="Transportation Management", limit=10)
    names = {r["tc_name"] for r in results}
    assert "Eligible Order TC" in names
    assert all("Quarantined" not in n for n in names)


# ── Dedicated quarantine inspection ──────────────────────────────────────

def test_quarantine_inspection_includes_pending_and_quarantined_and_null(_isolated_env):
    tg_dir = _isolated_env["tg_dir"]
    kb_eligible, kb_quarantined = _make_one_eligible_one_quarantined(tg_dir)
    kb_pending = "insp-pending-1"
    _index(kb_pending, "Transportation Management", "Never Synced TC")  # stays PENDING_REVIEW

    result = list_quarantined_test_cases(module="Transportation Management", page=1, page_size=25)
    names = {i["tc_name"] for i in result["items"]}
    assert "Create Sales Order Quarantined" in names
    assert "Never Synced TC" in names  # PENDING_REVIEW surfaced for governance visibility
    assert "Create Sales Order Eligible" not in names  # ELIGIBLE never appears here


def test_quarantine_inspection_pagination_and_bound(_isolated_env):
    tg_dir = _isolated_env["tg_dir"]
    for i in range(5):
        _index(f"pg-{i}", "Pagination Module", f"Pending TC {i}")
    page1 = list_quarantined_test_cases(module="Pagination Module", page=1, page_size=2)
    assert len(page1["items"]) == 2
    assert page1["total"] == 5
    assert page1["has_more"] is True
    # Max page_size clamp
    big = list_quarantined_test_cases(module="Pagination Module", page=1, page_size=99999)
    assert big["page_size"] <= 100


def test_quarantine_inspection_no_include_quarantined_param_on_production_functions():
    """Contract test: production retrieval functions never accept an
    include_quarantined-style parameter — quarantine visibility only ever
    comes through the dedicated inspection module."""
    import inspect
    for fn in (search_test_cases_sync, get_full_tc_by_name_sync, find_tests_by_feature_tags_sync):
        params = inspect.signature(fn).parameters
        assert not any("quarantine" in p.lower() for p in params)
