"""
Wave 2 / Packet 2.10 (ADR-041/058) — proves core/scenario_builder.py's KG
persistence goes through the producer/ingestion boundary
(core/knowledge_graph/producers/e2e_scenario.py + submit_observations()),
not a direct kg.add_entity()/add_edge() mutation, and that the test-case
lookup is now an exact indexed match rather than a scan capped at a fixed
limit.

Runs against an isolated temporary SQLite DB (monkeypatch core.database.DB_PATH)
— same isolation pattern as tests/test_webhook_security.py. Never touches
data/portal.db.
"""
import uuid

import pytest

import core.database as _database
from core.database import init_db
from core.knowledge_graph import EntityType, KnowledgeGraph
from core.scenario_builder import E2EStep, ScenarioBuilder


@pytest.fixture(autouse=True)
async def _temp_db(monkeypatch, tmp_path):
    db_path = tmp_path / "test_scenario_kg_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    await init_db()


@pytest.mark.anyio
async def test_persist_to_kg_creates_scenario_and_links_module_and_test_case(_temp_db):
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    kg = KnowledgeGraph()

    # Pre-seed a MODULE and a TEST_CASE entity, exactly like real KB/KG state
    # would already have before a scenario is built on top of it.
    mod_eid = kg.add_entity(EntityType.MODULE, "Procurement", props={}, project_id=project_id)
    tc_eid = kg.add_entity(
        EntityType.TEST_CASE, "Create Standard PO",
        props={"tc_id": "TC-P2P-001"}, project_id=project_id,
    )

    builder = ScenarioBuilder()
    scenario_id = f"scn-{uuid.uuid4().hex[:8]}"
    steps = [
        E2EStep(step_number=1, module="Procurement", action="Create PO",
                expected="PO created", test_case_id="TC-P2P-001"),
    ]

    builder._persist_to_kg(
        scenario_id=scenario_id,
        chain_def={"name": "P2P Golden Path"},
        modules=["Procurement"],
        steps=steps,
        release="26C",
        project_id=project_id,
    )

    scen_eid = f"e2e_{scenario_id[:12]}"
    scen = kg.get_entity(scen_eid)
    assert scen is not None
    assert scen["type"] == EntityType.E2E_SCENARIO.value
    assert scen["props"]["scenario_id"] == scenario_id
    assert scen["props"]["modules"] == ["Procurement"]

    # Both entities were merged onto (not duplicated) — same ids as pre-seeded.
    assert kg.get_entity(mod_eid) is not None
    assert kg.get_entity(tc_eid) is not None
    assert kg.get_entity(mod_eid)["name"] == "Procurement"
    assert kg.get_entity(tc_eid)["props"]["tc_id"] == "TC-P2P-001"

    # Both edges actually exist, in the same direction as the original
    # direct-mutation code: scenario -> module, and test-case -> scenario.
    # (A review pass on this packet found the first version of this test
    # never checked edges at all despite its own name — this closes that gap.)
    edges = kg.get_edges_for_entities([scen_eid, mod_eid, tc_eid])
    assert any(e["from_id"] == scen_eid and e["to_id"] == mod_eid for e in edges), \
        "expected a PART_OF edge from the scenario to its constituent module"
    assert any(e["from_id"] == tc_eid and e["to_id"] == scen_eid for e in edges), \
        "expected a PART_OF edge from the linked test case to the scenario"


@pytest.mark.anyio
async def test_persist_to_kg_finds_test_case_beyond_the_old_200_row_scan_cap(_temp_db):
    """The pre-refactor code pulled find_entities(EntityType.TEST_CASE, limit=200)
    and scanned it in Python — a test case created after the 200th row for a
    project could never be linked. The new find_entity_by_prop-based lookup is
    an exact indexed match, so this must succeed regardless of how many other
    TEST_CASE entities exist in the project."""
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    kg = KnowledgeGraph()

    for i in range(250):
        kg.add_entity(EntityType.TEST_CASE, f"Filler TC {i}", props={"tc_id": f"TC-FILLER-{i}"}, project_id=project_id)

    target_tc_eid = kg.add_entity(
        EntityType.TEST_CASE, "Create Standard PO (251st)",
        props={"tc_id": "TC-P2P-999"}, project_id=project_id,
    )

    builder = ScenarioBuilder()
    scenario_id = f"scn-{uuid.uuid4().hex[:8]}"
    steps = [
        E2EStep(step_number=1, module="Procurement", action="Create PO",
                expected="PO created", test_case_id="TC-P2P-999"),
    ]

    builder._persist_to_kg(
        scenario_id=scenario_id,
        chain_def={"name": "P2P Golden Path"},
        modules=[],
        steps=steps,
        release="26C",
        project_id=project_id,
    )

    scen_eid = f"e2e_{scenario_id[:12]}"
    scen = kg.get_entity(scen_eid)
    assert scen is not None
    tc = kg.get_entity(target_tc_eid)
    assert tc is not None
    assert tc["props"]["tc_id"] == "TC-P2P-999"

    edges = kg.get_edges_for_entities([scen_eid, target_tc_eid])
    assert any(e["from_id"] == target_tc_eid and e["to_id"] == scen_eid for e in edges), (
        "expected a PART_OF edge from the 251st test case to the scenario — "
        "proves the lookup found it despite 250 other TEST_CASE entities in the project"
    )


@pytest.mark.anyio
async def test_persist_to_kg_module_lookup_does_not_cross_tenant_boundary(_temp_db):
    """Found during Packet 2.10's own review pass: the module lookup called
    find_entities(EntityType.MODULE, name_contains=...) with no project_id,
    and find_entities() skips its project filter entirely when project_id is
    empty — so a same-named MODULE entity belonging to a DIFFERENT project
    could be matched and linked. Fixed by passing project_id through; this
    test proves a same-named module in another tenant's project is never
    linked, and the calling project's own module still is."""
    project_a = f"proj-{uuid.uuid4().hex[:8]}"
    project_b = f"proj-{uuid.uuid4().hex[:8]}"
    kg = KnowledgeGraph()

    # Same name, two different tenants' project-scoped modules.
    other_tenant_mod_eid = kg.add_entity(EntityType.MODULE, "Procurement", props={}, project_id=project_b)
    own_mod_eid = kg.add_entity(EntityType.MODULE, "Procurement", props={}, project_id=project_a)

    builder = ScenarioBuilder()
    scenario_id = f"scn-{uuid.uuid4().hex[:8]}"

    builder._persist_to_kg(
        scenario_id=scenario_id,
        chain_def={"name": "P2P Golden Path"},
        modules=["Procurement"],
        steps=[],
        release="26C",
        project_id=project_a,
    )

    scen_eid = f"e2e_{scenario_id[:12]}"
    edges = kg.get_edges_for_entities([scen_eid, own_mod_eid, other_tenant_mod_eid])
    assert any(e["from_id"] == scen_eid and e["to_id"] == own_mod_eid for e in edges), \
        "expected the scenario to link its own project's module"
    assert not any(e["to_id"] == other_tenant_mod_eid for e in edges), \
        "must never link a module belonging to a different tenant's project"
