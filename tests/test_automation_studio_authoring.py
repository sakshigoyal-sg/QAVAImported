"""Automation Studio Phase 2: the connected authoring workflow.

Record (real QAVA Recorder extension) -> preview, edit, remove and reorder the
captured steps in the Studio -> save as a test -> Test Repository (search, sort,
folders, detail with suites and runs) -> Flow Builder (add an assertion, promote
its locator to the Object Repository, save, reopen) -> run on the Playwright
runtime -> genuine step results and screenshots in the Execution Centre.

Plus: versioning, delete permissions and guards, invalid locators, failed
assertions, and project isolation.

Isolation: isolated QAVA server (uvicorn, temp DB, temp evidence) and the local
fixture application in tests/fixtures/studio_app/ (NOT Oracle Fusion). The
fixture's synthetic test user is the only credential used.
"""
import asyncio
import json
from pathlib import Path

import pytest

import core.database as _database
from core.automation_studio import store
from core.database import add_project_member, create_project

from test_automation_studio_recorder import _test_copy
from test_automation_studio_ui import (HAVE_PW, Studio, _api, _drain_until_idle, _reviewer, _submit_and_approve,  # noqa: F401
                                       _user, fixture_url, qava)

pytestmark = pytest.mark.anyio
needs_browser = pytest.mark.skipif(not HAVE_PW, reason="playwright not installed (pip install -r requirements-worker.txt)")
PASSWORD = "Fixture-Pass-1"     # tests/fixtures/studio_app/login.html's synthetic test user
lit = lambda v: {"kind": "literal", "value": v}
loc = lambda s, v: {"candidates": [{"strategy": s, "value": v}]}


async def _project(name="Authoring"):
    owner, token = await _user("project_admin")
    proj = await create_project(owner["id"], name, "Client", ["AP"])
    return owner, token, proj, f"/api/studio/projects/{proj['id']}"


def _env(c, P, url):
    r = c.post(P + "/environments", json={"name": "Fixture DEV", "application_type": "oracle_fusion", "tier": "DEV",
                                          "base_url": url, "credential_username": "tester", "password": PASSWORD,
                                          "login_profile": {"start_path": "login.html"}})
    assert r.status_code == 201, r.text
    return r.json()


# ── The whole journey, with the real extension and the Studio UI ─────────────

@needs_browser
async def test_record_preview_edit_save_build_and_run_journey(qava, fixture_url, tmp_path):
    owner, token, proj, P = await _project("Journey")
    with _api(qava, token) as c:
        env = _env(c, P, fixture_url)                                                    # 1. environment
        sess = c.post(P + "/recorder/sessions", json={"environment_id": env["id"], "name": "Create invoice"}).json()
    ext = _test_copy(tmp_path)
    out = {}
    await asyncio.to_thread(_record_with_extension, qava, fixture_url, sess["pairing_code"], ext, tmp_path / "profile", out)
    if out.get("error"):
        pytest.fail(out["error"], pytrace=False)

    # 4. the captured steps, as QAVA normalised them (canonical, password as a secret reference)
    with _api(qava, token) as c:
        live = c.get(P + f"/recorder/sessions/{sess['id']}").json()
    labels = [s["label"] for s in live["steps"]]
    assert live["session"]["status"] == "RECORDING" and live["events"] >= 8, live["events"]
    assert live["steps"][0]["action"] == "navigate"
    assert any(s["secret"] for s in live["steps"]) and PASSWORD not in json.dumps(live)
    assert any(s["action"] == "oracle_fusion.select_lov" for s in live["steps"]), labels
    assert all(s["element"]["fragility"]["level"] for s in live["steps"] if s.get("element"))

    # 4-5. preview, edit, remove, reorder and save in the Studio UI
    await asyncio.to_thread(_studio_preview_and_save, qava, token, sess["id"], out)
    if out.get("error"):
        pytest.fail(out["error"], pytrace=False)
    tid = out["test_id"]

    with _api(qava, token) as c:
        # 6. retrieve it from the Test Repository: search, folder, sort, detail
        found = c.get(P + "/tests", params={"q": "Create invoice", "sort": "name"}).json()
        assert [t["id"] for t in found["tests"]] == [tid]
        t = c.get(P + f"/tests/{tid}").json()
        nodes = t["definition"]["nodes"]
        assert t["origin"] == "recorded" and t["definition"]["schema"] == "qava.flow/1" and t["latest_version"] >= 1
        assert not any((n.get("target") or {}).get("description") == "OK" for n in nodes), "the removed OK click is still there"
        submit = next(n for n in nodes if n.get("description") == "Submit the invoice")
        assert submit["mutating"] is True and submit["target"].get("object_id"), submit
        assert all("object_id" in (n.get("target") or {"object_id": 0}) for n in nodes if n.get("type") == "step"), \
            "recorded elements must be stored as repository objects"
        objs = c.get(P + "/objects").json()["objects"]
        assert objs and all(o["candidates"] for o in objs)
        assert t["suites"] == [] and t["recent_runs"] == [] and t["delete_blockers"] == []
        assert PASSWORD not in json.dumps(t)
        # the recorded password becomes a project secret (Test Data), never a typed value in a step
        assert c.put(P + "/secrets", json={"name": "password", "value": PASSWORD}).status_code == 200

    # 7-11. Flow Builder: add a verification, promote its locator to an object,
    # save, reopen, run on the Playwright runtime and read the real result
    await asyncio.to_thread(_builder_edit_save_reopen_run, qava, token, tid, env["id"], out)
    if out.get("error"):
        pytest.fail(out["error"], pytrace=False)
    statuses = await asyncio.to_thread(_drain_until_idle)
    with _api(qava, token) as c:
        run = c.get(P + f"/runs/{out['run_id']}").json()
        assert statuses == ["PASSED"], [(s["path"], s["action"], s["status"], s["message"][:140]) for s in run["steps"]]
        assert run["test_version"] == out["version"] and run["summary"]["assertions_passed"] >= 1
        check = next(s for s in run["steps"] if s.get("node_id") == out["check_node"])
        assert check["status"] == "PASSED" and check["actual"] == "Validated" and check["is_assertion"]
        shots = [s["screenshot"] for s in run["steps"] if s.get("screenshot")]
        assert shots
        img = c.get(P + f"/runs/{run['id']}/evidence/{shots[-1]}")
        assert img.status_code == 200 and img.content[:2] == b"\xff\xd8"
        assert PASSWORD not in json.dumps(run)
        # Execution Centre -> Test Repository: the test now shows the run
        t = c.get(P + f"/tests/{tid}").json()
        assert t["recent_runs"][0]["id"] == run["id"] and t["recent_runs"][0]["status"] == "PASSED"
        assert any("execution history" in b for b in t["delete_blockers"])
        assert c.delete(P + f"/tests/{tid}").status_code == 409
        listed = c.get(P + "/tests").json()["tests"]
        assert next(x for x in listed if x["id"] == tid)["last_run"]["status"] == "PASSED"
    # the credential never reached the database
    assert PASSWORD.encode() not in Path(_database.DB_PATH).read_bytes()
    # 11. the Execution Centre shows the real result, its steps and its screenshots
    await asyncio.to_thread(_view_run_in_ui, qava, token, out["run_id"], out)
    if out.get("error"):
        pytest.fail(out["error"], pytrace=False)
    page_text = out["run_page"]
    assert "Passed" in page_text and "Verify text" in page_text and "screenshot" in page_text.lower(), page_text[:600]
    assert out["images"] and all(w > 0 for w, _ in out["images"])


def _record_with_extension(qava, fx, code, ext, profile, out):
    """Pair the real extension, record a process in the fixture app, leave the recording open."""
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(str(profile), channel="chromium", headless=True,
                                                        args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker", timeout=15000)
            ext_id = sw.url.split("/")[2]
            app = ctx.new_page()
            app.goto(fx + "/login.html")
            panel = ctx.new_page()
            panel.goto(f"chrome-extension://{ext_id}/panel.html")
            panel.fill("#qava", qava)
            panel.fill("#code", code)
            panel.click("#b-connect")
            panel.wait_for_selector("#v-ready:not([hidden])", timeout=15000)
            started = panel.evaluate("""async (fx) => { const t = (await chrome.tabs.query({})).find(x => x.url.startsWith(fx));
                return await new Promise((res) => chrome.runtime.sendMessage({type: 'start', tabId: t.id}, res)); }""", fx)
            assert started == {"ok": True}, started
            app.bring_to_front()
            app.wait_for_selector("#__qava_badge", timeout=10000)                       # 2. recording started
            app.fill("#userid", "tester")                                                 # 3. interactions
            app.fill("#password", PASSWORD)
            app.click("#btnActive")
            app.wait_for_url("**/home.html")
            app.wait_for_selector("#__qava_badge", timeout=10000)
            app.click("button[aria-label='Navigator']")
            app.click("a:has-text('Invoices')")
            app.wait_for_url("**/invoice.html")
            app.wait_for_selector("#__qava_badge", timeout=10000)
            app.type("#pt1\\:r1\\:0\\:it1\\:\\:content", "Ac", delay=60)
            app.click("[role=option]:has-text('Acme Corporation')")
            app.fill("#pt1\\:r1\\:0\\:it2\\:\\:content", "250")
            app.select_option("#bu", "US1")
            app.click("#pt1\\:r1\\:0\\:cb1")
            app.wait_for_selector("#dlg[open]")
            app.click("#dlg button:has-text('OK')")
            # wait until the extension's outbox has delivered everything, including the
            # last action (the dialog's OK click): a step count alone can be reached first
            panel.wait_for_function("() => { const ls = [...document.querySelectorAll('#steps li.step .label')]; "
                                    "return ls.length >= 9 && ls.some((l) => /\\bOK\\b/.test(l.textContent)); }",
                                    timeout=20000)
            ctx.close()
    except Exception:
        import traceback
        out["error"] = traceback.format_exc()


def _studio_preview_and_save(base, token, session_id, out):
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch()
            page = br.new_page(viewport={"width": 1400, "height": 950})
            ui = Studio(page, base)
            ui.open(token)
            ui.go("record")
            page.click("#st-body a:has-text('Show it')")
            page.wait_for_selector("#st-rec-steps li[data-step]", timeout=15000)
            rows = lambda: page.eval_on_selector_all("#st-rec-steps li[data-step]", "xs => xs.map(x => [x.dataset.step, x.innerText])")
            before = rows()
            # remove the dialog's OK click
            ok_id = next(i for i, t in before if "OK" in t.split("\n")[0])
            page.click(f"#st-rec-steps li[data-step='{ok_id}'] button[aria-label='Remove step']")
            page.wait_for_function("(id) => !document.querySelector(`#st-rec-steps li[data-step='${id}']`)", arg=ok_id, timeout=10000)
            # reorder: move step 2 down, then back up; the order is saved on the server each time
            second = rows()[1][0]
            page.click(f"#st-rec-steps li[data-step='{second}'] button[aria-label='Move down']")
            page.wait_for_function("(id) => document.querySelectorAll('#st-rec-steps li[data-step]')[2].dataset.step === id", arg=second, timeout=10000)
            page.click(f"#st-rec-steps li[data-step='{second}'] button[aria-label='Move up']")
            page.wait_for_function("(id) => document.querySelectorAll('#st-rec-steps li[data-step]')[1].dataset.step === id", arg=second, timeout=10000)
            # edit: describe the Submit click (and confirm it changes data)
            sub_id = next(i for i, t in rows() if "Submit" in t.split("\n")[0])
            page.click(f"#st-rec-steps li[data-step='{sub_id}'] button[aria-label='Edit step']")
            page.fill("#rec-ed-desc", "Submit the invoice")
            page.check("#rec-ed-mut")
            ui.modal_click("Apply")
            page.wait_for_function("(id) => /Submit the invoice/.test(document.querySelector(`#st-rec-steps li[data-step='${id}']`).innerText)",
                                   arg=sub_id, timeout=10000)
            assert len(rows()) == len(before) - 1
            # 5. stop and save as a test case in the project; it opens in the Flow Builder
            page.fill("#st-rec-save-name", "Create invoice (recorded)")
            page.click("#st-body button:has-text('Stop & save test')")
            page.wait_for_selector("#fb-canvas .qfc-start", timeout=20000)
            out["test_id"] = page.evaluate("st.ed.test.id")
            assert not ui.errors, ui.errors
            br.close()
    except Exception:
        import traceback
        out["error"] = traceback.format_exc()


def _builder_edit_save_reopen_run(base, token, tid, env_id, out):
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch()
            page = br.new_page(viewport={"width": 1400, "height": 950})
            ui = Studio(page, base)
            ui.open(token)
            # 6-7. Test Repository -> open in the Flow Builder
            ui.go("tests")
            page.fill("#st-repo-q", "Create invoice")
            page.press("#st-repo-q", "Enter")
            page.wait_for_selector("#st-body tr.click:has-text('Create invoice (recorded)')")
            page.select_option("#st-repo-sort", "name")
            page.wait_for_selector("#st-body tr.click:has-text('Create invoice (recorded)')")
            page.click("#st-body tr.click:has-text('Create invoice (recorded)')")
            page.wait_for_selector("#fb-canvas .qfc-start", timeout=20000)
            n0 = page.evaluate("st.ed.defn.nodes.length")
            v0 = page.evaluate("st.ed.test.latest_version")
            # 8. add a verification at the end: Verify text on the invoice status
            page.evaluate("fbSelect(null)")
            page.dblclick(".fb2-pi[data-new='assert_text']")
            assert page.evaluate("st.ed.defn.nodes.length") == n0 + 1
            page.click("#fb-inspector button:has-text('+ Locator')")
            page.select_option("#fb-inspector .fb2-cand select", "test_id")
            page.fill("#fb-inspector .fb2-cand input", "invoice-status")
            page.fill("#fbt-desc", "Invoice status")
            page.fill("#fbv-value", "Validated")
            # promote the locator to a reusable repository object
            page.click("#fb-save-object")
            page.wait_for_function("() => /Object Repository|existing object/.test(document.getElementById('st-msg').innerText)", timeout=10000)
            check = page.evaluate("st.ed.defn.nodes[st.ed.defn.nodes.length - 1]")
            assert check["action"] == "assert_text" and check["target"].get("object_id"), check
            out["check_node"] = check["id"]
            # 9. save a new version, then reopen it from the repository
            page.click("#fb-save")
            page.wait_for_selector(".ui-dialog .field-input")
            page.fill(".ui-dialog .field-input", "Added the status check")
            page.click(".ui-dialog button.btn-primary")
            page.wait_for_function(f"() => /Saved version {v0 + 1}/.test(document.getElementById('st-msg').innerText)", timeout=15000)
            ui.go("tests")
            page.click("#st-body tr.click:has-text('Create invoice (recorded)')")
            page.wait_for_selector("#fb-canvas .qfc-start", timeout=20000)
            again = page.evaluate("st.ed.defn.nodes[st.ed.defn.nodes.length - 1]")
            assert again["id"] == out["check_node"] and again["value"] == lit("Validated")
            assert page.evaluate("st.ed.test.latest_version") == v0 + 1 and page.inner_text("#fb-dirty") == "Saved"
            assert page.evaluate("st.ed.test.errors") == [], page.evaluate("st.ed.test.errors")
            out["version"] = v0 + 1
            # 10. execute it from the Flow Builder on the Playwright runtime
            page.click("#st-body button:has-text('▶ Run')")
            page.select_option("#fbr-env", str(env_id))
            ui.modal_click("▶ Run")
            page.wait_for_function("() => st.area === 'runs' && /Run #\\d+/.test(document.getElementById('st-body').innerText)", timeout=15000)
            out["run_id"] = page.evaluate("st.runId || Number((document.getElementById('st-body').innerText.match(/Run #(\\d+)/) || [])[1])")
            assert not ui.errors, ui.errors
            br.close()
    except Exception:
        import traceback
        out["error"] = traceback.format_exc()


def _view_run_in_ui(base, token, run_id, out):
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch()
            page = br.new_page(viewport={"width": 1400, "height": 950})
            ui = Studio(page, base)
            ui.open(token)
            ui.go("runs", run_id)
            page.wait_for_function("() => /Evidence/.test(document.getElementById('st-body').innerText)", timeout=20000)
            page.wait_for_function("() => [...document.querySelectorAll('#st-body img')].some(i => i.naturalWidth > 0)", timeout=20000)
            out["run_page"] = page.inner_text("#st-body")
            out["images"] = page.eval_on_selector_all("#st-body img", "xs => xs.map(i => [i.naturalWidth, i.naturalHeight])")
            assert not ui.errors, ui.errors
            br.close()
    except Exception:
        import traceback
        out["error"] = traceback.format_exc()


# ── Repository: versions, sort, folders, delete permissions and guards ───────

async def test_versions_sorting_and_delete_rules(qava, fixture_url):
    owner, token, proj, P = await _project("Repo rules")
    viewer, vtoken = await _user("viewer")
    analyst, atoken = await _user("analyst")
    await add_project_member(proj["id"], viewer["id"], "viewer", owner["id"])
    await add_project_member(proj["id"], analyst["id"], "analyst", owner["id"])
    reviewer = await _reviewer(qava, proj, owner)
    nodes = [{"id": "a", "type": "step", "action": "navigate", "value": lit("login.html")},
             {"id": "b", "type": "step", "action": "assert_visible", "target": loc("label", "User ID")}]
    with _api(qava, token) as c:
        env = _env(c, P, fixture_url)
        made = {}
        for name, folder in (("Charlie", "Payables"), ("Alpha", "Payables"), ("Bravo", "Receivables")):
            r = c.post(P + "/tests", json={"name": name, "folder": folder, "definition": {"nodes": nodes}})
            assert r.status_code == 201
            made[name] = r.json()
        # sort, folder, search
        names = lambda **q: [t["name"] for t in c.get(P + "/tests", params=q).json()["tests"]]
        assert names(sort="name") == ["Alpha", "Bravo", "Charlie"]
        assert names(sort="name", order="desc") == ["Charlie", "Bravo", "Alpha"]
        assert names(sort="key") == ["Charlie", "Alpha", "Bravo"]                       # TC-0001..3
        assert names(sort="name", folder="Payables") == ["Alpha", "Charlie"]
        assert names(q="Brav") == ["Bravo"]
        assert c.get(P + "/tests", params={"sort": "bogus"}).status_code == 422
        f = c.get(P + "/tests").json()
        assert f["folders"] == ["Payables", "Receivables"] and f["folder_counts"] == {"Payables": 2, "Receivables": 1}

        # versions: every save is a new immutable version; history and compare
        a = made["Alpha"]
        r = c.post(P + f"/tests/{a['id']}/versions", json={"definition": {"nodes": nodes + [
            {"id": "c", "type": "step", "action": "assert_visible", "target": loc("label", "Password")}]}, "change_note": "Check the password field"})
        assert r.status_code == 201, r.text
        detail = c.get(P + f"/tests/{a['id']}").json()
        assert detail["latest_version"] == 2 and [v["version"] for v in detail["versions"]] == [2, 1]
        assert detail["versions"][0]["change_note"] == "Check the password field" and detail["assertions"] == 2
        v1 = c.get(P + f"/tests/{a['id']}/versions/1").json()
        assert len(v1["definition"]["nodes"]) == 2
        cmp_ = c.get(P + f"/tests/{a['id']}/compare", params={"a": 1, "b": 2})
        assert cmp_.status_code == 200

        # duplicate
        dup = c.post(P + f"/tests/{made['Bravo']['id']}/duplicate").json()
        assert dup["id"] != made["Bravo"]["id"] and dup["latest_version"] == 1

        # a run, a suite and an approval each block deletion
        run = c.post(P + f"/tests/{made['Charlie']['id']}/run", json={"environment_id": env["id"]}).json()["run"]
        c.post(P + f"/runs/{run['id']}/cancel")
        suite = c.post(P + "/suites", json={"name": "Smoke", "members": [{"test_id": made["Bravo"]["id"], "order": 1}]}).json()
        assert _submit_and_approve(c, reviewer, P, a["id"]).status_code == 200      # VAPT-023: a second approver
        for name, why in (("Charlie", "execution history"), ("Bravo", "suite(s) Smoke"), ("Alpha", "approved")):
            r = c.delete(P + f"/tests/{made[name]['id']}")
            assert r.status_code == 409 and why in r.json()["detail"], (name, r.text)
            assert "Retire it instead" in r.json()["detail"]
        assert c.get(P + f"/tests/{made['Bravo']['id']}").json()["suites"] == [{"id": suite["id"], "name": "Smoke"}]
        sys_comp = next(x for x in c.get(P + "/tests", params={"kind": "component"}).json()["tests"] if x["is_system"])
        assert c.delete(P + f"/tests/{sys_comp['id']}").status_code == 409

    # a viewer cannot delete; an analyst (author) can delete an unused, never-run draft
    with _api(qava, vtoken) as v:
        assert v.delete(P + f"/tests/{dup['id']}").status_code == 403
    _, otoken, _, P2 = await _project("Other")
    with _api(qava, otoken) as o:
        assert o.delete(P + f"/tests/{dup['id']}").status_code == 404                    # another project
        assert o.get(P2 + f"/tests/{dup['id']}").status_code == 404
    with _api(qava, atoken) as an:
        r = an.delete(P + f"/tests/{dup['id']}")
        assert r.status_code == 200 and r.json()["deleted"] is True
        assert an.get(P + f"/tests/{dup['id']}").status_code == 404
        assert dup["id"] not in [t["id"] for t in an.get(P + "/tests").json()["tests"]]
        # its key is never reused
        nxt = an.post(P + "/tests", json={"name": "After delete", "definition": {"nodes": nodes}}).json()
        assert nxt["test_key"] != dup["test_key"]
    # the deleted test's versions and events are kept for audit
    assert store.list_versions(proj["id"], dup["id"]) and store.list_test_events(proj["id"], dup["id"])[0]["event"] == "DELETED"


# ── Recording preview edits from the Studio, and safe handling ───────────────

async def test_studio_preview_edits_and_unidentified_elements(qava, fixture_url):
    owner, token, proj, P = await _project("Preview")
    with _api(qava, token) as c:
        env = _env(c, P, fixture_url)
        sess = c.post(P + "/recorder/sessions", json={"environment_id": env["id"], "name": "Preview"}).json()
    # the extension claims the session and sends events (the same API it uses)
    import httpx
    claim = httpx.post(qava + "/api/studio/recorder/claim", json={"pairing_code": sess["pairing_code"]}).json()
    rh = {"Authorization": f"Bearer {claim['token']}"}
    events = [
        {"seq": 1, "type": "navigate", "url": f"{fixture_url}/invoice.html", "title": "Create Invoice"},
        {"seq": 2, "type": "input", "url": f"{fixture_url}/invoice.html", "value": "250",
         "element": {"tag": "input", "role": "textbox", "label": "Amount", "attributes": {"data-oj-subid": "invoice-amount"}}},
        {"seq": 3, "type": "click", "url": f"{fixture_url}/invoice.html",
         "element": {"tag": "div", "role": "", "name": "", "text": "", "attributes": {}}},           # nothing to identify it by
        {"seq": 4, "type": "click", "url": f"{fixture_url}/invoice.html",
         "element": {"tag": "button", "role": "button", "name": "Submit", "attributes": {"id": "pt1:r1:0:cb1"}}},
    ]
    r = httpx.post(qava + "/api/studio/recorder/events", headers=rh, json={"events": events})
    assert r.status_code == 200, r.text
    with _api(qava, token) as c:
        live = c.get(P + f"/recorder/sessions/{sess['id']}").json()
        ids = [s["id"] for s in live["steps"]]
        assert len(ids) == 4, live["steps"]
        weak = [s for s in live["steps"] if s.get("element") and s["element"]["fragility"]["level"] == "BROKEN"]
        assert weak and any("could not be identified" in w for w in live["warnings"]), live["warnings"]
        # edit / remove / reorder through the Studio (same edit document as the extension)
        r = c.put(P + f"/recorder/sessions/{sess['id']}/edits", json={"edits": {
            "order": [ids[0], ids[3], ids[1]], "removed": [weak[0]["id"]],
            "overrides": {ids[1]: {"value": "300", "description": "Enter the amount"},
                          ids[3]: {"description": "Submit the invoice", "mutating": True}}}})
        assert r.status_code == 200, r.text
        got = r.json()["steps"]
        assert [s["id"] for s in got] == [ids[0], ids[3], ids[1]]
        assert got[2]["value"] == "300" and got[2]["description"] == "Enter the amount" and got[1]["mutating"] is True
        # bad edits are refused with reasons, and the raw events are untouched
        assert c.put(P + f"/recorder/sessions/{sess['id']}/edits", json={"edits": {"order": ["nope"]}}).status_code == 422
        assert len(store.list_recorder_events(proj["id"], sess["id"])) == 4
        # an author is required to edit
        viewer, vtoken = await _user("viewer")
        await add_project_member(proj["id"], viewer["id"], "viewer", owner["id"])
        with _api(qava, vtoken) as v:
            assert v.put(P + f"/recorder/sessions/{sess['id']}/edits", json={"edits": {}}).status_code == 403
        saved = c.post(P + f"/recorder/sessions/{sess['id']}/finish", json={"name": "Preview test"}).json()
        t = c.get(P + f"/tests/{saved['test']['id']}").json()
        assert [n.get("description") for n in t["definition"]["nodes"]][1:] == ["Submit the invoice", "Enter the amount"]
        assert c.put(P + f"/recorder/sessions/{sess['id']}/edits", json={"edits": {}}).status_code == 409


# ── Invalid locators and failed assertions are never guessed or passed ───────

@needs_browser
async def test_invalid_locator_and_failed_assertion_fail_honestly(qava, fixture_url):
    owner, token, proj, P = await _project("Failures")
    with _api(qava, token) as c:
        env = _env(c, P, fixture_url)
        comp = next(x for x in c.get(P + "/tests", params={"kind": "component"}).json()["tests"] if x["is_system"])
        head = [{"id": "si", "type": "component", "component_id": comp["id"], "inputs": {"start_path": lit("invoice.html")}},
                {"id": "f", "type": "step", "action": "fill", "target": loc("label", "Amount"), "value": lit("250")}]
        # an object repository reference to a locator that matches nothing on the page
        bad_obj = c.post(P + "/objects", json={"name": "Approve button", "page": "/invoice.html",
                                               "candidates": [{"strategy": "role", "value": "button:Approve"}]}).json()
        t1 = c.post(P + "/tests", json={"name": "Invalid locator", "definition": {"nodes": head + [
            {"id": "x", "type": "step", "action": "click", "target": {"object_id": bad_obj["id"]}},
            {"id": "v", "type": "step", "action": "assert_visible", "target": loc("role", "dialog:Confirmation")}]}}).json()
        t2 = c.post(P + "/tests", json={"name": "Wrong expectation", "definition": {"nodes": head + [
            {"id": "s", "type": "step", "action": "click", "target": loc("role", "button:Submit"), "mutating": True},
            {"id": "v", "type": "step", "action": "assert_text", "target": loc("test_id", "invoice-status"),
             "value": lit("Rejected"), "match": "equals"},
            {"id": "z", "type": "step", "action": "screenshot"}]}}).json()
        # an empty locator is refused at save time, not at run time
        r = c.post(P + "/tests", json={"name": "Empty locator", "definition": {"nodes": [
            {"id": "x", "type": "step", "action": "click", "target": {"candidates": []}}]}})
        assert r.status_code == 422 or r.json()["errors"], r.text
        r1 = c.post(P + f"/tests/{t1['id']}/run", json={"environment_id": env["id"]}).json()["run"]
        r2 = c.post(P + f"/tests/{t2['id']}/run", json={"environment_id": env["id"]}).json()["run"]
    statuses = await asyncio.to_thread(_drain_until_idle)
    assert sorted(statuses) == ["FAILED", "FAILED"], statuses
    with _api(qava, token) as c:
        d1 = c.get(P + f"/runs/{r1['id']}").json()
        s1 = {s["node_id"]: s for s in d1["steps"] if s.get("node_id")}
        assert s1["x"]["status"] == "FAILED" and "not found" in s1["x"]["message"].lower(), s1["x"]
        assert s1["v"]["status"] == "NOT_RUN" and d1["rca"]["category"] == "NOT_FOUND"
        d2 = c.get(P + f"/runs/{r2['id']}").json()
        s2 = {s["node_id"]: s for s in d2["steps"] if s.get("node_id")}
        assert s2["s"]["status"] == "PASSED" and s2["s"]["mutating"] is True
        # no supplier was entered, so the app really shows "Incomplete": the check reports what it saw
        assert s2["v"]["status"] == "FAILED" and s2["v"]["actual"] == "Incomplete" and s2["v"]["expected"] == "Rejected"
        assert s2["z"]["status"] == "NOT_RUN" and d2["rca"]["category"] == "CHECK_MISMATCH"
        assert s2["v"]["screenshot"], "a failed check keeps its screenshot as evidence"
        # the data-changing Submit ran exactly once: no automatic retry
        assert sum(1 for s in d2["steps"] if s.get("node_id") == "s") == 1
