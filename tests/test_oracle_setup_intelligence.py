"""Setup-task lookup (Fusion Setup Configuration Registry, UPL-1.0) and its consumption through get_context."""
import pytest
from _controlled_data import requires_dataset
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


def _assert_shipped_setup_map_answers():
    """Runtime assertions over the SHIPPED module_setup_map.json (committed data): never gated, so a missing or malformed map fails them."""
    pay = S.setup_areas_for_module("Payables")
    assert pay["task_count"] == 20 and pay["gap"] is None and pay["registry"][0]["functional_areas"] == ["Payables", "Payments"]
    tax = S.setup_areas_for_module("Tax")
    assert tax["task_count"] == 0 and "not the same as no setup in Oracle" in tax["gap"]
    assert S.setup_areas_for_module("No Such Module") is None


def test_module_setup_map_answers_from_the_shipped_map_and_reports_gaps():
    _assert_shipped_setup_map_answers()


def test_missing_or_malformed_shipped_setup_map_fails_the_runtime_assertions(tmp_path, monkeypatch):
    # the shipped-map assertions must fail loudly, not skip, when the map is absent or damaged
    for content in (None, "{not json", "[]"):
        f = tmp_path / "module_setup_map.json"
        if content is None:
            f.unlink(missing_ok=True)
        else:
            f.write_text(content)
        monkeypatch.setattr(S, "_MAP_FILE", f)
        monkeypatch.setattr(S, "_state", {})
        with pytest.raises((AssertionError, TypeError, AttributeError)):
            _assert_shipped_setup_map_answers()


@requires_dataset("data/oracle_knowledge/modules/index.json")
def test_shipped_setup_map_equals_the_builder_output():
    # builder inputs: the shipped registry hierarchy and the controlled module index
    import json
    from pathlib import Path
    import scripts.build_module_setup_map as M
    root = Path(M.ROOT)
    assert json.loads((root / "data/oracle_knowledge/upl_intelligence/module_setup_map.json").read_text()) == json.loads(json.dumps(M.build(), sort_keys=True))


def test_business_objects_and_security_codes_are_oracle_named_and_reach_the_prompt():
    from core.oracle_setup_intelligence import find_setup_tasks, get_setup_intelligence
    hits = find_setup_tasks("supplier profile change request configuration", "procurement", 3)
    row = next(t for t in hits if t["task_code"] == "ORA_POZ_CONFIGURE_SUPPLIER_PROFILE_CHANGE_REQUEST")
    assert row["business_objects"] == ["supplierEntityConfigurations", "supplierOptions"]
    from core.knowledge_service import GroundedContext
    ctx = GroundedContext(feature="test_generation", module="Suppliers", release="26B", query="q")
    ctx.setup_intelligence = get_setup_intelligence("supplier profile change request configuration", "Suppliers", pillar="procurement")
    assert "Oracle-named business objects: supplierEntityConfigurations" in ctx.to_prompt_context()


def test_tasks_without_declared_objects_carry_none_not_invented_ones():
    import json
    from pathlib import Path
    h = json.loads((Path(__file__).resolve().parent.parent / "data/oracle_knowledge/upl_intelligence/setup_task_hierarchy.json").read_text())
    tasks = [t for o in h["pillars"].values() for f in o.values() for a in f.values() for t in a["tasks"]]
    assert any(t["business_objects"] for t in tasks) and any(not t["business_objects"] for t in tasks)
    assert all(t["business_objects"] is None or isinstance(t["business_objects"], list) for t in tasks)


def test_task_search_works_after_the_module_map_was_read_first_in_a_fresh_process(monkeypatch):
    # regression: setup_areas_for_module() used to populate the shared cache and make the task index look already loaded (KeyError 'idf')
    monkeypatch.setattr(S, "_state", {})
    S.setup_areas_for_module("Payables")
    assert S.find_setup_tasks("Set up absence plans and absence types", pillar="HCM")
