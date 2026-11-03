"""
G1-1 Step 2 — KG test-case semantic index tenant-scope tests.

Closes the Step 1 known gap: core/tc_semantic_index.py's ChromaDB-backed
semantic search previously carried no project/scope metadata at all. Covers
the new project_id metadata field (reindex_kg_test_cases / upsert_tc_embeddings)
and the caller_project_id filter in semantic_tc_search(), mocking the vector
store so no real embeddings/ChromaDB are needed.
"""
import pytest

import core.tc_semantic_index as _tcsi


def _fake_search_results():
    return [
        {"id": "a", "text": "Own Project Invoice Test", "distance": 0.1,
         "metadata": {"module": "Finance", "type": "Positive", "release": "26B",
                      "ai_based": "no", "project_id": "proj-A"}},
        {"id": "b", "text": "Other Project Invoice Test", "distance": 0.1,
         "metadata": {"module": "Finance", "type": "Positive", "release": "26B",
                      "ai_based": "no", "project_id": "proj-B"}},
        {"id": "c", "text": "Legacy Unattributed Invoice Test", "distance": 0.1,
         "metadata": {"module": "Finance", "type": "Positive", "release": "26B",
                      "ai_based": "no", "project_id": ""}},
    ]


def test_semantic_tc_search_no_caller_project_id_is_unscoped(monkeypatch):
    monkeypatch.setattr(_tcsi, "embed_single", lambda q: [0.0], raising=False)
    monkeypatch.setattr("core.copilot.embeddings.embed_single", lambda q: [0.0])
    monkeypatch.setattr("core.copilot.vector_store.search", lambda *a, **k: _fake_search_results())
    results = _tcsi.semantic_tc_search("invoice test", limit=10, min_similarity=0.0)
    names = {r["tc_name"] for r in results}
    assert names == {"Own Project Invoice Test", "Other Project Invoice Test",
                      "Legacy Unattributed Invoice Test"}


def test_semantic_tc_search_scoped_excludes_cross_project_and_unattributed(monkeypatch):
    monkeypatch.setattr("core.copilot.embeddings.embed_single", lambda q: [0.0])
    monkeypatch.setattr("core.copilot.vector_store.search", lambda *a, **k: _fake_search_results())
    results = _tcsi.semantic_tc_search(
        "invoice test", limit=10, min_similarity=0.0, caller_project_id="proj-A"
    )
    names = {r["tc_name"] for r in results}
    assert names == {"Own Project Invoice Test"}


def test_semantic_tc_search_accepts_list_of_visible_project_ids(monkeypatch):
    monkeypatch.setattr("core.copilot.embeddings.embed_single", lambda q: [0.0])
    monkeypatch.setattr("core.copilot.vector_store.search", lambda *a, **k: _fake_search_results())
    results = _tcsi.semantic_tc_search(
        "invoice test", limit=10, min_similarity=0.0, caller_project_id=["proj-A", "proj-B"]
    )
    names = {r["tc_name"] for r in results}
    assert names == {"Own Project Invoice Test", "Other Project Invoice Test"}


def test_upsert_tc_embeddings_writes_project_id_metadata(monkeypatch):
    captured = {}

    def _fake_upsert_chunks(collection, items):
        captured["items"] = items
        return len(items)

    monkeypatch.setattr("core.copilot.embeddings.embed_texts", lambda names: [[0.0]] * len(names))
    monkeypatch.setattr("core.copilot.vector_store.upsert_chunks", _fake_upsert_chunks)

    count = _tcsi.upsert_tc_embeddings(
        [{"tc_name": "Validate Invoice Approval Flow"}],
        module="Finance", release="26B", kb_entry_id="kb123", project_id="proj-A",
    )
    assert count == 1
    assert captured["items"][0]["metadata"]["project_id"] == "proj-A"


def test_reindex_kg_test_cases_writes_project_id_metadata(monkeypatch):
    captured = {}

    def _fake_upsert_chunks(collection, items):
        captured["items"] = items
        return len(items)

    monkeypatch.setattr(
        _tcsi, "_load_all_kg_test_cases",
        lambda db_path: [{"id": "tc1", "name": "Validate Invoice Approval Flow",
                           "module": "Finance", "type": "Positive", "release": "26B",
                           "ai_based": False, "project_id": "proj-A"}],
    )
    monkeypatch.setattr("core.copilot.embeddings.embed_texts", lambda names: [[0.0]] * len(names))
    monkeypatch.setattr("core.copilot.vector_store.upsert_chunks", _fake_upsert_chunks)

    count = _tcsi.reindex_kg_test_cases("unused.db")
    assert count == 1
    assert captured["items"][0]["metadata"]["project_id"] == "proj-A"


def test_upsert_tc_embeddings_defaults_to_unattributed(monkeypatch):
    captured = {}

    def _fake_upsert_chunks(collection, items):
        captured["items"] = items
        return len(items)

    monkeypatch.setattr("core.copilot.embeddings.embed_texts", lambda names: [[0.0]] * len(names))
    monkeypatch.setattr("core.copilot.vector_store.upsert_chunks", _fake_upsert_chunks)

    _tcsi.upsert_tc_embeddings(
        [{"tc_name": "Validate Invoice Approval Flow"}], module="Finance", kb_entry_id="kb123",
    )
    assert captured["items"][0]["metadata"]["project_id"] == ""
