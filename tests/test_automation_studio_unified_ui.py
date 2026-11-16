"""Unified automation in the real SPA: API connections under Environments, the
API step editor in the Flow Builder, and the stored request/response of an API
step in the run result. Fixture stub API only; never Oracle Fusion."""
import asyncio
import os

import pytest

from core.automation_studio import store, worker
from core.database import create_project

from test_automation_studio_ui import HAVE_PW, Studio, _api, _user, needs_browser, qava  # noqa: F401
from test_automation_studio_unified import _NoBrowser, stub_api  # noqa: F401

if HAVE_PW:
    from playwright.sync_api import sync_playwright

pytestmark = pytest.mark.anyio
SHOTS = os.environ.get("QAVA_UI_SHOTS", "")


def _shot(page, name):
    if SHOTS:
        page.screenshot(path=os.path.join(SHOTS, name), full_page=False)


@needs_browser
async def test_api_steps_connections_and_run_evidence_in_the_ui(qava, stub_api):
    owner, token = await _user("project_admin")
    proj = await create_project(owner["id"], "Unified UI", "Client", ["AP"])
    pid = proj["id"]
    P = f"/api/studio/projects/{pid}"
    with _api(qava, token) as c:
        env = c.post(P + "/environments", json={"name": "Fixture TEST", "base_url": stub_api, "auth_type": "none",
                                                "tier": "TEST"}).json()
        assert c.put(P + "/secrets", json={"name": "erp_pw", "value": "Pa55-word-XYZ"}).status_code == 200
        E = P + f"/environments/{env['id']}/connections"
        assert c.post(E, json={"name": "erp", "kind": "fusion_rest", "base_url": stub_api + "/api", "auth_type": "basic",
                               "username": "svc", "secret_name": "erp_pw"}).status_code == 201
        defn = {"schema": "qava.flow/1", "application": "generic_web", "parameters": [], "nodes": [
            {"id": "ui1", "type": "step", "action": "fill", "value": {"kind": "literal", "value": "INV-1"},
             "target": {"candidates": [{"strategy": "label", "value": "Invoice number"}], "description": "Invoice number"}},
            {"id": "api1", "type": "step", "action": "api_request",
             "params": {"connection": "erp", "method": "GET", "path": "/invoices/1"}},
            {"id": "sav1", "type": "step", "action": "extract_response", "variable": "inv_id",
             "params": {"source": "json", "path": "Id"}},
            {"id": "chk1", "type": "step", "action": "assert_response", "match": "equals",
             "value": {"kind": "literal", "value": "APPROVED"}, "params": {"source": "json", "path": "Status"}},
            {"id": "ui2", "type": "step", "action": "fill", "value": {"kind": "literal", "value": "${inv_id}"},
             "target": {"candidates": [{"strategy": "label", "value": "Reference"}], "description": "Reference"}}]}
        tid = c.post(P + "/tests", json={"name": "Invoice UI and API", "kind": "test", "application": "generic_web",
                                         "definition": defn}).json()["id"]
        rid = c.post(P + f"/tests/{tid}/run", json={"environment_id": env["id"]}).json()
        rid = rid.get("id") or rid["run"]["id"]
    run = store.claim_next_run("ui-worker", ("local",))
    assert worker.execute_run(run, "ui-worker", driver_factory=lambda **kw: _NoBrowser(**kw)) == "PASSED"
    await asyncio.to_thread(_ui, qava, token, tid, rid, env["id"])
    with _api(qava, token) as c:
        names = [x["name"] for x in c.get(P + f"/environments/{env['id']}/connections").json()["connections"]]
        assert sorted(names) == ["erp", "oic-monitor"]


def _ui(base, token, tid, rid, env_id):
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        page = br.new_page(viewport={"width": 1440, "height": 900})
        ui = Studio(page, base)
        ui.open(token)

        # run result: the API step shows its request and response, credentials masked
        ui.go("runs", rid)
        page.wait_for_selector(".st-api summary")
        body = page.inner_text("#st-body")
        assert "Call API GET /invoices/1 (erp)" in body and "Save API json Id" in body
        page.click(".st-api summary")
        api = page.inner_text(".st-api")
        assert "GET" in api and "/api/invoices/1" in api and "200" in api and '"Status": "APPROVED"' in api
        assert "Pa55-word-XYZ" not in page.content() and "••••••" in api
        _shot(page, "run-api-step.png")

        # Flow Builder: API actions are in the library; the step editor edits the request
        ui.go("builder", tid)
        try:
            page.wait_for_selector(".fb2-palette", timeout=8000)
        except Exception:
            raise AssertionError(f"builder did not render: errors={ui.errors} body={page.inner_text('#st-body')[:600]!r}")
        lib = page.inner_text(".fb2-palette")
        for label in ("Call API (REST / SOAP)", "Verify API response", "Save API value to variable", "Wait until (poll)",
                      "Wait for new window", "Switch to window"):
            assert label in lib, label
        page.evaluate("() => { st.ed.sel = 'api1'; fbRender(); }")
        page.wait_for_selector("#fbi-apath")
        assert page.input_value("#fbi-apath") == "/invoices/1"
        insp = page.inner_text(".fb2-inspector") if page.query_selector(".fb2-inspector") else page.inner_text("#st-body")
        assert "API connection" in insp and "Send test request" in insp
        page.fill("#fbi-apath", "/invoices/2")
        assert page.evaluate("() => st.ed.defn.nodes[1].params.path") == "/invoices/2" and page.evaluate("() => st.ed.dirty")
        _shot(page, "builder-api-step.png")
        # send a real test request and build a check from the response
        page.click("button:has-text('Send test request')")
        page.wait_for_selector(".st-api-leaf")
        assert "Status" in page.inner_text(".st-api-leaves")
        _shot(page, "builder-api-response.png")
        page.click(".st-api-leaf:has-text('Status') button:has-text('Check')")
        page.click("#st-modal button:has-text('Close')")
        added = page.evaluate("() => st.ed.defn.nodes[2]")
        assert added["action"] == "assert_response" and added["params"]["path"] == "Status" and added["value"]["value"] == "APPROVED"
        # a wait-until block from the library
        page.evaluate("() => { st.ed.sel = null; fbAppend('@until'); }")
        last = page.evaluate("() => st.ed.defn.nodes[st.ed.defn.nodes.length - 1]")
        assert last["type"] == "loop" and last["mode"] == "until"
        page.evaluate("() => { st.ed.dirty = false; }")

        # Environments: the connection is listed; add another through the form
        ui.go("environments")
        page.wait_for_selector(f"#st-env-conns-{env_id} table")
        assert "Oracle Fusion REST" in page.inner_text(f"#st-env-conns-{env_id}")
        page.click(f"#st-env-conns-{env_id} button:has-text('Add API connection')")
        page.fill("#cn-name", "oic-monitor")
        page.select_option("#cn-kind", "oic")
        page.fill("#cn-url", page.evaluate("() => st.envs[0].base_url") + "/ic/api")
        page.select_option("#cn-auth", "basic")
        page.fill("#cn-user", "svc")
        page.select_option("#cn-secret", "erp_pw")
        _shot(page, "env-connection-form.png")
        page.click("#st-modal button:has-text('Save connection')")
        page.wait_for_selector(f"#st-env-conns-{env_id} td:has-text('oic-monitor')")
        _shot(page, "env-connections.png")
        assert not ui.errors, ui.errors
        br.close()
