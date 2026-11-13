"""Release readiness score: unknown stays unknown. Integration defects: scoped per project."""
import pytest

import core.integration_defects as defects_mod
from core import readiness_engine as re_
from core.integration_status import get_integration_status_dashboard


class _FakeKG:
    def __init__(self, coverage=None):
        self._coverage = coverage or []

    def get_module_coverage(self, project_id=""):
        return self._coverage


def _use_kg(monkeypatch, coverage):
    import core.knowledge_graph as kgmod
    monkeypatch.setattr(kgmod, "KnowledgeGraph", lambda *a, **k: _FakeKG(coverage))


def _kg_unavailable(monkeypatch):
    import core.knowledge_graph as kgmod

    def boom(*a, **k):
        raise RuntimeError("graph database missing")

    monkeypatch.setattr(kgmod, "KnowledgeGraph", boom)


# ── nothing to score ─────────────────────────────────────────────────────────

def test_an_empty_request_is_not_assessed_instead_of_scoring_66(monkeypatch):
    """With no data every dimension used to take a made-up 50/70/80 score: 66/100, Grade C, Medium risk."""
    _use_kg(monkeypatch, [])
    report = re_.compute_readiness_score({})
    assert report.overall is None and report.grade == "N/A" and report.risk_level == "Unknown"
    assert all(not d.assessed for d in report.dimensions)
    assert "not assessed" in report.summary.lower() and "impact analysis" in report.summary
    d = report.to_dict()
    assert d["overall"] is None and all(x["score"] is None and x["assessed"] is False for x in d["dimensions"])


def test_garbage_input_does_not_crash(monkeypatch):
    _use_kg(monkeypatch, [])
    for bad in (None, [], "text", {"impacted_modules": "x", "opt_in_tracker": [1, None], "ai_capabilities": "y"}):
        assert re_.compute_readiness_score(bad).overall is None


# ── real-shaped impact output ────────────────────────────────────────────────

IMPACT = {
    "impacted_modules": [
        {"module_name": "Payables", "severity": "High"},
        {"module_name": "Receivables", "severity": "Medium"},
        {"module_name": "Cash Management", "severity": "Low"},
        {"module_name": "Fixed Assets", "severity": "Low"},
    ],
    # exactly what core/impact_analyzer.py::_build_opt_in_tracker writes: no status field
    "opt_in_tracker": [{"feature": "Intelligent Document Recognition", "module": "Payables", "opt_in_required": True,
                        "action_required": "Enable via Setup and Maintenance"}],
    # exactly what the analyser writes: a description, no governance status
    "ai_capabilities": [{"agent_name": "Payables Agent", "module": "Payables", "description": "Automates matching",
                         "enablement": "Opt-in Required"}],
}


def test_module_coverage_reads_module_name_like_the_impact_analyser_writes_it(monkeypatch):
    """Dimension 1 looked up item['module'], a key the analyser never writes, so it always scored 0%."""
    _use_kg(monkeypatch, [{"name": "Payables", "tc_count": 12}, {"name": "Receivables", "tc_count": 4}])
    report = re_.compute_readiness_score(IMPACT)
    d1 = report.dimensions[0]
    assert d1.assessed and d1.score == 50.0 and "2/4" in d1.detail
    assert "Cash Management" in d1.action and "Fixed Assets" in d1.action


def test_opt_in_and_ai_governance_are_not_scored_from_fields_that_do_not_exist(monkeypatch):
    """Opt-in 'completion' counted every item without a status as completed (100%), and an agent's
    description counted as a governance note (100%)."""
    _use_kg(monkeypatch, [{"name": "Payables", "tc_count": 12}])
    report = re_.compute_readiness_score(IMPACT)
    by_name = {d.name: d for d in report.dimensions}
    assert not by_name["Opt-In Completion"].assessed
    assert "status is not recorded" in by_name["Opt-In Completion"].detail
    assert not by_name["AI Agent Readiness"].assessed
    assert "no governance status is recorded" in by_name["AI Agent Readiness"].detail


def test_composite_uses_only_the_assessed_dimensions(monkeypatch):
    _use_kg(monkeypatch, [{"name": "Payables", "tc_count": 12}, {"name": "Receivables", "tc_count": 4}])
    report = re_.compute_readiness_score(IMPACT)
    by_name = {d.name: d for d in report.dimensions}
    assessed = [by_name[n] for n in ("Module Coverage", "Severity Exposure", "Test Coverage Depth")]
    expected = sum(d.score * d.weight for d in assessed) / sum(d.weight for d in assessed)
    assert report.overall == round(expected)
    assert report.assessed_weight == pytest.approx(0.65)
    assert "3 of 5 dimensions" in report.summary and "Opt-In Completion" in report.summary
    assert by_name["Opt-In Completion"].action == "Record whether each opt-in has been enabled"


def test_explicit_opt_in_status_and_governance_status_are_scored(monkeypatch):
    _use_kg(monkeypatch, [{"name": "Payables", "tc_count": 12}])
    impact = {
        "impacted_modules": [{"module_name": "Payables", "severity": "Low"}],
        "opt_in_tracker": [{"feature": "A", "status": "Enabled"}, {"feature": "B", "status": "Pending"},
                           {"feature": "C"}, {"feature": "D", "status": "completed"}],
        "ai_capabilities": [{"agent_name": "X", "governance_status": "Approved"}, {"agent_name": "Y", "description": "d"}],
    }
    by_name = {d.name: d for d in re_.compute_readiness_score(impact).dimensions}
    assert by_name["Opt-In Completion"].score == 50.0 and "1 with no status recorded" in by_name["Opt-In Completion"].detail
    assert by_name["Opt-In Completion"].action == "Complete opt-ins: B, C"
    assert by_name["AI Agent Readiness"].score == 50.0 and by_name["AI Agent Readiness"].action == "Document governance for: Y"


def test_an_unavailable_knowledge_graph_is_reported_not_a_crash(monkeypatch):
    """coverage_data was referenced before assignment when the graph was missing."""
    _kg_unavailable(monkeypatch)
    report = re_.compute_readiness_score(IMPACT)
    by_name = {d.name: d for d in report.dimensions}
    assert not by_name["Module Coverage"].assessed and "knowledge graph is unavailable" in by_name["Module Coverage"].detail
    assert not by_name["Test Coverage Depth"].assessed
    assert by_name["Severity Exposure"].assessed and report.overall == round(by_name["Severity Exposure"].score)


def test_a_broken_coverage_query_degrades_the_same_way(monkeypatch):
    import core.knowledge_graph as kgmod

    class Broken:
        def get_module_coverage(self, project_id=""):
            raise RuntimeError("db locked")

    monkeypatch.setattr(kgmod, "KnowledgeGraph", lambda *a, **k: Broken())
    report = re_.compute_readiness_score(IMPACT)
    assert not report.dimensions[0].assessed and report.dimensions[1].assessed


def test_legacy_module_key_still_matches(monkeypatch):
    _use_kg(monkeypatch, [{"name": "Payables", "tc_count": 5}])
    report = re_.compute_readiness_score({"impacted_modules": [{"module": "Payables", "severity": "High"}]})
    assert report.dimensions[0].score == 100.0


# ── integration defects are per project ──────────────────────────────────────

@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(defects_mod, "_DEFECTS_PATH", tmp_path / "defects.json")
    return defects_mod


def test_a_defect_filed_in_one_project_is_not_visible_in_another(store):
    a = store.create_defect("abc123", "HRIS feed", "Cert expired", "alice@a.example", "10")
    assert store.get_defect("abc123", "10") == a
    assert store.get_defect("abc123", "11") is None          # other tenant: nothing, and no e-mail address
    b = store.create_defect("abc123", "HRIS feed", "Cert expired", "bob@b.example", "11")
    assert b["defect_id"] != a["defect_id"] and b["created_by"] == "bob@b.example"
    assert store.get_defect("abc123", "10")["created_by"] == "alice@a.example"


def test_creating_a_defect_twice_in_the_same_project_is_idempotent(store):
    first = store.create_defect("abc123", "n", "r", "x", "10")
    assert store.create_defect("abc123", "n", "r", "y", "10") == first


def test_a_record_from_before_scoping_is_still_shown_and_not_duplicated(store):
    legacy = store.create_defect("old1", "Legacy", "r", "demo1@infobeans.com")          # no project: legacy shape
    assert "project_id" not in legacy
    assert store.get_defect("old1", "10") == legacy
    assert store.create_defect("old1", "Legacy", "r", "z", "10") == legacy


def test_the_dashboard_shows_only_this_projects_defect(store):
    failing = [i for i in get_integration_status_dashboard("10")["integrations"] if i["status"] == "fail"][0]
    store.create_defect(failing["id"], failing["name"], failing["failure_reason"], "alice@a.example", "10")
    here = [i for i in get_integration_status_dashboard("10")["integrations"] if i["id"] == failing["id"]][0]
    there = [i for i in get_integration_status_dashboard("11")["integrations"] if i["id"] == failing["id"]][0]
    assert here["defect"]["created_by"] == "alice@a.example"
    assert there["defect"] is None


def test_a_crash_mid_write_cannot_wipe_the_defect_file(store, monkeypatch, tmp_path):
    store.create_defect("keep1", "n", "r", "x", "10")
    real_replace = defects_mod.os.replace

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(defects_mod.os, "replace", boom)
    with pytest.raises(OSError):
        store.create_defect("new1", "n", "r", "x", "10")
    monkeypatch.setattr(defects_mod.os, "replace", real_replace)
    assert store.get_defect("keep1", "10") is not None
    assert [p.name for p in tmp_path.iterdir() if p.suffix == ".tmp"] == []
