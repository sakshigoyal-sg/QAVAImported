"""
Release knowledge layer (2026-10-04) — core/release_knowledge.py's four new
tables, the KG release-relationships producer, nav-path persistence, and
core/knowledge_service.py's structured-lookup wiring.

Isolated temp-DB pattern throughout — never touches the real data/portal.db,
same as tests/test_regression_suite_lineage.py's _isolated_env fixture.
"""
import time

import pytest

import core.database as _database
import core.release_knowledge as rk
import core.settings as _settings
from core.database import init_db

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_release_knowledge_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await init_db()
    yield


def _sample_feature_row(**overrides) -> dict:
    row = {
        "change_id": "26D-F99999", "oracle_feature_id": "99999",
        "feature_name": "Sample Agent for Testing", "pillar": "Enterprise Resource Planning",
        "module": "Sample Module", "product_area": "Financials",
        "oracle_impact_classification": "Small scale",
        "oracle_enablement_classification": "Opt In",
        "our_customer_impact": "MEDIUM", "testing_priority": "medium",
        "testing_coverage": "new_coverage", "security_kind": "none",
        "integration_change": "none", "redwood_ui_change_kind": "none",
        "ai_related": True, "agentic_ai": True, "generative_ai": False,
        "confidence": "HIGH", "source_files": "some/path.md",
        "oracle_reference": "https://docs.oracle.com/example",
    }
    row.update(overrides)
    return row


async def test_upsert_release_feature_round_trips_and_promotes_fields():
    row = _sample_feature_row()
    await rk.upsert_release_feature("26D", row, source="test")
    fetched = await rk.get_release_feature("26D", "26D-F99999")
    assert fetched is not None
    assert fetched["feature_name"] == "Sample Agent for Testing"
    assert fetched["ai_related"] == 1
    assert fetched["agentic_ai"] == 1
    assert fetched["generative_ai"] == 0
    # Full row preserved verbatim even though only a subset is promoted to columns
    import json
    assert json.loads(fetched["full_row_json"])["change_id"] == "26D-F99999"


async def test_upsert_release_feature_is_idempotent_not_duplicating():
    row = _sample_feature_row()
    await rk.upsert_release_feature("26D", row, source="test")
    await rk.upsert_release_feature("26D", dict(row, feature_name="Renamed"), source="test")
    count = await rk.count_release_features("26D")
    assert count == 1
    fetched = await rk.get_release_feature("26D", "26D-F99999")
    assert fetched["feature_name"] == "Renamed"  # upsert replaces, doesn't duplicate


async def test_list_release_features_filters_by_module():
    await rk.upsert_release_feature("26D", _sample_feature_row(), source="test")
    await rk.upsert_release_feature(
        "26D", _sample_feature_row(change_id="26D-F99998", module="Other Module"), source="test"
    )
    matches = await rk.list_release_features("26D", module="Sample Module")
    assert len(matches) == 1
    assert matches[0]["change_id"] == "26D-F99999"


async def test_search_release_features_keyword_fallback():
    await rk.upsert_release_feature("26D", _sample_feature_row(), source="test")
    hits = await rk.search_release_features("26D", "Sample Module")
    assert any(h["change_id"] == "26D-F99999" for h in hits)
    assert await rk.search_release_features("26D", "NoSuchThingAnywhere") == []


async def test_upsert_durable_pattern_idempotent_and_listable():
    await rk.upsert_durable_pattern(
        category="testing_knowledge", name="redwood_risk_pattern",
        description="Redwood UI changes split into a stable risk taxonomy.",
        evidence_example="26D: ...", durable=True, derived_from="[]",
    )
    await rk.upsert_durable_pattern(
        category="testing_knowledge", name="redwood_risk_pattern",
        description="Updated description.", evidence_example="26D: ...",
        durable=True, derived_from="[]",
    )
    patterns = await rk.list_durable_patterns(category="testing_knowledge")
    assert len(patterns) == 1
    assert patterns[0]["description"] == "Updated description."


async def test_find_durable_patterns_by_keyword_splits_multiword_query():
    await rk.upsert_durable_pattern(
        category="testing_knowledge", name="redwood_risk_pattern",
        description="Redwood UI automation risk taxonomy for release testing.",
        evidence_example="", durable=True, derived_from="[]",
    )
    hits = await rk.find_durable_patterns_by_keyword("redwood agentic ai platform testing")
    assert any(p["name"] == "redwood_risk_pattern" for p in hits)
    assert await rk.find_durable_patterns_by_keyword("completely unrelated term xyz") == []


async def test_upsert_navigation_path_merges_and_never_downgrades_confidence():
    await rk.upsert_navigation_path(
        module="Payables", work_area="Invoices", task="Manage Invoices", page="Create Invoice",
        action="CREATE", redwood_equivalent="Navigator > Payables > Invoices",
        source_url="https://docs.oracle.com/a", confidence="HIGH", release_introduced="26D",
    )
    result = await rk.upsert_navigation_path(
        module="Payables", work_area="Invoices", task="Manage Invoices", page="Create Invoice",
        action="CREATE", redwood_equivalent="Navigator > Payables > Invoices > v2",
        source_url="https://docs.oracle.com/b", confidence="MEDIUM", release_introduced="26D",
    )
    assert result["observation_count"] == 2
    assert result["confidence"] == "HIGH"  # never downgraded by a later, weaker observation

    paths = await rk.find_navigation_path(work_area="Invoices")
    assert len(paths) == 1
    assert paths[0]["observation_count"] == 2


async def test_find_navigation_path_requires_at_least_one_filter():
    assert await rk.find_navigation_path() == []


async def test_image_evidence_delete_and_reinsert_is_idempotent():
    rows = [
        {"change_id": "26D-F99999", "image_path": "", "inspected": True,
         "adds_detail": "1/1", "contradiction_found": False, "finding_text": "first pass"},
    ]
    await rk.insert_image_evidence_batch("26D", rows)
    await rk.delete_release_image_evidence("26D")
    await rk.insert_image_evidence_batch("26D", rows)
    stored = await rk.get_image_evidence_for_feature("26D", "26D-F99999")
    assert len(stored) == 1  # delete-then-reinsert, not an accumulating duplicate
    assert stored[0]["finding_text"] == "first pass"


# ─── KG producer ──────────────────────────────────────────────────────────────

async def test_release_relationships_producer_writes_governed_global_entities():
    from core.knowledge_graph.graph import KnowledgeGraph
    from core.knowledge_graph.relations import Relation
    from core.knowledge_graph.ingestion import submit_observations
    from core.knowledge_graph.producers import release_relationships

    features = [{
        "feature_id": "26D-F99999",
        "feature_name": "Sample Agent for Testing",
        "relationships": {
            "feature_to_module": {"pillar": "Financials", "product_area": "Financials",
                                    "module": "Sample Module"},
            "feature_to_business_process": ["Sample Business Process"],
            "feature_to_configuration": {"configuration_setup_required": True, "enablement": "Opt In"},
            "feature_to_security": {"security_related": False, "kind": "none"},
            "feature_to_integration": {"integration_related": True, "touches": ["rest_api"],
                                        "change_kind": "new"},
            "feature_to_workflow": {"workflow_approval_related": False},
            "feature_to_reporting": {"reporting_analytics_related": False, "kind": "none"},
            "feature_to_testing": {"testing_coverage": "new_coverage", "testing_priority": "medium",
                                     "test_types": ["functional"]},
            "feature_to_redwood": {"redwood_related": False, "oracle_tagged": False,
                                     "ui_change_kind": "none", "ui_automation_risk": "none"},
            "feature_to_ai_agent": {"ai_related": True, "agentic": True, "generative": False,
                                      "category": "test_agent"},
            "feature_to_related_feature": {"listed_in_multiple_areas": False, "product_areas_listed_in": []},
        },
        "provenance": {"source_files": ["some/path.md"], "oracle_reference": "https://docs.oracle.com/x",
                        "confidence": "HIGH"},
    }]

    batch = release_relationships.build_observation_batch("26D", features)
    kg = KnowledgeGraph()
    result = submit_observations(kg, batch)

    assert result.ok, result.errors
    assert result.entities_created >= 5  # change, release, module, process, integration, agent
    assert result.edges_written >= 5

    change = kg.get_entity("change_26D_26D-F99999")
    assert change is not None
    assert change["project_id"] == ""  # GOVERNED_GLOBAL, not project-scoped

    modules = kg.traverse("change_26D_26D-F99999", Relation.BELONGS_TO, "outgoing", 1)
    assert any(m["name"] == "Sample Module" for m in modules)

    processes = kg.traverse("change_26D_26D-F99999", Relation.RELATES_TO_PROCESS, "outgoing", 1)
    assert any(p["name"] == "Sample Business Process" for p in processes)

    agents = kg.traverse("change_26D_26D-F99999", Relation.USES, "outgoing", 1)
    assert any(a["name"] == "Sample Agent for Testing" for a in agents)


async def test_release_relationships_producer_reingest_merges_not_duplicates():
    from core.knowledge_graph.graph import KnowledgeGraph
    from core.knowledge_graph.ingestion import submit_observations
    from core.knowledge_graph.producers import release_relationships

    features = [{
        "feature_id": "26D-F99999", "feature_name": "Sample Agent for Testing",
        "relationships": {
            "feature_to_module": {"pillar": "Financials", "product_area": "Financials", "module": "Sample Module"},
            "feature_to_business_process": [], "feature_to_configuration": {},
            "feature_to_security": {}, "feature_to_integration": {"integration_related": False},
            "feature_to_workflow": {}, "feature_to_reporting": {}, "feature_to_testing": {},
            "feature_to_redwood": {}, "feature_to_ai_agent": {"agentic": False},
            "feature_to_related_feature": {},
        },
        "provenance": {"source_files": [], "oracle_reference": "", "confidence": "HIGH"},
    }]
    kg = KnowledgeGraph()
    batch1 = release_relationships.build_observation_batch("26D", features)
    r1 = submit_observations(kg, batch1)
    batch2 = release_relationships.build_observation_batch("26D", features)
    r2 = submit_observations(kg, batch2)

    assert r1.entities_created >= 1
    assert r2.entities_merged >= 1  # second ingest merges onto the same entities, doesn't duplicate


# ─── knowledge_service.py wiring ──────────────────────────────────────────────

async def test_get_context_surfaces_structured_release_features():
    await rk.upsert_release_feature("26D", _sample_feature_row(), source="test")

    from core.knowledge_service import get_context
    ctx = get_context(feature="test_generation", module="Sample Module",
                       query="Sample Agent for Testing", release="26D")
    assert any(f["change_id"] == "26D-F99999" for f in ctx.release_features)
    assert ctx.grounded


async def test_get_context_raw_module_takes_priority_over_canonical_mismatch():
    """Regression test for the tuning in scripts/run_release_knowledge_
    benchmark.py: a module name that doesn't resolve to any entity_registry.json
    canonical name must still hit via the raw-module exact match, not silently
    return nothing."""
    await rk.upsert_release_feature(
        "26D", _sample_feature_row(module="Totally Unmapped Doc Taxonomy Name"), source="test"
    )
    from core.knowledge_service import get_context
    ctx = get_context(feature="test_generation", module="Totally Unmapped Doc Taxonomy Name",
                       query="Sample Agent for Testing", release="26D")
    assert any(f["change_id"] == "26D-F99999" for f in ctx.release_features)


async def test_get_context_surfaces_durable_patterns():
    await rk.upsert_durable_pattern(
        category="testing_knowledge", name="redwood_risk_pattern",
        description="Redwood UI automation risk taxonomy for release testing.",
        evidence_example="", durable=True, derived_from="[]",
    )
    from core.knowledge_service import get_context
    ctx = get_context(feature="test_generation", module="X", query="redwood automation testing")
    assert any(p["name"] == "redwood_risk_pattern" for p in ctx.durable_patterns)


async def test_get_context_without_release_does_not_query_structured_table():
    from core.knowledge_service import get_context
    ctx = get_context(feature="test_generation", module="Sample Module", query="anything")
    assert ctx.release_features == []


# ─── _query_knowledge_graph module-resolution fix (live-DB 254-module collision) ──
# Reproduces the real bug found running scripts/ingest_release_knowledge.py against
# the live data/portal.db: with many real MODULE entities already in the graph from
# genuine project/test-case activity, the old `name_contains` + `limit=1` lookup
# could silently return an unrelated module. These tests build an analogous
# collision deliberately (several similarly-named MODULE entities) rather than
# depending on 254 real rows, so the scenario is reproducible and fast.

def _add_module(kg, name: str, governed_global: bool = True):
    from core.knowledge_graph.entity_types import EntityType
    return kg.add_entity(EntityType.MODULE, name, props={}, project_id="", governed_global=governed_global)


async def test_resolve_module_entity_ids_exact_raw_match_not_fooled_by_substring_collisions():
    """The exact scenario that silently broke before this fix: several real
    MODULE entities share a substring ("Payables"), and the OLD code's
    `name_contains="Payables"` + `limit=1` could return any one of them,
    arbitrarily, depending on SQL row order — not necessarily "Payables Agent",
    the one actually linked to the feature in question."""
    from core.knowledge_graph.graph import KnowledgeGraph
    from core.knowledge_graph.relations import Relation
    from core.knowledge_service import _resolve_module_entity_ids

    kg = KnowledgeGraph()
    payables_agent_id = _add_module(kg, "Payables Agent")
    _add_module(kg, "Payables Invoice Processing")
    _add_module(kg, "Touchless Payables")
    _add_module(kg, "Payables Period Close")
    # A change entity that BELONGS_TO the correct module only.
    from core.knowledge_graph.entity_types import EntityType
    change_id = kg.add_entity(EntityType.CHANGE, "Sample change", props={}, project_id="",
                                governed_global=True, entity_id="change_test_collision")
    kg.add_edge(change_id, payables_agent_id, Relation.BELONGS_TO)

    ids, diagnostics = _resolve_module_entity_ids(kg, canonical_module="", raw_module="Payables Agent",
                                                    project_id="")
    assert ids == [payables_agent_id]
    assert diagnostics["resolved_via"] == ["exact_raw"]
    assert diagnostics["ambiguous_candidates"] == []


async def test_resolve_module_entity_ids_ambiguous_substring_is_not_guessed():
    """When the raw module string itself is genuinely ambiguous (no exact
    match exists anywhere, and the substring fallback hits MULTIPLE distinct
    names), the fix must report ambiguity rather than picking one arbitrarily
    — this is the specific failure mode being closed."""
    from core.knowledge_graph.graph import KnowledgeGraph
    from core.knowledge_service import _resolve_module_entity_ids

    kg = KnowledgeGraph()
    _add_module(kg, "Payables Invoice Processing")
    _add_module(kg, "Touchless Payables")
    _add_module(kg, "Payables Period Close")

    ids, diagnostics = _resolve_module_entity_ids(kg, canonical_module="", raw_module="Payables", project_id="")
    assert ids == []  # never guesses
    assert len(diagnostics["ambiguous_candidates"]) >= 2


async def test_resolve_module_entity_ids_unions_canonical_and_raw_spellings():
    """The graph can legitimately hold the same real module under two exact
    spellings (a release producer's raw register name + a pre-existing job's
    canonical name) — both sets of related entities must be found, not just
    whichever is tried first."""
    from core.knowledge_graph.graph import KnowledgeGraph
    from core.knowledge_graph.entity_types import EntityType
    from core.knowledge_graph.relations import Relation
    from core.knowledge_service import _resolve_module_entity_ids

    kg = KnowledgeGraph()
    raw_id = _add_module(kg, "Payables Agent")
    canonical_id = _add_module(kg, "Accounts Payable")
    tc_on_raw = kg.add_entity(EntityType.CHANGE, "Change on raw spelling", props={}, project_id="",
                                governed_global=True, entity_id="change_raw_spelling")
    tc_on_canonical = kg.add_entity(EntityType.TEST_CASE, "Test case on canonical spelling", props={},
                                      project_id="proj1", entity_id="tc_canonical_spelling")
    kg.add_edge(tc_on_raw, raw_id, Relation.BELONGS_TO)
    kg.add_edge(tc_on_canonical, canonical_id, Relation.BELONGS_TO)

    ids, diagnostics = _resolve_module_entity_ids(
        kg, canonical_module="Accounts Payable", raw_module="Payables Agent", project_id=""
    )
    assert set(ids) == {raw_id, canonical_id}
    assert set(diagnostics["resolved_via"]) == {"exact_canonical", "exact_raw"}


async def test_query_knowledge_graph_finds_correct_module_despite_collisions():
    """End-to-end: core/knowledge_service.py::_query_knowledge_graph itself
    (not just the resolver helper) must surface the right CHANGE entity and
    not an unrelated one, with several colliding module names present."""
    from core.knowledge_graph.graph import KnowledgeGraph
    from core.knowledge_graph.entity_types import EntityType
    from core.knowledge_graph.relations import Relation
    from core.knowledge_service import _query_knowledge_graph

    kg = KnowledgeGraph()
    correct_id = _add_module(kg, "Payables Agent")
    wrong_id_1 = _add_module(kg, "Payables Invoice Processing")
    wrong_id_2 = _add_module(kg, "Touchless Payables")
    change_id = kg.add_entity(EntityType.CHANGE, "Payables Agent for invoice ingestion", props={},
                                project_id="", governed_global=True, entity_id="change_payables_agent")
    other_change_id = kg.add_entity(EntityType.CHANGE, "Unrelated feature on a different Payables module",
                                      props={}, project_id="", governed_global=True,
                                      entity_id="change_unrelated")
    kg.add_edge(change_id, correct_id, Relation.BELONGS_TO)
    kg.add_edge(other_change_id, wrong_id_1, Relation.BELONGS_TO)

    related = _query_knowledge_graph(canonical_module="", raw_module="Payables Agent", project_id="")
    names = {e.get("name") for e in related}
    assert "Payables Agent for invoice ingestion" in names
    assert "Unrelated feature on a different Payables module" not in names
    assert wrong_id_2 is not None  # sanity: the third collision module exists but is simply irrelevant here


async def test_query_knowledge_graph_change_entity_survives_busy_module_truncation():
    """Reproduces the second, subtler live-DB finding: even after module
    resolution is fixed, a real/busy module can have more entities BELONGS_TO
    it than the existing [:15] result cap — on the live portal.db,
    "Applications Security" had 18 incoming BELONGS_TO entities and the one
    CHANGE entity this facade cares about landed at position 17, past the
    cap, before the ordering fix. 20 pre-existing entities (test cases/KB
    entries) plus 1 CHANGE entity, same shape as the live collision."""
    from core.knowledge_graph.graph import KnowledgeGraph
    from core.knowledge_graph.entity_types import EntityType
    from core.knowledge_graph.relations import Relation
    from core.knowledge_service import _query_knowledge_graph

    kg = KnowledgeGraph()
    module_id = _add_module(kg, "Busy Module")
    for i in range(20):
        tc_id = kg.add_entity(EntityType.TEST_CASE, f"Pre-existing test case {i}", props={},
                                project_id="proj1", entity_id=f"tc_busy_{i}")
        kg.add_edge(tc_id, module_id, Relation.BELONGS_TO)
    change_id = kg.add_entity(EntityType.CHANGE, "The actual feature we need", props={},
                                project_id="", governed_global=True, entity_id="change_busy_module_target")
    kg.add_edge(change_id, module_id, Relation.BELONGS_TO)

    related = _query_knowledge_graph(canonical_module="", raw_module="Busy Module", project_id="")
    assert len(related) <= 15  # cap is preserved, not removed or broadened
    assert any(e.get("name") == "The actual feature we need" for e in related)


async def test_query_knowledge_graph_returns_empty_for_pure_ambiguity_rather_than_wrong_entity():
    from core.knowledge_graph.graph import KnowledgeGraph
    from core.knowledge_service import _query_knowledge_graph

    kg = KnowledgeGraph()
    _add_module(kg, "Payables Invoice Processing")
    _add_module(kg, "Touchless Payables")

    related = _query_knowledge_graph(canonical_module="", raw_module="Payables", project_id="")
    assert related == []
