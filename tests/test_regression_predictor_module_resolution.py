"""Regression prediction for findings labelled by feature rather than module.

An impact analysis names findings like "Goods Return Assistant AI Agent"
with a navigation path "Navigator > Inventory Management > Goods Return".
The predictor resolves the governed Oracle module from that path (exact
registry names and aliases only), finds the project's test cases for it by
edge or by their `module` property, and spreads the candidate list across
findings instead of letting one finding fill it.
"""
import pytest

import core.database as _database
import core.settings as _settings
from core.database import init_db

pytestmark = pytest.mark.anyio


@pytest.fixture
async def kg(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "test_regression_predictor_module_resolution.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await init_db()
    from core.knowledge_graph import KnowledgeGraph
    return KnowledgeGraph()


def _finding(name, nav, severity="High", text="", label=""):
    return {"module_name": name, "navigation_path": nav, "severity": severity,
            "impact_description": text, "key_changes": [],
            "evidence": {"release_feature_label": label}}


def _ids(report):
    return {c["tc_entity_id"] for c in report["candidate_tests"]}


def test_hints_come_from_navigation_path_and_feature_label():
    from core.regression_predictor import RegressionPredictor as RP
    assert RP._canonical_module_hints(_finding("Goods Return Assistant AI Agent",
                                               "Navigator > Inventory Management > Goods Return")) == [
        ("Inventory Management", "navigation path")]
    assert ("Accounts Payable", "navigation path") in RP._canonical_module_hints(
        _finding("Financials - Payables Agent", "Navigator > Payables > Payables Agent"))
    assert RP._canonical_module_hints(_finding("Payments Agent", "", label="Cash Management")) == [
        ("Cash Management", "release feature")]


def test_pillar_names_and_unknown_text_never_resolve():
    from core.regression_predictor import RegressionPredictor as RP
    assert RP._canonical_module_hints(_finding("Projects - Change Order Initiation Assistant",
                                               "Navigator > Projects > Change Order Initiation Assistant")) == []
    # A substring hit ("Service" inside this name) must not count.
    assert RP._canonical_module_hints(_finding("Message Converter Service for Outbound Flows",
                                               "Navigator > Setup and Maintenance > Manage Message Converter Service")) == []


async def test_property_linked_test_cases_are_found(kg):
    from core.knowledge_graph.entity_types import EntityType
    from core.regression_predictor import RegressionPredictor
    kg.add_entity(EntityType.MODULE, "Inventory Management")
    tc = kg.add_entity(EntityType.TEST_CASE, "Create Goods Return Request", project_id="proj-A",
                       props={"module": "Inventory Management"})
    report = RegressionPredictor().predict({"impacted_modules": [
        _finding("Goods Return Assistant AI Agent", "Navigator > Inventory Management > Goods Return",
                 text="goods return request automation")]}, project_id="proj-A")
    assert _ids(report) == {tc}
    cand = report["candidate_tests"][0]
    assert cand["module"] == "Goods Return Assistant AI Agent"
    assert cand["matched_module"] == "Inventory Management"
    assert "navigation path" in cand["reason"]
    assert report["modules_with_candidate_tests_count"] == 1


async def test_another_projects_property_linked_tests_stay_out(kg):
    from core.knowledge_graph.entity_types import EntityType
    from core.regression_predictor import RegressionPredictor
    kg.add_entity(EntityType.MODULE, "Inventory Management")
    mine = kg.add_entity(EntityType.TEST_CASE, "Create Goods Return", project_id="proj-A", props={"module": "Inventory Management"})
    theirs = kg.add_entity(EntityType.TEST_CASE, "Create Goods Return B", project_id="proj-B", props={"module": "Inventory Management"})
    report = RegressionPredictor().predict({"impacted_modules": [
        _finding("Goods Return Assistant AI Agent", "Navigator > Inventory Management > Goods Return")]}, project_id="proj-A")
    ids = _ids(report) | {c["tc_entity_id"] for c in report["lower_priority"]}
    assert mine in ids and theirs not in ids


async def test_candidates_are_shared_across_findings(kg):
    from core.knowledge_graph.entity_types import EntityType
    from core.regression_predictor import RegressionPredictor
    kg.add_entity(EntityType.MODULE, "Inventory Management")
    kg.add_entity(EntityType.MODULE, "Accounts Payable")
    for i in range(30):
        kg.add_entity(EntityType.TEST_CASE, f"Inventory Task {i}", project_id="proj-A", props={"module": "Inventory Management"})
    for i in range(30):
        kg.add_entity(EntityType.TEST_CASE, f"Invoice Task {i}", project_id="proj-A", props={"module": "Accounts Payable"})
    report = RegressionPredictor().predict({"impacted_modules": [
        _finding("Inventory Reservation Assistant AI Agent", "Navigator > Inventory Management > Inventory Reservation"),
        _finding("Goods Return Assistant AI Agent", "Navigator > Inventory Management > Goods Return"),
        _finding("Financials - Payables Agent", "Navigator > Payables > Payables Agent"),
    ]}, project_id="proj-A", top_n=12)
    by_finding = {}
    for c in report["candidate_tests"]:
        by_finding[c["module"]] = by_finding.get(c["module"], 0) + 1
    assert sum(by_finding.values()) == 12
    assert len(_ids(report)) == 12, "a test is picked at most once"
    assert set(by_finding.values()) == {4}
    assert report["modules_with_candidate_tests_count"] == 3
