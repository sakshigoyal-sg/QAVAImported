"""
Customer design-document intelligence (core/design_extraction.py) against the
SYNTHETIC HCM Departments set (evaluation/fixtures/synthetic_hcm_departments).

The LLM is replaced by a canned response (labelled MOCK). What is under test
is the deterministic layer: provenance from blocks, verbatim-quote rejection,
status downgrades, conflict detection across documents, outdated versions and
integration field capture. scripts/run_design_extraction_eval.py scores a real
LLM run against the same gold labels.
"""
import json
from pathlib import Path

import pytest

import core.database as _database
import core.settings as _settings
from core import design_extraction as dx
from core.config_platform import store
from core.document_parser import parse_document_units

FIX = Path(__file__).resolve().parent.parent / "evaluation" / "fixtures" / "synthetic_hcm_departments"
pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "dx.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await _database.init_db()
    yield


def _units(name):
    return parse_document_units(str(FIX / f"{name}.pdf"))


def _block_of(units, needle):
    for i, u in enumerate(units, 1):
        if needle in u["text"]:
            return i
    raise AssertionError(needle)


def _mock_fdd(units):  # MOCK LLM output for the FDD
    b2 = _block_of(units, "Finance Shared Services")
    b3 = _block_of(units, "PeopleCore")
    return {"requirements": [
        {"block_id": b2, "kind": "config_value", "status": "confirmed", "text": "Create department",
         "quote": "A department named Finance Shared Services - IN must be created",
         "target_object": "Department", "target_field": "Name", "expected_value": "Finance Shared Services - IN",
         "scope": "Northwind Meridian India Private Limited"},
        {"block_id": b2, "kind": "config_value", "status": "confirmed", "text": "Set",
         "quote": "Departments in India use the reference data set COMMON.",
         "target_object": "Department", "target_field": "SetCode", "expected_value": "COMMON", "scope": "India"},
        # labelled confirmed, but the quote is an assumption -> must be downgraded
        {"block_id": b2, "kind": "functional", "status": "confirmed", "text": "Location exists",
         "quote": "It is assumed that the Pune Campus location already exists in Oracle Fusion."},
        # labelled confirmed, quote is TBD -> open_question
        {"block_id": b2, "kind": "functional", "status": "confirmed", "text": "Manager timing",
         "quote": "TBD: whether the department manager is assigned at creation or in a later cycle."},
        # paraphrased quote -> rejected
        {"block_id": b2, "kind": "config_value", "status": "confirmed", "text": "Effective date",
         "quote": "Department effective date is 1 December 2026"},
        # cites a block that does not exist -> rejected
        {"block_id": 999, "kind": "functional", "status": "confirmed", "text": "x", "quote": "anything at all"},
        {"block_id": b3, "kind": "integration", "status": "confirmed", "text": "HRIS feed",
         "quote": "Department master data is received from the PeopleCore HRIS through HCM Data Loader every night.",
         "integration": {"name": "HRIS department feed", "source_system": "PeopleCore HRIS",
                         "target_system": "Oracle Fusion HCM", "interface": "HDL", "direction": "inbound",
                         "schedule": "", "endpoint": "", "auth_method": "", "data_mapping": "", "owner": ""}},
    ]}


def _mock_kdd(units):  # MOCK LLM output for the KDD
    b = _block_of(units, "IN_SET")
    return {"requirements": [
        {"block_id": b, "kind": "decision", "status": "confirmed", "text": "India set",
         "quote": "Decision KDD-07-01 (approved): departments for India use the reference data set IN_SET.",
         "target_object": "Department", "target_field": "SetCode", "expected_value": "IN_SET", "scope": "India"},
    ]}


def _mock_tdd(units):  # MOCK LLM output for the TDD
    b1 = _block_of(units, "Schedule")
    b2 = _block_of(units, "Endpoint")
    return {"requirements": [
        {"block_id": b1, "kind": "integration", "status": "confirmed", "text": "Feed",
         "quote": "Interface: HCM Data Loader (HDL) file, direction inbound.",
         "integration": {"name": "HRIS department feed", "source_system": "PeopleCore HRIS",
                         "target_system": "Oracle Fusion HCM", "interface": "HDL", "direction": "inbound",
                         "schedule": "daily at 02:00 IST"}},
        {"block_id": b2, "kind": "integration", "status": "open_question", "text": "Endpoint",
         "quote": "Endpoint: not yet provided by the HRIS team.",
         "integration": {"name": "HRIS department feed", "source_system": "PeopleCore HRIS",
                         "target_system": "Oracle Fusion HCM", "interface": "HDL",
                         "data_mapping": "HRIS Org Unit Code maps to Department Name",
                         "endpoint": "not yet provided", "auth_method": "to be confirmed",
                         "owner": "Integration team, Northwind IT"}},
    ]}


def _load(project_id, name, doc_type, version, mock):
    units = _units(name)
    doc = store.create_document(project_id, doc_type, f"{name.upper()} doc", version, f"{name}.pdf",
                                f"sha-{name}-{version}", units, uploaded_by=1)
    return dx.extract_document(project_id, doc["id"], units, doc_type,
                               fn=lambda *a: json.dumps(mock(units)))


async def test_provenance_rejection_and_status_downgrades():
    out = _load(1, "fdd", "FDD", "1.2", _mock_fdd)
    assert out["kept"] == 5 and out["rejected"] == 2
    rows = {r["text"]: r for r in store.list_requirements(1)}
    assert rows["Create department"]["page"] == 2
    assert rows["Create department"]["section_path"] == "2. Department Requirements"
    assert rows["Location exists"]["status"] == "assumption"
    assert "downgraded" in rows["Location exists"]["status_note"]
    assert rows["Manager timing"]["status"] == "open_question"
    assert "Effective date" not in rows


async def test_cross_document_conflict_and_resolution_by_new_version():
    _load(1, "fdd", "FDD", "1.2", _mock_fdd)
    _load(1, "kdd", "KDD", "1.0", _mock_kdd)
    sets = [r for r in store.list_requirements(1) if r["target_field"] == "SetCode"]
    assert len(sets) == 2 and {r["status"] for r in sets} == {"conflict"}
    assert len({r["conflict_group"] for r in sets}) == 1 and sets[0]["conflict_group"]
    # another project never sees these rows
    assert store.list_requirements(2) == []


async def test_older_version_rows_become_outdated():
    _load(1, "fdd", "FDD", "1.1", _mock_fdd)
    units = _units("fdd")
    doc = store.create_document(1, "FDD", "FDD doc", "1.2", "fdd.pdf", "sha-newer", units, uploaded_by=1)
    dx.extract_document(1, doc["id"], units, "FDD", fn=lambda *a: json.dumps(_mock_fdd(units)))
    by_doc = {}
    for r in store.list_requirements(1):
        by_doc.setdefault(r["document_version"], set()).add(r["status"])
    assert by_doc["1.1"] == {"outdated"}
    assert "outdated" not in by_doc["1.2"]


async def test_integration_fields_merge_across_documents():
    _load(1, "fdd", "FDD", "1.2", _mock_fdd)
    _load(1, "tdd", "TDD", "0.9", _mock_tdd)
    merged = dx.consolidated_integrations(1)
    assert len(merged) == 1
    m = merged[0]
    assert m["schedule"] == "daily at 02:00 IST"
    assert m["endpoint"] == "MISSING" and m["auth_method"] == "MISSING"
    assert m["status"] == "DESIGN_INFORMATION_MISSING"
    assert set(m["missing_fields"]) == {"endpoint", "auth_method"}
    assert m["connectivity_status"] == "NOT_EXECUTED"


async def test_llm_failure_is_reported_not_faked():
    units = _units("fdd")
    doc = store.create_document(1, "FDD", "FDD", "1", "fdd.pdf", "sha-x", units, uploaded_by=1)

    def boom(*a):
        raise RuntimeError("provider down")
    out = dx.extract_document(1, doc["id"], units, "FDD", fn=boom)
    assert out["kept"] == 0 and out["error"] == "RuntimeError"
    assert store.get_document(1, doc["id"])["extraction_state"] == "FAILED"
    assert store.list_requirements(1) == []


async def test_traceability_chain_lands_in_the_knowledge_graph():
    _load(1, "fdd", "FDD", "1.2", _mock_fdd)
    from core.knowledge_graph.graph import KnowledgeGraph
    from core.config_platform.kg_sync import sync_design
    out = sync_design(1)
    assert out["ok"] and out["edges"] > 0
    from core.knowledge_graph.entity_types import EntityType
    kg = KnowledgeGraph()
    docs = kg.find_entities(entity_type=EntityType.DOCUMENT, project_id="1")
    items = kg.find_entities(entity_type=EntityType.CONFIG_ITEM, project_id="1")
    assert any("Organisation" in d["name"] or "FDD" in d["name"] for d in docs)
    assert any(i["name"].startswith("Department.Name") for i in items)
