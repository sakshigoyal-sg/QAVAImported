"""
Wave 3 Packet 1G (ADR-085) — structural project-scoped regression
prediction. Covers:

  A. core/knowledge_graph/graph.py::traverse() — the actual structural fix
     (not a post-hoc filter): a foreign-project entity can never even be
     VISITED, on every hop, including the hard case where two projects
     share ONE governed-global intermediate node.
  B. core/regression_predictor.py::RegressionPredictor.predict() — project_id
     is required and threaded through every KG call; renamed response
     fields (candidate_tests/lower_priority/module_match_coverage, never
     the old at_risk/safe/coverage_score); every candidate carries an
     immutable tc_entity_id.
  C. A structural test proving every production caller of
     RegressionPredictor().predict() passes project_id= in the same call.

Isolated temp-DB pattern throughout (monkeypatches core.database.DB_PATH) —
never touches the real data/portal.db. KnowledgeGraph's own connection
helper (core/knowledge_graph/graph.py::_conn()) re-imports
core.database.DB_PATH at call time, so the monkeypatch reaches it too.
"""
import inspect

import httpx
import pytest

import app as _app
import core.database as _database
import core.settings as _settings
from core.database import init_db

pytestmark = pytest.mark.anyio


@pytest.fixture
async def _isolated_env(monkeypatch, tmp_path):
    """NOT autouse — only the tests that actually touch the KG/DB request
    it. The pure source-inspection tests below (TestNoCallerOmitsProjectId,
    a couple of TestRegressionPredictorContract cases) are plain sync
    functions and don't need a database at all; forcing an async fixture
    onto them via autouse triggers a pytest deprecation warning (and a
    future hard error) for sync tests with no actual need for one."""
    db_path = tmp_path / "test_regression_predictor_project_scoping.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await init_db()
    yield


def _kg():
    from core.knowledge_graph import KnowledgeGraph
    return KnowledgeGraph()


# ─── A. graph.py::traverse() structural isolation ──────────────────────────

class TestTraverseProjectScoping:

    async def test_traverse_excludes_foreign_project_entities(self, _isolated_env):
        from core.knowledge_graph.entity_types import EntityType
        from core.knowledge_graph.relations import Relation
        kg = _kg()

        mod_a = kg.add_entity(EntityType.MODULE, "Payroll", project_id="proj-A")
        tc_a  = kg.add_entity(EntityType.TEST_CASE, "Run Payroll Batch (A)", project_id="proj-A")
        kg.add_edge(tc_a, mod_a, Relation.BELONGS_TO)

        mod_b = kg.add_entity(EntityType.MODULE, "Payroll", project_id="proj-B")
        tc_b  = kg.add_entity(EntityType.TEST_CASE, "Run Payroll Batch (B)", project_id="proj-B")
        kg.add_edge(tc_b, mod_b, Relation.BELONGS_TO)

        result_a = kg.traverse(mod_a, Relation.BELONGS_TO, direction="incoming", depth=1,
                                entity_type_filter=EntityType.TEST_CASE, project_id="proj-A")
        ids_a = {e["id"] for e in result_a}
        assert tc_a in ids_a
        assert tc_b not in ids_a

    async def test_traverse_via_shared_global_node_still_isolates(self, _isolated_env):
        """The hard case named explicitly: projects A and B connect through
        the SAME global module node (project_id=''). Project A must never
        receive project B's test identities or relationships."""
        from core.knowledge_graph.entity_types import EntityType
        from core.knowledge_graph.relations import Relation
        kg = _kg()

        shared_module = kg.add_entity(EntityType.MODULE, "General Ledger", project_id="",
                                       governed_global=True)
        tc_a = kg.add_entity(EntityType.TEST_CASE, "GL Journal Entry Test (A)", project_id="proj-A")
        tc_b = kg.add_entity(EntityType.TEST_CASE, "GL Journal Entry Test (B)", project_id="proj-B")
        kg.add_edge(tc_a, shared_module, Relation.BELONGS_TO)
        kg.add_edge(tc_b, shared_module, Relation.BELONGS_TO)

        result_a = kg.traverse(shared_module, Relation.BELONGS_TO, direction="incoming", depth=1,
                                entity_type_filter=EntityType.TEST_CASE, project_id="proj-A")
        ids_a = {e["id"] for e in result_a}
        assert tc_a in ids_a
        assert tc_b not in ids_a, "project A must never receive project B's test identity via a shared global node"

        result_b = kg.traverse(shared_module, Relation.BELONGS_TO, direction="incoming", depth=1,
                                entity_type_filter=EntityType.TEST_CASE, project_id="proj-B")
        ids_b = {e["id"] for e in result_b}
        assert tc_b in ids_b
        assert tc_a not in ids_b

    async def test_traverse_fails_closed_on_foreign_start_entity(self, _isolated_env):
        from core.knowledge_graph.entity_types import EntityType
        from core.knowledge_graph.relations import Relation
        kg = _kg()

        mod_b = kg.add_entity(EntityType.MODULE, "Payroll", project_id="proj-B")
        tc_b  = kg.add_entity(EntityType.TEST_CASE, "Run Payroll Batch (B)", project_id="proj-B")
        kg.add_edge(tc_b, mod_b, Relation.BELONGS_TO)

        # Caller scoped to proj-A starting traversal from a proj-B entity —
        # must fail closed to [], never traverse from a foreign start node.
        result = kg.traverse(mod_b, Relation.BELONGS_TO, direction="incoming", depth=1,
                              entity_type_filter=EntityType.TEST_CASE, project_id="proj-A")
        assert result == []

    async def test_traverse_unscoped_default_preserves_prior_behavior(self, _isolated_env):
        """project_id='' (the default) must behave EXACTLY as before this
        packet — every other existing caller of traverse() (e.g.
        impact_propagation(), otm_scenario_library's graph projection) is
        unaffected."""
        from core.knowledge_graph.entity_types import EntityType
        from core.knowledge_graph.relations import Relation
        kg = _kg()

        mod_a = kg.add_entity(EntityType.MODULE, "Payroll", project_id="proj-A")
        tc_a  = kg.add_entity(EntityType.TEST_CASE, "Run Payroll Batch (A)", project_id="proj-A")
        kg.add_edge(tc_a, mod_a, Relation.BELONGS_TO)
        mod_b = kg.add_entity(EntityType.MODULE, "Payroll", project_id="proj-B")
        tc_b  = kg.add_entity(EntityType.TEST_CASE, "Run Payroll Batch (B)", project_id="proj-B")
        kg.add_edge(tc_b, mod_b, Relation.BELONGS_TO)

        result = kg.traverse(mod_a, Relation.BELONGS_TO, direction="incoming", depth=1,
                              entity_type_filter=EntityType.TEST_CASE)  # no project_id
        assert {e["id"] for e in result} == {tc_a}  # mod_a only has one BELONGS_TO neighbor anyway


# ─── A2. Edge-level provenance (follow-up review item #2) ──────────────────

class TestEdgeProvenance:
    """The entity-level project_id join fixed in TestTraverseProjectScoping
    is necessary but not sufficient: two entities that are BOTH
    legitimately global (project_id='') can still be linked by an edge
    that is really an artifact of one project's ingestion. These tests
    cover the edge's OWN provenance (edge_scope/edge_project_id, set by
    add_edge() from its endpoints, never caller-supplied)."""

    async def test_add_edge_between_two_project_entities_is_project_scoped(self, _isolated_env):
        from core.knowledge_graph.entity_types import EntityType
        from core.knowledge_graph.relations import Relation
        kg = _kg()
        mod_a = kg.add_entity(EntityType.MODULE, "Payroll", project_id="proj-A")
        tc_a = kg.add_entity(EntityType.TEST_CASE, "Run Payroll Batch (A)", project_id="proj-A")
        kg.add_edge(tc_a, mod_a, Relation.BELONGS_TO)

        edges = kg.get_edges_for_entities([tc_a])
        assert len(edges) == 1

        import sqlite3
        from core.database import DB_PATH
        raw = sqlite3.connect(str(DB_PATH))
        row = raw.execute(
            "SELECT edge_scope, edge_project_id FROM kg_edges WHERE from_id=? AND to_id=?", (tc_a, mod_a)
        ).fetchone()
        raw.close()
        assert row == ("PROJECT", "proj-A")

    async def test_add_edge_between_two_explicitly_governed_entities_is_governed_global(self, _isolated_env):
        """GOVERNED_GLOBAL is reachable only when BOTH endpoints are
        THEMSELVES explicitly declared governed_global=True — a blank
        project_id alone is not a governance decision (second follow-up
        review item #1)."""
        from core.knowledge_graph.entity_types import EntityType
        from core.knowledge_graph.relations import Relation
        kg = _kg()
        mod_a = kg.add_entity(EntityType.MODULE, "General Ledger", project_id="", governed_global=True)
        mod_b = kg.add_entity(EntityType.MODULE, "Financial Reporting", project_id="", governed_global=True)
        kg.add_edge(mod_a, mod_b, Relation.PRECEDES)

        import sqlite3
        from core.database import DB_PATH
        raw = sqlite3.connect(str(DB_PATH))
        row = raw.execute(
            "SELECT edge_scope, edge_project_id FROM kg_edges WHERE from_id=? AND to_id=?", (mod_a, mod_b)
        ).fetchone()
        raw.close()
        assert row == ("GOVERNED_GLOBAL", "")

    async def test_two_blank_entities_without_explicit_governance_are_unclassified_not_global(self, _isolated_env):
        """The core of item #1: project_id='' is ALSO the legacy/default
        value a producer gets by simply omitting tenant identity — it must
        never be silently treated as 'deliberately governed global.' Two
        blank entities, neither explicitly declared governed_global, must
        classify UNCLASSIFIED, not GOVERNED_GLOBAL."""
        from core.knowledge_graph.entity_types import EntityType
        from core.knowledge_graph.relations import Relation
        kg = _kg()
        e1 = kg.add_entity(EntityType.MODULE, "Undeclared A", project_id="")
        e2 = kg.add_entity(EntityType.MODULE, "Undeclared B", project_id="")
        kg.add_edge(e1, e2, Relation.PRECEDES)

        import sqlite3
        from core.database import DB_PATH
        raw = sqlite3.connect(str(DB_PATH))
        entity_rows = raw.execute(
            "SELECT id, entity_scope FROM kg_entities WHERE id IN (?,?)", (e1, e2)
        ).fetchall()
        edge_row = raw.execute(
            "SELECT edge_scope, edge_project_id FROM kg_edges WHERE from_id=? AND to_id=?", (e1, e2)
        ).fetchone()
        raw.close()
        assert {r[1] for r in entity_rows} == {"UNCLASSIFIED"}
        assert edge_row == ("UNCLASSIFIED", "")

    async def test_one_governed_one_unclassified_endpoint_edge_is_unclassified(self, _isolated_env):
        """A mixed pair — one endpoint explicitly governed_global, the
        other left at the default — must NOT qualify as GOVERNED_GLOBAL.
        Both endpoints must be explicitly governed."""
        from core.knowledge_graph.entity_types import EntityType
        from core.knowledge_graph.relations import Relation
        kg = _kg()
        governed = kg.add_entity(EntityType.MODULE, "Explicitly Governed", project_id="", governed_global=True)
        undeclared = kg.add_entity(EntityType.MODULE, "Undeclared", project_id="")
        kg.add_edge(governed, undeclared, Relation.PRECEDES)

        import sqlite3
        from core.database import DB_PATH
        raw = sqlite3.connect(str(DB_PATH))
        edge_row = raw.execute(
            "SELECT edge_scope FROM kg_edges WHERE from_id=? AND to_id=?", (governed, undeclared)
        ).fetchone()
        raw.close()
        assert edge_row == ("UNCLASSIFIED",)

    async def test_traverse_start_entity_unclassified_fails_closed(self, _isolated_env):
        """Starting a project-scoped traversal FROM a blank/unclassified
        entity must fail closed to [] — never fall back to treating it as
        globally traversable."""
        from core.knowledge_graph.entity_types import EntityType
        from core.knowledge_graph.relations import Relation
        kg = _kg()
        undeclared_module = kg.add_entity(EntityType.MODULE, "Undeclared Start", project_id="")
        tc = kg.add_entity(EntityType.TEST_CASE, "TC under undeclared module", project_id="proj-A")
        kg.add_edge(tc, undeclared_module, Relation.BELONGS_TO)

        result = kg.traverse(undeclared_module, Relation.BELONGS_TO, direction="incoming", depth=1,
                              entity_type_filter=EntityType.TEST_CASE, project_id="proj-A")
        assert result == [], "traversal must never start from an UNCLASSIFIED entity under project scoping"

    async def test_find_or_create_reclassifies_existing_entity_to_governed_global(self, _isolated_env):
        """A legacy MODULE row created before a producer started declaring
        governed_global=True (or before this migration existed at all)
        must be reclassified on its NEXT write, not stay UNCLASSIFIED
        forever."""
        from core.knowledge_graph.entity_types import EntityType
        kg = _kg()
        first_id = kg.add_entity(EntityType.MODULE, "Reclassify Me", project_id="")

        import sqlite3
        from core.database import DB_PATH
        raw = sqlite3.connect(str(DB_PATH))
        before = raw.execute("SELECT entity_scope FROM kg_entities WHERE id=?", (first_id,)).fetchone()
        raw.close()
        assert before == ("UNCLASSIFIED",)

        second_id = kg.find_or_create(EntityType.MODULE, "Reclassify Me", governed_global=True)
        assert second_id == first_id

        raw = sqlite3.connect(str(DB_PATH))
        after = raw.execute("SELECT entity_scope FROM kg_entities WHERE id=?", (first_id,)).fetchone()
        raw.close()
        assert after == ("GOVERNED_GLOBAL",)

    async def test_add_edge_refuses_cross_project_endpoints(self, _isolated_env):
        from core.knowledge_graph.entity_types import EntityType
        from core.knowledge_graph.relations import Relation
        from core.knowledge_graph.graph import KGWriteError
        kg = _kg()
        tc_a = kg.add_entity(EntityType.TEST_CASE, "TC A", project_id="proj-A")
        tc_b = kg.add_entity(EntityType.TEST_CASE, "TC B", project_id="proj-B")
        with pytest.raises(KGWriteError):
            kg.add_edge(tc_a, tc_b, Relation.PRECEDES)

    async def test_traverse_excludes_unclassified_legacy_edges_when_project_scoped(self, _isolated_env):
        """An edge written by ANY path other than add_edge() (a direct SQL
        insert, or one written before this fix) has edge_scope='UNCLASSIFIED'
        by construction (schema DEFAULT). A project-scoped traversal must
        never treat it as governed-global — it must be excluded entirely,
        even though both its endpoints individually pass the entity-level
        project filter."""
        from core.knowledge_graph.entity_types import EntityType
        from core.knowledge_graph.relations import Relation
        import sqlite3
        import time as _time
        from core.database import DB_PATH
        kg = _kg()

        # governed_global=True so this test isolates EDGE-level UNCLASSIFIED
        # behavior specifically — without it, the new entity-level
        # fail-closed check (item #1) would reject the traversal before
        # ever reaching the edge-scope check this test targets.
        mod = kg.add_entity(EntityType.MODULE, "General Ledger", project_id="", governed_global=True)
        tc = kg.add_entity(EntityType.TEST_CASE, "GL Journal Entry Test", project_id="proj-A")

        # Simulate a legacy/bypassed edge: raw INSERT, never through add_edge(),
        # so edge_scope/edge_project_id land on their fail-closed DEFAULT.
        raw = sqlite3.connect(str(DB_PATH))
        raw.execute(
            "INSERT INTO kg_edges (from_id, to_id, relation, weight, created_at) VALUES (?,?,?,?,?)",
            (tc, mod, Relation.BELONGS_TO.value, 1.0, _time.time()),
        )
        raw.commit()
        raw.close()

        result = kg.traverse(mod, Relation.BELONGS_TO, direction="incoming", depth=1,
                              entity_type_filter=EntityType.TEST_CASE, project_id="proj-A")
        assert result == [], "an UNCLASSIFIED edge must never be traversed under project scoping"

        # Unscoped (project_id="") traversal is untouched — legacy behavior preserved.
        result_unscoped = kg.traverse(mod, Relation.BELONGS_TO, direction="incoming", depth=1,
                                       entity_type_filter=EntityType.TEST_CASE)
        assert {e["id"] for e in result_unscoped} == {tc}

    async def test_project_scoped_edge_not_visible_to_other_project_via_global_endpoint(self, _isolated_env):
        """The scenario item #2 named explicitly: two projects connect
        through one shared global MODULE node, but the specific edge from
        project A's test case to that module is PROJECT-scoped (owned by
        A) — project B's traversal must not see it, even though the
        entity-level join alone (module project_id='') would have let it
        through in the pre-fix design."""
        from core.knowledge_graph.entity_types import EntityType
        from core.knowledge_graph.relations import Relation
        kg = _kg()
        # governed_global=True so B's traversal reaches the EDGE-scope check
        # this test targets, instead of failing at the entity-level
        # start-node check for an unrelated reason.
        shared_module = kg.add_entity(EntityType.MODULE, "General Ledger", project_id="", governed_global=True)
        tc_a = kg.add_entity(EntityType.TEST_CASE, "GL Test (A)", project_id="proj-A")
        kg.add_edge(tc_a, shared_module, Relation.BELONGS_TO)

        result_b = kg.traverse(shared_module, Relation.BELONGS_TO, direction="incoming", depth=1,
                                entity_type_filter=EntityType.TEST_CASE, project_id="proj-B")
        assert result_b == []


# ─── B. RegressionPredictor contract ───────────────────────────────────────

class TestRegressionPredictorContract:

    def test_predict_requires_project_id_argument(self):
        from core.regression_predictor import RegressionPredictor
        with pytest.raises(TypeError):
            RegressionPredictor().predict({"impacted_modules": []})  # no project_id at all

    async def test_predict_fails_closed_on_empty_project_id(self, _isolated_env):
        from core.regression_predictor import RegressionPredictor
        report = RegressionPredictor().predict({"impacted_modules": [{"module_name": "Payroll"}]}, project_id="")
        assert report["project_scoped"] is False
        assert report["candidate_tests"] == []

    async def test_predict_renamed_fields_present_old_fields_absent(self, _isolated_env):
        from core.regression_predictor import RegressionPredictor
        report = RegressionPredictor().predict({"impacted_modules": []}, project_id="proj-A")
        for key in ("candidate_tests", "lower_priority", "module_match_coverage", "project_scoped"):
            assert key in report
        for key in ("at_risk", "safe", "coverage_score"):
            assert key not in report

    async def test_predict_cross_project_isolation_via_shared_module(self, _isolated_env):
        """The full end-to-end version of the hard case: RegressionPredictor
        itself, not just traverse(), must never leak project B's candidates
        into project A's prediction, even when they share a module name."""
        from core.knowledge_graph.entity_types import EntityType
        from core.knowledge_graph.relations import Relation
        from core.regression_predictor import RegressionPredictor
        kg = _kg()

        mod_a = kg.add_entity(EntityType.MODULE, "Payroll", project_id="proj-A")
        tc_a  = kg.add_entity(EntityType.TEST_CASE, "Run Payroll Batch Validation", project_id="proj-A")
        kg.add_edge(tc_a, mod_a, Relation.BELONGS_TO)

        mod_b = kg.add_entity(EntityType.MODULE, "Payroll", project_id="proj-B")
        tc_b  = kg.add_entity(EntityType.TEST_CASE, "Run Payroll Batch Validation", project_id="proj-B")
        kg.add_edge(tc_b, mod_b, Relation.BELONGS_TO)

        impact_result = {"impacted_modules": [
            {"module_name": "Payroll", "severity": "High",
             "impact_description": "Payroll batch validation changed", "key_changes": ["batch validation"]},
        ]}

        report_a = RegressionPredictor().predict(impact_result, project_id="proj-A")
        all_ids_a = {c["tc_entity_id"] for c in report_a["candidate_tests"] + report_a["lower_priority"]}
        assert tc_a in all_ids_a
        assert tc_b not in all_ids_a, "project A's prediction must never contain project B's tc_entity_id"

    async def test_predict_candidate_identity_is_tc_entity_id_not_name_or_tc_id(self, _isolated_env):
        from core.knowledge_graph.entity_types import EntityType
        from core.knowledge_graph.relations import Relation
        from core.regression_predictor import RegressionPredictor
        kg = _kg()

        mod = kg.add_entity(EntityType.MODULE, "Payroll", project_id="proj-A")
        tc  = kg.add_entity(EntityType.TEST_CASE, "Run Payroll Batch Validation", project_id="proj-A",
                             props={"tc_id": "TC-DUPLICATE-NAME"})
        kg.add_edge(tc, mod, Relation.BELONGS_TO)

        impact_result = {"impacted_modules": [
            {"module_name": "Payroll", "severity": "High", "impact_description": "x", "key_changes": []},
        ]}
        report = RegressionPredictor().predict(impact_result, project_id="proj-A")
        all_candidates = report["candidate_tests"] + report["lower_priority"]
        assert all_candidates, "fixture should have produced at least one candidate"
        for c in all_candidates:
            assert c["tc_entity_id"] == tc  # the immutable KG entity id, not tc_id/tc_name


# ─── C. Structural — every production caller passes project_id= ───────────

def _is_real_call_start(line: str, needle: str) -> bool:
    """Excludes comments/docstring prose that happen to contain the exact
    literal 'RegressionPredictor().predict(' text (e.g. "...predict() call,
    never once per finding...") — a real call is never followed immediately
    by a closing paren with nothing between them, since every actual call
    site in this codebase passes at least one positional argument."""
    stripped = line.strip()
    if stripped.startswith("#"):
        return False
    idx = line.index(needle)
    after = line[idx + len(needle):].lstrip()
    return not after.startswith(")")


def _extract_call_blocks(source: str, needle: str) -> list:
    lines = source.splitlines()
    starts = [i for i, line in enumerate(lines)
              if needle in line and _is_real_call_start(line, needle)]
    blocks = []
    for start in starts:
        block, depth, started = [], 0, False
        for line in lines[start:]:
            block.append(line)
            depth += line.count("(") - line.count(")")
            started = True
            if started and depth <= 0 and "(" in "".join(block):
                break
        blocks.append("\n".join(block))
    return blocks


class TestNoCallerOmitsProjectId:
    """Requirement: 'Add a structural regression test proving no production
    predictor call omits project_id.' Every real call site
    (RegressionPredictor().predict(...)) across the inventoried production
    callers must include project_id= in the same call block. Docstring
    examples (core/regression_predictor.py's own module docstring) are
    intentionally excluded — inspected via source, not execution."""

    def test_app_py_call_sites(self):
        source = inspect.getsource(_app)
        blocks = _extract_call_blocks(source, "RegressionPredictor().predict(")
        assert len(blocks) == 2, f"expected exactly 2 call sites in app.py, found {len(blocks)}"
        for block in blocks:
            assert "project_id=" in block, block

    def test_impact_analyzer_call_site(self):
        from core import impact_analyzer
        source = inspect.getsource(impact_analyzer)
        blocks = _extract_call_blocks(source, "RegressionPredictor().predict(")
        assert len(blocks) == 1, f"expected exactly 1 call site in impact_analyzer.py, found {len(blocks)}"
        assert "project_id=" in blocks[0]

    def test_regression_suite_lineage_call_site(self):
        from core import regression_suite_lineage
        source = inspect.getsource(regression_suite_lineage)
        blocks = _extract_call_blocks(source, "RegressionPredictor().predict(")
        assert len(blocks) == 1
        assert "project_id=" in blocks[0]

    def test_mesh_agent_call_site(self):
        from agent.mesh import release_intelligence_agent
        source = inspect.getsource(release_intelligence_agent)
        blocks = _extract_call_blocks(source, "RegressionPredictor().predict(")
        assert len(blocks) == 1
        assert "project_id=" in blocks[0]

    def test_mesh_dispatch_route_authorizes_predict_regression_project(self):
        """The generic /api/agents/mesh/dispatch route is a separate,
        independently-reachable path to PREDICT_REGRESSION — must validate
        project ownership before dispatching (via the same strict
        RegressionPredictRequest model POST /api/regression/predict uses,
        follow-up review item #7), not just rely on the mesh agent trusting
        its payload."""
        source = inspect.getsource(_app)
        assert "PREDICT_REGRESSION" in source
        assert "RegressionPredictRequest(**(body.get(\"payload\"" in source
        assert "_db.get_project(validated.project_id, current_user[\"id\"])" in source


# ─── D. Strict request validation — follow-up review item #7 ───────────────

class TestRegressionPredictRouteValidation:
    """POST /api/regression/predict used to accept a raw `dict` body — any
    shape, any size, an internal error surfacing as a bare 500 on malformed
    input. Now backed by RegressionPredictRequest (extra="forbid", bounded
    top_n, a 2MB impact_result cap) — every case here must resolve to a
    controlled 422, never a 500 or an unauthorized read."""

    async def _post(self, path, token, body):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
            return await c.post(path, json=body, headers={"Authorization": f"Bearer {token}"})

    async def _make_user_and_project(self):
        from core.auth import create_access_token
        from core.database import create_user_with_role, create_project
        import uuid as _uuid
        user = await create_user_with_role(
            f"regpredict-{_uuid.uuid4().hex[:8]}@example.com", "regpredict", "not-a-real-hash",
            role="project_admin",
        )
        token = create_access_token(user["id"], user["email"])
        project = await create_project(user["id"], "Predict Validation Project", "Acme", ["Payroll"])
        return user, token, project

    async def test_unknown_field_rejected_422(self, _isolated_env):
        _user, token, project = await self._make_user_and_project()
        res = await self._post("/api/regression/predict", token, {
            "project_id": project["id"], "impact_result": {}, "unexpected_field": "x",
        })
        assert res.status_code == 422

    async def test_oversized_top_n_rejected_422(self, _isolated_env):
        _user, token, project = await self._make_user_and_project()
        res = await self._post("/api/regression/predict", token, {
            "project_id": project["id"], "impact_result": {}, "top_n": 100000,
        })
        assert res.status_code == 422

    async def test_missing_project_id_rejected_422_not_500(self, _isolated_env):
        _user, _token, _project = await self._make_user_and_project()
        _u2, token2, _p2 = await self._make_user_and_project()
        res = await self._post("/api/regression/predict", token2, {"impact_result": {}})
        assert res.status_code == 422

    async def test_oversized_impact_result_rejected_422(self, _isolated_env):
        _user, token, project = await self._make_user_and_project()
        huge = {"impacted_modules": [{"module_name": "x" * 1000, "note": "y" * 1000} for _ in range(3000)]}
        res = await self._post("/api/regression/predict", token, {
            "project_id": project["id"], "impact_result": huge,
        })
        assert res.status_code == 422

    async def test_valid_request_still_succeeds(self, _isolated_env):
        _user, token, project = await self._make_user_and_project()
        res = await self._post("/api/regression/predict", token, {
            "project_id": project["id"], "impact_result": {"impacted_modules": []}, "top_n": 10,
        })
        assert res.status_code == 200

    async def test_project_not_owned_by_caller_rejected_404(self, _isolated_env):
        _owner, _owner_token, project = await self._make_user_and_project()
        _other, other_token, _other_project = await self._make_user_and_project()
        res = await self._post("/api/regression/predict", other_token, {
            "project_id": project["id"], "impact_result": {},
        })
        assert res.status_code == 404
