"""Implementation readiness counts and design extraction coverage, against a throw-away store."""
import json
import re

import pytest

import core.database as _database
import core.settings as _settings
from core import design_extraction as dx
from core import implementation_readiness as ir
from core.config_platform import store

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "ir_review.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await _database.init_db()
    yield


def _requirement(key, field, value, text=None):
    return {"req_key": key, "kind": "config_value", "status": "confirmed", "text": text or f"{field} is {value}",
            "quote": f"{field} must be {value}", "target_object": "Department", "target_field": field,
            "expected_value": value}


def _verified_change(target):
    return store.create_change_request({
        "project_id": 1, "environment_id": 5, "title": "t", "task_code": "PER_MANAGE_DEPARTMENT",
        "operation": "CREATE", "plan_json": json.dumps({"object": "Department", "target": target}),
        "plan_sha256": "x", "state": "VERIFIED", "requested_by": 1})


# ── implementation readiness ─────────────────────────────────────────────────

async def test_a_requirement_is_configured_only_when_the_verified_value_is_the_required_one():
    """Touching the same field with a different value used to count the requirement as done."""
    doc = store.create_document(1, "FDD", "FDD", "1", "f.pdf", "s1", [], 1)
    store.replace_requirements(1, doc["id"], [
        _requirement("R-1", "Location", "London"),
        _requirement("R-2", "Name", "Finance Ops"),
        _requirement("R-3", "SetCode", ""),            # states no value: field presence is enough
    ])
    _verified_change({"Location": "Paris", "Name": "finance  ops", "SetCode": "COMMON"})
    rep = ir.build_report(1)
    assert rep["overall"]["requirements_with_config_values"] == 3
    assert rep["overall"]["requirements_configured_and_verified"] == 2
    configured = {r["field"] for r in rep["traceability"]["requirements_configured"]}
    assert configured == {"Name", "SetCode"}
    assert [r["field"] for r in rep["traceability"]["requirements_without_configuration"]] == ["Location"]


async def test_dates_compare_by_date_not_by_text():
    doc = store.create_document(1, "FDD", "FDD", "1", "f.pdf", "s2", [], 1)
    store.replace_requirements(1, doc["id"], [_requirement("R-1", "EffectiveStartDate", "2026-01-15")])
    _verified_change({"EffectiveStartDate": "2026-01-15T00:00:00.000+00:00"})
    assert ir.build_report(1)["overall"]["requirements_configured_and_verified"] == 1


async def test_readiness_workbook_is_formula_safe_and_formatted():
    from io import BytesIO
    from openpyxl import load_workbook

    doc = store.create_document(1, "FDD", "FDD", "1", "f.pdf", "s3", [], 1)
    store.replace_requirements(1, doc["id"], [
        _requirement("R-1", "Name", "X", text='=HYPERLINK("http://evil.example","x")')])
    wb = load_workbook(BytesIO(ir.to_xlsx(ir.build_report(1))))
    assert "Overall" in wb.sheetnames and "Outstanding" in wb.sheetnames
    texts = []
    for ws in wb.worksheets:
        assert ws.freeze_panes == "A2"
        for row in ws.iter_rows():
            for c in row:
                assert c.data_type != "f", f"{ws.title}!{c.coordinate}"
                if c.value:
                    texts.append(str(c.value))
    assert any("HYPERLINK" in t for t in texts)               # kept as inert text


# ── design extraction ────────────────────────────────────────────────────────

def _units(n_blocks, size):
    return [{"page": i + 1, "section_path": f"Section {i + 1}",
             "text": f"Requirement {i + 1}: Department {i + 1} must be created. " + ("filler words " * (size // 13))}
            for i in range(n_blocks)]


def _block_ids(prompt):
    return [int(b) for b in re.findall(r"\[block (\d+)\]", prompt)]


async def test_a_long_document_is_analysed_in_windows_and_nothing_is_silently_dropped():
    doc = store.create_document(1, "FDD", "Long FDD", "1", "f.pdf", "s4", [], 1)
    units = _units(12, 14000)            # ~170k characters (4 blocks per window): far more than the old 60k cut-off
    prompts = []

    def fake_llm(system, user, purpose, max_tokens):
        prompts.append(user)
        first = _block_ids(user)[0]
        return json.dumps({"requirements": [{
            "block_id": first, "kind": "functional", "status": "proposed", "text": f"R{first}",
            "quote": f"Department {first} must be created", "target_object": "", "target_field": "",
            "expected_value": "", "scope": ""}]})

    result = dx.extract_document(1, doc["id"], units, "FDD", fn=fake_llm)
    assert len(prompts) == 3 and result["blocks_not_analysed"] == 0
    assert result["kept"] == 3
    # every block of the document was shown to the model exactly once
    assert sorted(b for p in prompts for b in _block_ids(p)) == list(range(1, 13))
    assert "PARTIAL" not in store.get_document(1, doc["id"])["extraction_note"]


async def test_text_beyond_the_window_budget_is_reported_as_not_analysed():
    doc = store.create_document(1, "FDD", "Huge FDD", "1", "f.pdf", "s5", [], 1)
    units = _units(dx.MAX_EXTRACTION_WINDOWS * 4 + 8, 14000)            # 4 blocks per window -> 8 windows
    calls = []

    def fake_llm(system, user, purpose, max_tokens):
        calls.append(1)
        return json.dumps({"requirements": []})

    result = dx.extract_document(1, doc["id"], units, "FDD", fn=fake_llm)
    assert len(calls) == dx.MAX_EXTRACTION_WINDOWS
    assert result["blocks_not_analysed"] == 8
    note = store.get_document(1, doc["id"])["extraction_note"]
    assert "PARTIAL: 8 of 32 text blocks were not analysed" in note and "longer than the extraction limit" in note


async def test_a_failure_in_a_later_window_keeps_the_earlier_results_and_says_so():
    doc = store.create_document(1, "FDD", "Flaky FDD", "1", "f.pdf", "s6", [], 1)
    units = _units(6, 25000)
    calls = []

    def fake_llm(system, user, purpose, max_tokens):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("provider exploded")
        return json.dumps({"requirements": [{
            "block_id": 1, "kind": "functional", "status": "proposed", "text": "R1",
            "quote": "Department 1 must be created"}]})

    result = dx.extract_document(1, doc["id"], units, "FDD", fn=fake_llm)
    assert result["kept"] == 1 and result["blocks_not_analysed"] > 0
    assert "extraction failed for part of it" in store.get_document(1, doc["id"])["extraction_note"]


async def test_a_first_window_failure_is_still_a_failed_extraction():
    doc = store.create_document(1, "FDD", "Broken FDD", "1", "f.pdf", "s7", [], 1)

    def fake_llm(system, user, purpose, max_tokens):
        raise RuntimeError("no key")

    result = dx.extract_document(1, doc["id"], _units(2, 100), "FDD", fn=fake_llm)
    assert result["error"] == "RuntimeError"
    assert store.get_document(1, doc["id"])["extraction_state"] == "FAILED"


async def test_model_answers_with_wrong_types_are_coerced_or_dropped_not_a_crash():
    doc = store.create_document(1, "FDD", "Sloppy FDD", "1", "f.pdf", "s8", [], 1)
    units = [{"page": 1, "section_path": "S", "text": "The Pune Campus location is the default for India."}]

    def fake_llm(system, user, purpose, max_tokens):
        return json.dumps({"requirements": [
            {"block_id": 1, "kind": "functional", "status": "proposed", "text": ["a", "b"],
             "quote": ["The Pune Campus", "location is the default"], "target_object": 5},
            {"block_id": 1, "kind": "integration", "status": "proposed", "text": "x",
             "quote": "location is the default for India", "integration": "not an object"},
            "junk", None, 7,
        ]})

    result = dx.extract_document(1, doc["id"], units, "FDD", fn=fake_llm)
    assert result["kept"] >= 1


async def test_readiness_uses_one_scoped_snapshot_even_if_a_check_arrives_mid_read(monkeypatch):
    import sqlite3

    rid = _verified_change({"Name": "Test Department"})
    store.add_check(1, rid, "functional", "Worker assignment", "FAIL", executed=True)
    store.add_check(2, None, "functional", "Other project's result", "PASS", executed=True)

    original_connect = store._repo.connection_sync
    with sqlite3.connect(str(_database.DB_PATH)) as conn:
        assert conn.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"

    opens = []
    writes = []

    class SnapshotConnection(sqlite3.Connection):
        def execute(self, sql, params=()):
            if sql.startswith("SELECT * FROM verification_checks") and not writes:
                with sqlite3.connect(str(_database.DB_PATH), timeout=1) as writer:
                    writer.execute(
                        "INSERT INTO verification_checks "
                        "(project_id, request_id, check_type, subject, status, executed, created_at) "
                        "VALUES (1, ?, 'functional', 'Worker assignment', 'PASS', 1, 100)",
                        (rid,),
                    )
                writes.append(True)
            return super().execute(sql, params)

    def connect(domain):
        opens.append(domain)
        return sqlite3.connect(str(_database.DB_PATH), factory=SnapshotConnection)

    monkeypatch.setattr(store._repo, "connection_sync", connect)
    report = ir.build_report(1)
    assert len(opens) == 1 and writes == [True]
    assert report["overall"]["tests_failed"] == 1
    assert report["overall"]["tests_passed"] == 0
    assert [row["id"] for row in report["traceability"]["changes_not_yet_tested"]] == [rid]
    monkeypatch.setattr(store._repo, "connection_sync", original_connect)
    follow_up = ir.build_report(1)
    assert follow_up["overall"]["tests_passed"] == 1
    assert follow_up["overall"]["tests_failed"] == 0
    assert follow_up["traceability"]["changes_not_yet_tested"] == []
