"""Setup-task lookup (Fusion Setup Configuration Registry, UPL-1.0) and its consumption through get_context."""
from core import oracle_setup_intelligence as S
from core.knowledge_service import GroundedContext


def test_finds_registry_tasks_with_provenance_and_no_ordering():
    si = S.get_setup_intelligence("Set up absence plans and absence types", pillar="HCM")
    names = {t["task_name"] for t in si["tasks"]}
    assert {"Absence Plans", "Absence Types"} <= names
    assert si["ordering"] == "not_published" and si["source"]["licence"] == "UPL-1.0" and si["source"]["sme_review"] == "pending"
    assert all(t["task_code"] and t["path"].startswith("pillars/") for t in si["tasks"])


def test_pillar_scopes_results_and_unrelated_question_gets_nothing():
    fin = S.find_setup_tasks("Define legal entities and ledgers", pillar="Financials")
    assert fin and all(t["pillar"] == "ERP" for t in fin)
    assert all(t["pillar"] == "HCM" for t in S.find_setup_tasks("Define legal entities and ledgers", pillar="HCM"))
    assert S.find_setup_tasks("What is the weather in Pune today", pillar="SCM") == []
    assert S.get_setup_intelligence("hello") is None


def test_source_gate_blocks_when_not_authorised(monkeypatch):
    import core.source_authorization as A
    monkeypatch.setattr(A, "decision", lambda *a, **k: {"allowed": False, "value": "hold", "conditions": [], "reason": "test"})
    assert S.find_setup_tasks("Set up absence plans and absence types", pillar="HCM") == []


def test_unreadable_registry_blocks(monkeypatch):
    import core.source_authorization as A

    def boom(*a, **k):
        raise OSError("registry unreadable")
    monkeypatch.setattr(A, "decision", boom)
    assert S.find_setup_tasks("Set up absence plans and absence types", pillar="HCM") == []


def test_prompt_context_labels_status_and_does_not_make_context_grounded():
    si = S.get_setup_intelligence("Set up absence plans and absence types", pillar="HCM")
    ctx = GroundedContext(feature="test_generation", module="Absence Management", release=None, query="absence", setup_intelligence=si)
    text = ctx.to_prompt_context(max_chars=4000)
    assert "Absence Plans" in text and "no task ordering is published or implied" in text and "not SME-reviewed" in text
    assert ctx.grounded is False


def test_module_setup_map_joins_only_real_registry_areas_and_reports_gaps():
    import json
    from pathlib import Path
    import scripts.build_module_setup_map as M
    root = Path(M.ROOT)
    assert json.loads((root / "data/oracle_knowledge/upl_intelligence/module_setup_map.json").read_text()) == json.loads(json.dumps(M.build(), sort_keys=True))
    pay = S.setup_areas_for_module("Payables")
    assert pay["task_count"] == 20 and pay["gap"] is None and pay["registry"][0]["functional_areas"] == ["Payables", "Payments"]
    tax = S.setup_areas_for_module("Tax")
    assert tax["task_count"] == 0 and "not the same as no setup in Oracle" in tax["gap"]
    assert S.setup_areas_for_module("No Such Module") is None
