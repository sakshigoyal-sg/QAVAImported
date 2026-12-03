"""Core HR functional pack lookup: verbatim quotes, relevance gate, Copilot integration (no API, no vector store)."""
from _controlled_data import requires_dataset
import json
from pathlib import Path

import pytest

from core import oracle_functional_pack as pack
from core.copilot.rag import query_engine as qe

ROOT = Path(__file__).resolve().parent.parent
HR_QUESTIONS = [
    ("What distinguishes a department name from a department title, and what are department classifications?", "faigh/department-classifications"),
    ("How does position synchronization affect employment assignments?", "position"),
    ("What are business units used for when creating them in the Enterprise Structures Configurator?", "faigh/considerations-for-creating-business-units"),
]
NOT_HR = [
    "List every privilege in the predefined Accounts Payable Manager job role.",
    "Where in Setup and Maintenance do I enable the functional areas for the Manufacturing offering?",
    "How do I configure payment terms for a supplier?",
    "What does a ledger set contain?",
]


@requires_dataset("data/oracle_knowledge/core_hr_functional.json")
def test_every_hit_is_a_verbatim_quote_from_the_pack():
    data = json.loads((ROOT / "data/oracle_knowledge/core_hr_functional.json").read_text())
    quotes = {" ".join(it["quote"].split()) for t in data["topics"].values() for items in (t.get("process_knowledge") or {}).values()
              for it in items or []}
    for q, _ in HR_QUESTIONS:
        hits = pack.search(q, k=3)
        assert hits
        for h in hits:
            assert h["text"] in quotes and h["metadata"]["url"].startswith("https://docs.oracle.com/")
            assert h["metadata"]["verification"] == "machine_verified_quote" and h["metadata"]["sme_review"] == "pending"
            assert h["distance"] == 1.0  # no closeness is claimed for a lexical hit


@pytest.mark.parametrize("question,url_part", HR_QUESTIONS)
@requires_dataset("data/oracle_knowledge/core_hr_functional.json")
def test_core_hr_questions_find_the_chapter(question, url_part):
    assert any(url_part in h["metadata"]["url"] for h in pack.search(question, k=3))


@pytest.mark.parametrize("question", NOT_HR)
def test_non_hr_questions_get_nothing(question):
    assert pack.search(question, k=3) == []


@requires_dataset("data/oracle_knowledge/core_hr_functional.json")
def test_resolved_non_hcm_pillar_vetoes_the_pack():
    q = "What are business units used for in enterprise structures?"
    assert pack.search(q, k=3)
    assert pack.search(q, k=3, pillar="Finance") == []


@pytest.fixture()
def copilot(monkeypatch):
    state = {"prompts": []}
    monkeypatch.setattr("core.copilot.embeddings.embeddings_available", lambda: True)
    monkeypatch.setattr("core.copilot.embeddings.embed_single", lambda q: [0.1, 0.2, 0.3])
    monkeypatch.setattr("core.copilot.vector_store.search_multi", lambda **kw: [])
    monkeypatch.setattr("core.copilot.vector_store.search", lambda *a, **k: [])
    monkeypatch.setattr(qe, "_resolve_provider", lambda p, m: ("openai", "gpt-test"))
    monkeypatch.setattr(qe, "_call_llm", lambda system, user, provider, model, role="": state["prompts"].append(user) or "Answer.")
    return state


@requires_dataset("data/oracle_knowledge/core_hr_functional.json")
def test_copilot_grounds_a_core_hr_question_on_pack_quotes_when_the_store_has_none(copilot):
    r = qe.answer_query("What are business units used for in the Enterprise Structures Configurator?")
    assert r["grounded"] is True and r["grounding_status"] == "grounded"
    assert any("faigh" in s["url"] for s in r["sources"])
    assert "business unit" in copilot["prompts"][0].lower()


def test_copilot_does_not_borrow_hr_quotes_for_other_questions(copilot):
    r = qe.answer_query("How do I configure payment terms for a supplier?")
    assert r["grounded"] is False and r["grounding_status"] == "no_sources_found" and r["sources"] == []


def test_functional_pack_can_be_switched_off(copilot, monkeypatch):
    monkeypatch.setenv("ENABLE_FUNCTIONAL_PACK", "false")
    r = qe.answer_query("What are business units used for in the Enterprise Structures Configurator?")
    assert r["grounded"] is False and r["sources"] == []
