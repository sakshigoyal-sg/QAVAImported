"""Importing older QAVA test formats into the canonical Studio format.

Legacy rows are created through their own modules (core/automation_flow_engine.py,
core/automation_object_repository.py, core.database's executable test
definitions) in an isolated temp DB. Covers: full, partial and rejected imports;
original preserved and untouched; AI/KB provenance kept and review required;
no duplicate on re-import; no cross-project import; and a migrated test that
runs PASSED on the QAVA runtime against the local fixture app (not Fusion).
"""
import json

import pytest

import core.automation_flow_engine as flows
import core.automation_object_repository as legacy_objects
import core.database as db
from core.automation_studio import migration, store
from test_automation_studio_e2e import _client, _drain, _explain, _isolated, _setup, fixture_url  # noqa: F401

pytestmark = pytest.mark.anyio


async def _legacy_flow(project_id, user_id, steps, **content):
    f = await flows.create_flow(project_id, "Create requisition", "Procurement", user_id)
    return await flows.create_initial_draft(project_id, f["id"], user_id, steps=steps, **content)


def test_convert_maps_every_legacy_action_and_reports_the_rest():
    src = {"id": 7, "version_number": 3, "status": "ACTIVE", "source": "ai_generated",
           "preconditions": ["User has the Buyer role"],
           "steps": [
               {"action": "navigate", "target": "/fscmUI/faces/FuseWelcome", "value": "", "expected": ""},
               {"action": "click", "target": "css=#create", "source_type": "GROUNDED_AI", "confidence": 0.7, "review_required": True},
               {"action": "fill", "target": "label=Description", "value": "Laptops"},
               {"action": "select", "target": "//select[@name='bu']", "value": "US1"},
               {"action": "search", "target": "placeholder=Search items", "value": "Laptop"},
               {"action": "wait_for", "target": "text=Results"},
               {"action": "assert_text", "target": "#status", "expected": "Approved"},
               {"action": "capture", "target": ""},
               {"action": "click", "target": "Click the Submit button on the requisition page"},
               {"action": "teleport", "target": "x"},
               "garbage"],
           "assertions": [{"type": "text_present", "value": "Requisition Created"}, {"type": "pixel_diff", "value": 3}],
           "test_data_refs": [{"name": "requisition_lines"}], "recovery_policy": {"retry": 1},
           "environment_binding": {"name": "FUSION_TEST"}}
    defn, rep = migration.convert("flow_version", src)
    steps = [n for n in defn["nodes"] if n["type"] == "step"]
    acts = [n["action"] for n in steps]
    assert acts == ["navigate", "click", "fill", "select", "fill", "press_key", "wait_visible", "assert_text",
                    "screenshot", "click", "assert_visible"]
    assert steps[1]["target"]["candidates"] == [{"strategy": "css", "value": "#create"}]
    assert steps[1]["provenance"]["source_type"] == "GROUNDED_AI" and steps[1]["provenance"]["confidence"] == 0.7
    assert steps[3]["target"]["candidates"] == [{"strategy": "xpath", "value": "//select[@name='bu']"}]
    assert steps[7]["value"] == {"kind": "literal", "value": "Approved"} and steps[7]["match"] == "contains"
    assert steps[9]["target"]["candidates"] == [] and "Submit button" in steps[9]["target"]["description"]
    assert rep["result"] == "PARTIAL"
    assert [x["step"] for x in rep["needs_locator"]] == [9]
    assert {x["step"] for x in rep["unsupported"] if "step" in x} == {10, 11}
    assert any("pixel_diff" in json.dumps(x) for x in rep["unsupported"])
    assert {x["field"] for x in rep["not_mapped_fields"]} == {"test_data_refs", "recovery_policy", "environment_binding"}
    assert rep["review_required"] and rep["assertions"] == 2
    todos = [n for n in defn["nodes"] if n.get("todo")]
    assert len(todos) == 3                                 # teleport, garbage, pixel_diff: visible, not dropped
    assert defn["nodes"][0]["type"] == "comment" and "Buyer role" in defn["nodes"][0]["text"]
    assert defn["provenance"]["legacy_source"] == "ai_generated" and defn["provenance"]["legacy_id"] == 7


def test_convert_rejects_malformed_or_empty_and_prose_navigation():
    for bad in ({}, {"steps": "nope"}, {"steps": []}, {"steps": [{"action": "teleport"}]},
                {"steps": [{"action": "navigate", "target": "Navigate to Payables > Invoices"}]}):
        with pytest.raises(migration.MigrationRejected):
            migration.convert("flow_version", bad)
    with pytest.raises(migration.MigrationRejected):
        migration.convert("selenium_ide", {"steps": [{"action": "click"}]})


async def test_full_migration_runs_passed_on_the_qava_runtime(fixture_url):
    owner, h, p, base, env = await _setup(fixture_url)
    obj = await legacy_objects.create_object(p["id"], "User ID field", "Security", "Sign In",
                                             [{"locator_type": "id", "locator_value": "userid"},
                                              {"locator_type": "pixel", "locator_value": "10,20"}], owner["id"])
    v = await _legacy_flow(p["id"], owner["id"], [
        {"action": "navigate", "target": "login.html"},
        {"action": "assert_visible", "target": "label=User ID", "object_id": obj["id"]},
        {"action": "assert_text", "target": "role=heading|Sign In", "value": "Sign In"}], object_refs=[obj["id"]])
    async with _client() as c:
        src = (await c.get(base + "/migration/sources", headers=h)).json()
        assert src["flow_versions"][0]["versions"][0]["id"] == v["id"]
        prev = (await c.post(base + "/migration/preview", headers=h, json={"format": "flow_version", "id": v["id"]})).json()
        assert prev["objects_to_import"][0]["locators_not_mapped"] == ["pixel: 10,20"]
        r = await c.post(base + "/migration/import", headers=h, json={"format": "flow_version", "id": v["id"]})
        assert r.status_code == 201, r.text
        rep = r.json()
        assert rep["objects_imported"][0]["name"] == "User ID field"
        t = (await c.get(base + f"/tests/{rep['test']['id']}", headers=h)).json()
        assert t["origin"] == "migrated" and t["state"] == "DRAFT" and t["errors"] == []
        nodes = t["definition"]["nodes"]
        assert nodes[1]["target"]["candidates"] == [{"strategy": "attribute", "value": "id=userid"}]
        ev = next(e for e in t["events"] if e["event"] == "MIGRATED")
        assert ev["detail"]["original"]["steps"][1]["object_id"] == obj["id"]          # original preserved
        # the legacy version is untouched
        assert (await db.get_flow_version(p["id"], v["id"]))["steps"] == v["steps"]
        # importing again returns the same test
        again = (await c.post(base + "/migration/import", headers=h, json={"format": "flow_version", "id": v["id"]})).json()
        assert again["result"] == "ALREADY_IMPORTED" and again["test"]["id"] == t["id"]
        assert (await c.post(base + f"/tests/{t['id']}/state", headers=h, json={"action": "approve"})).status_code == 200
        run = (await c.post(base + f"/tests/{t['id']}/run", headers=h, json={"environment_id": env["id"]})).json()["run"]
    assert await _drain() == ["PASSED"], _explain(p["id"], run["id"])


async def test_partial_executable_test_import_needs_review_and_cannot_be_approved(fixture_url):
    owner, h, p, base, env = await _setup(fixture_url)
    d = await db.create_executable_test_definition(p["id"], "tc:9", "job-9", "TC-9", [
        {"step_no": 2, "action": "click", "target": "Click Save on the invoice header", "value": "", "expected": "Saved"},
        {"step_no": 1, "action": "navigate", "target": "/invoices", "value": "", "expected": ""},
        {"step_no": 3, "action": "assert_text", "target": "#status", "value": "", "expected": "Validated"}], "FUSION_TEST", owner["id"])
    async with _client() as c:
        rep = (await c.post(base + "/migration/import", headers=h, json={"format": "executable_test", "id": d["id"]})).json()
        assert rep["result"] == "PARTIAL" and rep["needs_locator"][0]["reason"] == "the target is a description, not a locator"
        t = (await c.get(base + f"/tests/{rep['test']['id']}", headers=h)).json()
        assert t["review_status"] == "NEEDS_REVIEW"
        assert [n["action"] for n in t["definition"]["nodes"]] == ["navigate", "click", "assert_text"]   # step_no order
        assert any("element" in e.lower() or "locator" in e.lower() for e in t["errors"]), t["errors"]
        ap = await c.post(base + f"/tests/{t['id']}/state", headers=h, json={"action": "approve"})
        assert ap.status_code == 422                      # quality gates apply to migrated tests unchanged


async def test_rejected_and_cross_project_imports_write_nothing(fixture_url):
    owner, h, p, base, env = await _setup(fixture_url)
    other, ho, po, baseo, envo = await _setup(fixture_url)
    bad = await _legacy_flow(p["id"], owner["id"], [{"action": "teleport", "target": "x"}])
    theirs = await _legacy_flow(po["id"], other["id"], [{"action": "navigate", "target": "login.html"}])
    before = len(store.list_tests(p["id"], "test"))
    async with _client() as c:
        r = await c.post(base + "/migration/import", headers=h, json={"format": "flow_version", "id": bad["id"]})
        assert r.status_code == 422 and "Not imported" in r.json()["detail"]
        assert (await c.post(base + "/migration/preview", headers=h, json={"format": "flow_version", "id": bad["id"]})).json()["result"] == "REJECTED"
        r = await c.post(base + "/migration/import", headers=h, json={"format": "flow_version", "id": theirs["id"]})
        assert r.status_code == 404
        assert (await c.post(base + "/migration/import", headers=h, json={"format": "selenium", "id": 1})).status_code == 422
        src = (await c.get(base + "/migration/sources", headers=h)).json()
        assert all(v["id"] != theirs["id"] for f in src["flow_versions"] for v in f["versions"])
    assert len(store.list_tests(p["id"], "test")) == before
