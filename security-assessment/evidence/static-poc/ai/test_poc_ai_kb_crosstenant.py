"""
AI-01 PoC: unscoped kb_tc_index helpers leak another project's test-case
steps and test data into (a) a Flow Builder draft and (b) the test-chat
"kb_reuse" answer and the LLM prompt (few-shot block).

Isolation: temp DB_PATH (KNOWLEDGE domain SQLite) and temp KB dirs, exactly
the pattern of tests/test_kb_tenant_scoping.py. No LLM provider, no network,
no Chroma (the scoped semantic hit is supplied by a monkeypatched retriever
that returns only the caller's OWN project's case, i.e. what the correctly
scoped retrieval returns).
"""
import pytest

import core.database as _database
import core.knowledge_base as _kb_module
import core.kb_eligibility as _elig
from core.database import index_test_cases_sync

SECRET = "ACME-PAYROLL-EMP-778812 / salary 912345"


@pytest.fixture(autouse=True)
def _iso(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "poc_portal.db")
    tg = tmp_path / "kb" / "test_generation"
    tg.mkdir(parents=True)
    monkeypatch.setattr(_kb_module, "SUBDIR_TG", tg)
    monkeypatch.setattr(_kb_module, "SUBDIR_IA", tmp_path / "kb" / "ia")
    monkeypatch.setattr(_kb_module, "SUBDIR_VA", tmp_path / "kb" / "va")
    monkeypatch.setattr(_kb_module, "SUBDIR_TR", tmp_path / "kb" / "tr")
    monkeypatch.setattr(_kb_module, "SUBDIR_RQ", tmp_path / "kb" / "rq")
    monkeypatch.setattr(_elig, "OVERRIDES_FILE", tmp_path / "overrides.json")
    _database.init_kb_index()
    yield


def _tc(name, marker):
    return {
        "tc_name": name, "test_type": "Positive",
        "test_data": marker,
        "steps": [
            {"action": f"Navigate to Suppliers work area {marker}", "expected_result": "Work area opens as expected."},
            {"action": f"Click Create Supplier and enter {marker}", "expected_result": "Create Supplier page loads fine."},
            {"action": "Enter the supplier tax registration details", "expected_result": "Values are accepted correctly."},
            {"action": "Submit the supplier for approval workflow", "expected_result": "Supplier is created and approved."},
        ],
        "expected_result": "Supplier created successfully end to end.",
    }


def _seed(tmp_name="Create Supplier with Tax Registration"):
    import time
    # Project A (the attacker's own project) — older row
    index_test_cases_sync("kb-A", "Supplier Model", "26C", "Procure to Pay",
                          [_tc(tmp_name, "project-A-data")], "a.docx",
                          project_id="101", scope_level="project", provenance_status="resolved")
    time.sleep(0.01)
    # Project B (victim tenant) — newer row, same standard Oracle process name
    index_test_cases_sync("kb-B", "Supplier Model", "26C", "Procure to Pay",
                          [_tc(tmp_name, SECRET)], "victim.docx",
                          project_id="202", scope_level="project", provenance_status="resolved")
    return tmp_name


def test_flow_draft_returns_other_projects_steps():
    """POST /api/copilot/projects/{A}/flow-versions/{v}/generate-draft-steps
    calls generate_flow_steps_from_kb(body.query, body.module) with no project."""
    from core.flow_kb_draft import generate_flow_steps_from_kb
    _seed()
    draft = generate_flow_steps_from_kb("Create Supplier", "Supplier Model")
    blob = repr(draft)
    assert SECRET in blob, "expected project 202's step text in project 101's flow draft"


def test_flow_draft_returns_quarantined_rows():
    from core.flow_kb_draft import generate_flow_steps_from_kb
    index_test_cases_sync("kb-Q", "Supplier Model", "26C", "Procure to Pay",
                          [_tc("Create Supplier Quarantined Legacy", "QUARANTINED-LEGACY-ROW")], "legacy.docx",
                          project_id=None, scope_level="project", provenance_status="quarantined")
    draft = generate_flow_steps_from_kb("Create Supplier Quarantined Legacy", "Supplier Model")
    assert "QUARANTINED-LEGACY-ROW" in repr(draft)


def test_test_chat_reuse_answer_and_prompt_get_other_projects_data(monkeypatch):
    """/api/test-chat/message -> generate_without_inventory / generate_for_scope.
    The scoped retriever correctly returns project 101's own hit; hydration by
    bare tc_name then resolves it to project 202's newer row."""
    import core.chat_test_generator as ctg
    from core.knowledge_base import KnowledgeBase
    name = _seed()

    def scoped_hit(self, query_text, module="", limit=10, caller_project_id=None):
        assert str(caller_project_id) == "101"
        return [{"tc_name": name, "module": "Supplier Model", "test_type": "Positive",
                 "ai_based": False, "relevance": 0.95, "process_name": "Procure to Pay"}]

    monkeypatch.setattr(KnowledgeBase, "retrieve_relevant_test_cases", scoped_hit)

    # (a) kb_reuse path: returned to the user verbatim, no LLM call at all
    out = ctg.generate_without_inventory(None, "anthropic", "m", "Create Supplier",
                                         module_hint="Supplier Model", caller_project_id="101")
    assert out["source"] == "kb_reuse"
    assert SECRET in repr(out["tcs"]), "victim tenant's steps/test data returned to project 101 user"

    # (b) generation path: the hydrated row becomes the few-shot block in the prompt
    captured = {}
    import core.test_generator as tg

    def fake_chunk(client, provider, model, reqs, **kw):
        captured["kb_block"] = kw.get("kb_block", "")
        return {"ok": True, "tcs": [], "scenarios": [], "failed_frs": []}

    monkeypatch.setattr(tg, "generate_test_cases_for_chunk", fake_chunk)
    reqs = {"module": "Supplier Model", "release": "26C",
            "functional_requirements": [{"id": "FR-001", "description": "Create supplier with tax registration"}],
            "business_processes": []}
    ctg.generate_for_scope(None, "anthropic", "m", reqs, {"project_id": "101"})
    assert SECRET in captured["kb_block"], "victim tenant's test data reaches the LLM prompt"
