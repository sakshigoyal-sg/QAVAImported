"""
Wave 3 Packet 1A operationalization — module-scoped enforcement
(KB_ELIGIBILITY_ENFORCED_MODULES). Isolated temp-DB + temp-KB-directory
fixtures only; never touches the real data/portal.db or knowledge_base/.

Covers:
  - Transportation Management filtering active when listed.
  - The 174-quarantined-style content cannot surface through any of the 3
    retrieval choke points when TM is enforced.
  - An unready enforced module fails closed (readiness gate + retrieval).
  - Unlisted modules retain current (unfiltered) behavior.
  - Global enforcement still requires full repository readiness.
  - Canonical module matching (casing/alias-safe).
  - Flow Builder (generate_flow_steps_from_kb), Scenario-to-Flow
    (retrieve_for_action), generation reuse (find_match_for_requirement),
    and release-impact lookup (find_tests_by_feature_tags_sync) all respect
    module-scoped enforcement.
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


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_kb_eligibility_module_scope_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    tg_dir = tmp_path / "kb" / "test_generation"
    tg_dir.mkdir(parents=True)
    monkeypatch.setattr(_kb_module, "SUBDIR_TG", tg_dir)
    monkeypatch.setattr(_kb_module, "SUBDIR_IA", tmp_path / "kb" / "impact_analysis")
    monkeypatch.setattr(_kb_module, "SUBDIR_VA", tmp_path / "kb" / "video_analysis")
    monkeypatch.setattr(_kb_module, "SUBDIR_TR", tmp_path / "kb" / "training")
    monkeypatch.setattr(_elig, "OVERRIDES_FILE", tmp_path / "overrides.json")
    monkeypatch.setattr(_settings_module.settings, "enforce_kb_eligibility", False)
    monkeypatch.setattr(_settings_module.settings, "kb_eligibility_enforced_modules", [])
    monkeypatch.setattr(_elig, "_MODULE_REGISTRY_CACHE", None)
    _database.init_kb_index()
    yield {"tg_dir": tg_dir}


def _enforce(monkeypatch, *modules):
    monkeypatch.setattr(_settings_module.settings, "kb_eligibility_enforced_modules", list(modules))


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


def _seed_tm(tg_dir):
    """1 eligible + 1 quarantined row in Transportation Management, plus
    1 eligible row in an unlisted module (Order Management)."""
    kb_eligible = "tm-eligible-1"
    (tg_dir / f"kb_{kb_eligible[:8]}_T_AUTO.json").write_text(
        json.dumps({"kb_id": kb_eligible, "verified_by_human": True, "review_status": "approved"})
    )
    _index(kb_eligible, "Transportation Management", "Create Sales Order Eligible TM", feature_tags=["feat-x"])
    _index("tm-quarantined-1", "Transportation Management", "Create Sales Order Quarantined TM", feature_tags=["feat-x"])
    _elig.sync_eligibility_for_kb_entry(kb_eligible)
    _elig.sync_eligibility_for_kb_entry("tm-quarantined-1")

    kb_om_eligible = "om-eligible-1"
    _index(kb_om_eligible, "Order Management", "Order Management Legacy TC")  # no backing entry -> PENDING_REVIEW


# ── Core module-scoped filtering ─────────────────────────────────────────

def test_tm_filtering_active_when_listed(monkeypatch, _isolated_env):
    _enforce(monkeypatch, "Transportation Management")
    _seed_tm(_isolated_env["tg_dir"])
    results = search_test_cases_sync("Create Sales Order", module="Transportation Management")
    names = {r["tc_name"] for r in results}
    assert "Create Sales Order Eligible TM" in names
    assert "Create Sales Order Quarantined TM" not in names


def test_all_three_choke_points_hide_quarantined_tm_when_enforced(monkeypatch, _isolated_env):
    _enforce(monkeypatch, "Transportation Management")
    _seed_tm(_isolated_env["tg_dir"])

    kw = search_test_cases_sync("Create Sales Order", module="Transportation Management")
    assert "Create Sales Order Quarantined TM" not in {r["tc_name"] for r in kw}

    resolved = get_full_tc_by_name_sync("Create Sales Order Quarantined TM", module="Transportation Management")
    assert resolved is None

    tagged = find_tests_by_feature_tags_sync("Transportation Management", ["feat-x"])
    assert "Create Sales Order Quarantined TM" not in {r["tc_name"] for r in tagged}
    assert "Create Sales Order Eligible TM" in {r["tc_name"] for r in tagged}


def test_unlisted_module_retains_current_unfiltered_behavior(monkeypatch, _isolated_env):
    """Order Management is NOT in the enforced list — its PENDING_REVIEW
    row must still be retrievable exactly as before this feature existed."""
    _enforce(monkeypatch, "Transportation Management")
    _seed_tm(_isolated_env["tg_dir"])
    results = search_test_cases_sync("Order Management Legacy", module="Order Management")
    names = {r["tc_name"] for r in results}
    assert "Order Management Legacy TC" in names


def test_no_module_filter_query_respects_enforced_module_per_row(monkeypatch, _isolated_env):
    """A cross-module / no-module-filter query (e.g. the <5-rows widen
    fallback, or a feature-tag lookup with no module) must still hide
    Transportation Management's quarantined row while leaving the
    unrelated module's row visible — proves the filter is per-row, not
    tied to the query's own module argument."""
    _enforce(monkeypatch, "Transportation Management")
    _seed_tm(_isolated_env["tg_dir"])
    tagged = find_tests_by_feature_tags_sync("", ["feat-x"])  # no module scope
    names = {r["tc_name"] for r in tagged}
    assert "Create Sales Order Eligible TM" in names
    assert "Create Sales Order Quarantined TM" not in names


# ── Unready enforced module fails closed ─────────────────────────────────

def test_unready_enforced_module_readiness_check_reports_not_ready(monkeypatch, _isolated_env):
    _enforce(monkeypatch, "Transportation Management")
    _index("tm-never-synced", "Transportation Management", "Never Synced TC")  # stays PENDING_REVIEW
    r = _elig.check_module_eligibility_readiness("Transportation Management")
    assert r["ready"] is False
    assert r["pending_review_count"] >= 1


def test_unready_enforced_module_still_hides_pending_rows_at_retrieval(monkeypatch, _isolated_env):
    """Even before backfill completes (module not yet 'ready'), retrieval
    for an enforced module must never return a PENDING_REVIEW row — the
    SQL predicate is fail-closed by construction regardless of readiness."""
    _enforce(monkeypatch, "Transportation Management")
    _index("tm-never-synced", "Transportation Management", "Never Synced Pending TC")
    results = search_test_cases_sync("Never Synced Pending", module="Transportation Management")
    assert results == []  # PENDING_REVIEW row never surfaces, even though nobody explicitly quarantined it


def test_readiness_gate_blocks_enabling_unready_module(monkeypatch, _isolated_env):
    """Mirrors app.py's lifespan() startup gate logic directly (without
    booting the whole app) — an unready module must be refused."""
    _enforce(monkeypatch, "Transportation Management")
    _index("tm-never-synced", "Transportation Management", "Never Synced TC")
    canonical = _elig.get_enforced_modules()
    not_ready = [m for m in canonical if not _elig.check_module_eligibility_readiness(m)["ready"]]
    assert "Transportation Management" in not_ready


def test_readiness_gate_allows_enabling_ready_module(monkeypatch, _isolated_env):
    _enforce(monkeypatch, "Transportation Management")
    _seed_tm(_isolated_env["tg_dir"])  # both TM rows get synced by _seed_tm
    canonical = _elig.get_enforced_modules()
    not_ready = [m for m in canonical if not _elig.check_module_eligibility_readiness(m)["ready"]]
    assert not_ready == []


# ── Global enforcement still requires full repository readiness ─────────

def test_global_enforcement_ignores_module_scoped_list_and_requires_full_readiness(monkeypatch, _isolated_env):
    """When the global flag is on, module-scoped list is irrelevant — every
    module must be ELIGIBLE, and an unrelated module's PENDING_REVIEW row
    (which module-scoped enforcement would have left untouched) is also
    hidden."""
    monkeypatch.setattr(_settings_module.settings, "enforce_kb_eligibility", True)
    _enforce(monkeypatch, "Transportation Management")  # irrelevant once global is on
    _seed_tm(_isolated_env["tg_dir"])
    results = search_test_cases_sync("Order Management Legacy", module="Order Management")
    names = {r["tc_name"] for r in results}
    # The unreviewed "Order Management Legacy TC" (PENDING_REVIEW, never
    # synced) must never appear once global enforcement is on — unlike
    # module-scoped mode, which would have left it untouched since Order
    # Management isn't in the enforced list.
    assert "Order Management Legacy TC" not in names
    readiness = _elig.check_eligibility_readiness()
    assert readiness["ready"] is False
    assert "Order Management" in readiness["pending_by_module"]


# ── Canonical module matching (casing/alias safety) ──────────────────────

def test_module_matching_is_case_insensitive(monkeypatch, _isolated_env):
    _enforce(monkeypatch, "transportation management")  # lowercase, as an operator might type it
    _seed_tm(_isolated_env["tg_dir"])
    results = search_test_cases_sync("Create Sales Order", module="Transportation Management")
    names = {r["tc_name"] for r in results}
    assert "Create Sales Order Quarantined TM" not in names
    assert "Create Sales Order Eligible TM" in names


def test_resolve_canonical_module_handles_alias(monkeypatch, _isolated_env):
    reg = _elig._load_module_registry()
    alias_index = reg.get("alias_index", {})
    tm_alias = next((a for a, target in alias_index.items() if target == "Transportation Management"), None)
    assert tm_alias, "expected at least one known alias for Transportation Management in the real registry"
    assert _elig.resolve_canonical_module(tm_alias) == "Transportation Management"
    assert _elig.resolve_canonical_module(tm_alias.upper()) == "Transportation Management"


def test_unresolvable_module_name_matches_nothing_rather_than_wrong_module(monkeypatch, _isolated_env):
    """An operator typo must not silently match some other module —
    resolve_canonical_module never invents a mapping, so an unresolvable
    string is used verbatim (and typically matches zero rows)."""
    _enforce(monkeypatch, "Trnasportation Managment")  # typo
    _seed_tm(_isolated_env["tg_dir"])
    # The typo doesn't resolve to the real module, so TM's quarantined row
    # stays UNFILTERED (module-scoped enforcement of the misspelled name is
    # simply inert) — proves no accidental cross-module contamination.
    results = search_test_cases_sync("Create Sales Order", module="Transportation Management")
    names = {r["tc_name"] for r in results}
    assert "Create Sales Order Quarantined TM" in names  # NOT protected — typo means not enforced


# ── Flow Builder / Scenario-to-Flow / generation reuse / release-impact ──

def test_flow_builder_generate_from_kb_respects_module_scoped_enforcement(monkeypatch, _isolated_env):
    from core.flow_kb_draft import generate_flow_steps_from_kb
    _enforce(monkeypatch, "Transportation Management")
    tg_dir = _isolated_env["tg_dir"]
    # Only a quarantined TM row exists -> no eligible content to draft from.
    _index("tm-only-quarantined", "Transportation Management", "Create Sales Order Only Quarantined")
    _elig.sync_eligibility_for_kb_entry("tm-only-quarantined")
    result = generate_flow_steps_from_kb("Create Sales Order", module="Transportation Management")
    assert result is None  # 404-equivalent — no eligible KB test case to match


def test_scenario_retrieval_respects_module_scoped_enforcement(monkeypatch, _isolated_env):
    from core.scenario_retrieval import retrieve_for_action
    _enforce(monkeypatch, "Transportation Management")
    _index("tm-only-quarantined-2", "Transportation Management", "Create Sales Order Only Quarantined Two")
    _elig.sync_eligibility_for_kb_entry("tm-only-quarantined-2")
    action = {
        "action": "CREATE", "business_object": "sales order",
        "module": "Transportation Management", "original_text": "create sales order",
    }
    result = retrieve_for_action(action, project_id=1)
    assert result.get("outcome") == "GAP" or result.get("match") is None


def test_generation_reuse_decision_respects_module_scoped_enforcement(monkeypatch, _isolated_env):
    """core/knowledge_base.py::find_match_for_requirement funnels through
    the same gated get_full_tc_by_name_sync/search_test_cases_sync choke
    points — confirms via the underlying function it depends on rather
    than requiring a live AI client for the full method."""
    _enforce(monkeypatch, "Transportation Management")
    _index("tm-only-quarantined-3", "Transportation Management", "Create Sales Order Only Quarantined Three")
    _elig.sync_eligibility_for_kb_entry("tm-only-quarantined-3")
    assert get_full_tc_by_name_sync(
        "Create Sales Order Only Quarantined Three", module="Transportation Management"
    ) is None


def test_release_impact_lookup_respects_module_scoped_enforcement(monkeypatch, _isolated_env):
    _enforce(monkeypatch, "Transportation Management")
    _seed_tm(_isolated_env["tg_dir"])
    results = find_tests_by_feature_tags_sync("Transportation Management", ["feat-x"])
    names = {r["tc_name"] for r in results}
    assert "Create Sales Order Quarantined TM" not in names
    assert "Create Sales Order Eligible TM" in names
