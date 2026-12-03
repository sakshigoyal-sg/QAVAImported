"""QAVA Recorder: side-panel edit model (unit) and the real browser extension (e2e).

The e2e test loads extension/qava-recorder unpacked into Chromium, pairs it with
an isolated QAVA server using a one-time code, records a process in the local
fixture application (tests/fixtures/studio_app/, NOT Oracle Fusion), edits the
steps in the extension's side panel, saves the test to the QAVA repository and
runs it on the QAVA Playwright runtime: record -> edit -> persist -> execute.

Test-only manifest change: optional host permissions are requested with a
Chrome prompt that automation cannot click, so the test copy of the extension
pre-grants http://127.0.0.1 only. The shipped manifest has no host permissions.
"""
import asyncio
import json
import re
import shutil
import threading
from pathlib import Path

import pytest

import core.database as _database
from core.automation_studio import normalizer, store
from core.database import create_project

from test_automation_studio_ui import (HAVE_PW, _api, _drain_until_idle, _reviewer, _submit_and_approve, _user,  # noqa: F401
                                       fixture_url, qava)

pytestmark = pytest.mark.anyio
EXT = Path(__file__).resolve().parent.parent / "extension" / "qava-recorder"
needs_browser = pytest.mark.skipif(not HAVE_PW, reason="playwright not installed")


# ── edit model (no browser) ──────────────────────────────────────────────────

def _events(url="https://app.example.com"):
    return [
        {"seq": 1, "type": "navigate", "url": f"{url}/login", "title": "Sign In"},
        {"seq": 2, "type": "input", "url": f"{url}/login", "value": "tester",
         "element": {"tag": "input", "role": "textbox", "label": "User ID", "attributes": {"id": "userid"}}},
        {"seq": 3, "type": "input", "url": f"{url}/login", "value": None, "value_redacted": True,
         "element": {"tag": "input", "type": "password", "label": "Password", "attributes": {"id": "password"}, "sensitive": True}},
        {"seq": 4, "type": "click", "url": f"{url}/login",
         "element": {"tag": "button", "role": "button", "name": "Sign In", "attributes": {"id": "go"}}},
        {"seq": 5, "type": "assert", "url": f"{url}/home", "assertion": {"kind": "text", "expected": "Welcome, tester", "match": "equals"},
         "element": {"tag": "span", "name": "", "text": "Welcome, tester", "attributes": {}}},
    ]


def test_step_ids_are_stable_across_renormalisation():
    a, _, _ = normalizer.normalize(_events(), "generic_web", "https://app.example.com")
    b, _, _ = normalizer.normalize(_events() + [{"seq": 6, "type": "key", "url": "https://app.example.com/home", "key": "Enter"}],
                                   "generic_web", "https://app.example.com")
    assert [n["id"] for n in a["nodes"]] == ["r1", "r2", "r3", "r4", "r5"]
    assert [n["id"] for n in b["nodes"]][:5] == ["r1", "r2", "r3", "r4", "r5"]


def test_edits_reorder_remove_override_and_safety_rules():
    d, els, _ = normalizer.normalize(_events(), "generic_web", "https://app.example.com")
    edits, problems = normalizer.validate_edits({
        "order": ["r1", "r3", "r2", "r4", "r5"], "removed": ["r1"],
        "overrides": {"r5": {"value": "Welcome", "match": "contains", "description": "Greeting shown"},
                      "r3": {"value": "typed-password"},                       # a secret never becomes typed text
                      "r4": {"action": "double_click", "candidates": [{"strategy": "role", "value": "button:Sign In"}], "mutating": True},
                      "r2": {"action": "navigate"},                            # a field step cannot become a page navigation
                      "r99": {"description": "gone"}}})
    assert problems == []
    out, els2, notes = normalizer.apply_edits(d, els, edits)
    ids = [n["id"] for n in out["nodes"]]
    assert ids == ["r3", "r2", "r4", "r5"]
    by = {n["id"]: n for n in out["nodes"]}
    assert by["r3"]["value"]["kind"] == "secret"
    assert by["r2"]["action"] == "fill"
    assert by["r4"]["action"] == "double_click" and by["r4"]["mutating"] is True
    assert els2[by["r4"]["_el"]]["candidates"] == [{"strategy": "role", "value": "button:Sign In"}]
    assert els[by["r4"]["_el"]]["candidates"] != els2[by["r4"]["_el"]]["candidates"]        # original untouched
    assert by["r5"]["value"] == {"kind": "literal", "value": "Welcome"} and by["r5"]["match"] == "contains"
    assert by["r5"]["description"] == "Greeting shown"
    assert any("secret" in x for x in notes) and any("r99" in x for x in notes) and any("r2" in x for x in notes)
    # a step recorded AFTER the order was saved keeps its place after its predecessor
    d2, els3, _ = normalizer.normalize(_events() + [{"seq": 6, "type": "key", "url": "https://app.example.com/home", "key": "Enter"}],
                                       "generic_web", "https://app.example.com")
    out2, _, _ = normalizer.apply_edits(d2, els3, edits)
    assert [n["id"] for n in out2["nodes"]] == ["r3", "r2", "r4", "r5", "r6"]


def test_bad_edits_are_rejected_with_reasons():
    _, problems = normalizer.validate_edits({"order": ["x1"], "overrides": {"r1": {"action": "rm -rf", "candidates": [{"strategy": "js", "value": "x"}]}}})
    assert any("order" in p for p in problems) and any("unknown action" in p for p in problems) and any("locators" in p for p in problems)


async def test_recorder_token_api_edits_finish_and_revocation(qava, fixture_url):
    owner, token = await _user("project_admin")
    proj = await create_project(owner["id"], "Rec API", "Client", ["AP"])
    P = f"/api/studio/projects/{proj['id']}"
    import httpx
    with _api(qava, token) as c:
        env = c.post(P + "/environments", json={"name": "Fx", "base_url": fixture_url, "tier": "TEST"}).json()
        s = c.post(P + "/recorder/sessions", json={"environment_id": env["id"], "name": "API rec"}).json()
        tok = httpx.post(qava + "/api/studio/recorder/claim", json={"pairing_code": s["pairing_code"]}).json()["token"]
        h = {"Authorization": f"Bearer {tok}"}
        ev = _events(fixture_url)
        r = httpx.post(qava + "/api/studio/recorder/events", headers=h, json={"events": ev}).json()
        assert r["accepted"] == 5
        # name-based redaction on the server even if an extension sends the value
        httpx.post(qava + "/api/studio/recorder/events", headers=h, json={"events": [
            {"seq": 6, "type": "input", "url": f"{fixture_url}/x", "value": "sk-live-canary-999",
             "element": {"tag": "input", "label": "API key", "attributes": {"id": "k"}}}]})
        assert b"sk-live-canary-999" not in Path(_database.DB_PATH).read_bytes()
        steps = httpx.get(qava + "/api/studio/recorder/steps", headers=h).json()
        assert [x["id"] for x in steps["steps"]] == ["r1", "r2", "r3", "r4", "r5", "r6"]
        assert steps["steps"][2]["secret"] is True and steps["steps"][2]["value"] == {"kind": "secret", "name": "password"}
        bad = httpx.put(qava + "/api/studio/recorder/edits", headers=h, json={"edits": {"order": ["nope"]}})
        assert bad.status_code == 422
        ok = httpx.put(qava + "/api/studio/recorder/edits", headers=h, json={"edits": {"removed": ["r6"], "overrides": {
            "r5": {"value": "Welcome", "match": "contains"}}}}).json()
        assert [x["id"] for x in ok["steps"]] == ["r1", "r2", "r3", "r4", "r5"]
        # the Studio's live view shows the same edited steps
        live = c.get(P + f"/recorder/sessions/{s['id']}").json()
        assert [x["id"] for x in live["steps"]] == ["r1", "r2", "r3", "r4", "r5"] and "edits" not in live["session"]
        assert httpx.post(qava + "/api/studio/recorder/pause", headers=h, json={"paused": True}).json() == {"paused": True}
        assert c.get(P + f"/recorder/sessions/{s['id']}").json()["session"]["paused"] is True
        fin = httpx.post(qava + "/api/studio/recorder/finish", headers=h, json={"name": "From extension", "folder": "Rec"}).json()
        t = fin["test"]
        assert t["origin"] == "recorded" and t["folder"] == "Rec" and t["assertions"] == 1
        assert all(not n["id"].startswith("r") for n in t["definition"]["nodes"])     # recording ids replaced
        assert t["definition"]["nodes"][-1]["value"] == {"kind": "literal", "value": "Welcome"}
        # the token is dead once the recording is saved
        assert httpx.get(qava + "/api/studio/recorder/steps", headers=h).status_code == 401
        # a second session; the user loses author permission mid-recording -> stopped
        s2 = c.post(P + "/recorder/sessions", json={"environment_id": env["id"]}).json()
        tok2 = httpx.post(qava + "/api/studio/recorder/claim", json={"pairing_code": s2["pairing_code"]}).json()["token"]
    from core.database import update_user_role
    await update_user_role(owner["id"], "viewer")
    r = httpx.get(qava + "/api/studio/recorder/steps", headers={"Authorization": f"Bearer {tok2}"})
    assert r.status_code == 403
    assert store.get_recorder_session(proj["id"], s2["id"])["status"] == "REVOKED"


# ── the real extension ───────────────────────────────────────────────────────

def _test_copy(tmp_path: Path) -> Path:
    dst = tmp_path / "qava-recorder"
    shutil.copytree(EXT, dst)
    m = json.loads((dst / "manifest.json").read_text(encoding="utf-8"))
    m["host_permissions"] = ["http://127.0.0.1/*"]     # test only: no permission prompt to click
    (dst / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    return dst


@needs_browser
async def test_extension_records_edits_saves_and_the_test_runs(qava, fixture_url, tmp_path):
    owner, token = await _user("project_admin")
    proj = await create_project(owner["id"], "Recorder E2E", "Client", ["AP"])
    P = f"/api/studio/projects/{proj['id']}"
    with _api(qava, token) as c:
        env = c.post(P + "/environments", json={"name": "Fixture TEST", "application_type": "oracle_fusion", "tier": "TEST",
                                                "base_url": fixture_url, "credential_username": "tester",
                                                "password": "Fixture-Pass-1"}).json()
        sess = c.post(P + "/recorder/sessions", json={"environment_id": env["id"], "name": "Create invoice (extension)"}).json()
    ext = _test_copy(tmp_path)
    result = {}
    await asyncio.to_thread(_drive_extension, qava, fixture_url, sess["pairing_code"], ext, tmp_path / "profile", result)
    if result.get("error"):
        pytest.fail(result["error"], pytrace=False)
    with _api(qava, token) as c:
        t = c.get(P + f"/tests/{result['test_id']}").json()
        nodes = t["definition"]["nodes"]
        acts = [n.get("action") for n in nodes]
        # canonical format, Fusion LOV folded, password as a secret reference, edits applied
        assert t["definition"]["schema"] == "qava.flow/1" and t["origin"] == "recorded"
        assert "oracle_fusion.select_lov" in acts and acts[0] == "navigate"
        pw = next(n for n in nodes if (n.get("value") or {}).get("kind") == "secret")
        assert pw["value"]["name"] == "password"
        checks = [n for n in nodes if n.get("action") == "assert_text"]
        assert [x["value"]["value"] for x in checks] == ["was created for Acme Corporation", "Validated"]
        assert checks[0]["match"] == "contains"
        assert not any("OK" == (n.get("target") or {}).get("description") for n in nodes)        # removed in the panel
        assert any(n.get("description") == "Submit the invoice" and n.get("mutating") for n in nodes)
        assert "Fixture-Pass-1" not in json.dumps(t)
        # make it runnable: the recorded password becomes a project secret, then approve and run
        c.put(P + "/secrets", json={"name": "password", "value": "Fixture-Pass-1"})
        reviewer = await _reviewer(qava, proj, owner)                                # VAPT-023: a second approver
        assert _submit_and_approve(c, reviewer, P, t["id"]).status_code == 200, t["errors"]
        run = c.post(P + f"/tests/{t['id']}/run", json={"environment_id": env["id"]}).json()["run"]
    statuses = await asyncio.to_thread(_drain_until_idle)
    assert statuses == ["PASSED"], [(s["path"], s["action"], s["status"], s["message"][:120])
                                    for s in store.list_run_steps(proj["id"], run["id"])]
    raw = Path(_database.DB_PATH).read_bytes()
    assert b"Fixture-Pass-1" not in raw


def _drive_extension(qava, fx, code, ext, profile, result):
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
            errors = []
            panel.on("pageerror", lambda e: errors.append(str(e)))
            panel.goto(f"chrome-extension://{ext_id}/panel.html")
            # Connect with the pairing code, through the panel UI
            panel.fill("#qava", qava)
            panel.fill("#code", code)
            panel.click("#b-connect")
            panel.wait_for_selector("#v-ready:not([hidden])", timeout=15000)
            ctx_text = panel.inner_text("#ctx")
            assert "Fixture TEST" in ctx_text and "127.0.0.1" in ctx_text, ctx_text
            # Start: the side panel records the active tab; in this harness the panel is itself a tab, so pass the app tab
            started = panel.evaluate("""async (fx) => { const t = (await chrome.tabs.query({})).find(x => x.url.startsWith(fx));
                return await new Promise((res) => chrome.runtime.sendMessage({type: 'start', tabId: t.id}, res)); }""", fx)
            assert started == {"ok": True}, started
            panel.wait_for_selector("#v-rec:not([hidden])", timeout=10000)
            app.bring_to_front()
            app.wait_for_selector("#__qava_badge", timeout=10000)
            # Record a process (keyboard and mouse, like a user)
            app.fill("#userid", "tester")
            app.fill("#password", "Fixture-Pass-1")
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
            # Add check: text of the confirmation message, then the status
            def pick(sel):
                panel.click("button[data-pick='text']")
                app.wait_for_function("() => /click the element/i.test((document.getElementById('__qava_badge')||{}).textContent||'')")
                app.click(sel)
                app.wait_for_function("() => !/click the element/i.test((document.getElementById('__qava_badge')||{}).textContent||'')")
            pick("#msg")                                  # inside the modal confirmation
            app.click("#dlg button:has-text('OK')")       # (the modal makes the page inert until closed)
            pick("#status")
            # The panel shows the canonical steps from QAVA
            panel.wait_for_function("() => document.querySelectorAll('#steps li.step').length >= 12", timeout=20000)
            labels = panel.eval_on_selector_all("#steps li.step .label", "xs => xs.map(x => x.textContent)")
            assert any("Acme Corporation" in x for x in labels), labels
            secret_rows = panel.eval_on_selector_all("#steps li.step:has(.badge.secret) .label", "xs => xs.map(x => x.textContent)")
            assert secret_rows and not any("Fixture-Pass-1" in x for x in labels)
            # Edit 1: loosen the confirmation check to the stable part of the message
            row = panel.locator("#steps li.step", has_text="was created for Acme Corporation").first
            row.locator("button.edit").click()
            row.locator(".editor .f-value").fill("was created for Acme Corporation")
            row.locator(".editor .f-match").select_option("contains")
            row.locator(".editor button:has-text('Apply')").click()
            panel.wait_for_function("() => /Step updated/.test(document.getElementById('msg').textContent)")
            # Edit 2: describe the Submit step
            row = panel.locator("#steps li.step", has_text="Submit").first
            row.locator("button.edit").click()
            row.locator(".editor .f-desc").fill("Submit the invoice")
            row.locator(".editor button:has-text('Apply')").click()
            panel.wait_for_function("() => [...document.querySelectorAll('#steps .label')].some(x => x.textContent === 'Submit the invoice')")
            # Edit 3: reorder down and back up (order is persisted on the server each time)
            n_before = panel.eval_on_selector_all("#steps li.step .label", "xs => xs.map(x => x.textContent)")
            panel.locator("#steps li.step").nth(1).locator("button.down").click()
            panel.wait_for_function("(a) => document.querySelectorAll('#steps li.step .label')[2].textContent === a", arg=n_before[1])
            panel.locator("#steps li.step").nth(2).locator("button.up").click()
            panel.wait_for_function("(a) => document.querySelectorAll('#steps li.step .label')[1].textContent === a", arg=n_before[1])
            # Edit 4: remove the dialog's OK click
            panel.on("dialog", lambda d: d.accept())
            panel.locator("#steps li.step", has_text=re.compile(r"\bOK\b")).last.locator("button.del").click()
            panel.wait_for_function("(n) => document.querySelectorAll('#steps li.step').length === n - 1", arg=len(n_before))
            # Stop & save to QAVA
            panel.fill("#name", "Create invoice (recorded with the extension)")
            panel.fill("#folder", "Payables")
            panel.click("#b-finish")
            panel.wait_for_selector("#v-saved:not([hidden])", timeout=20000)
            saved = panel.inner_text("#saved")
            assert "TC-" in saved, saved
            result["test_id"] = panel.evaluate("() => new Promise(r => chrome.runtime.sendMessage({type: 'get-state'}, s => r(s.saved.id)))")
            # nothing secret in extension storage, and the recording token is gone
            dump = panel.evaluate("async () => JSON.stringify(await chrome.storage.session.get(null)) + JSON.stringify(await chrome.storage.local.get(null))")
            assert "Fixture-Pass-1" not in dump and "qrs_" not in dump, dump
            # capture stopped: the app page no longer shows the badge after a reload
            app.reload()
            app.wait_for_timeout(800)
            assert app.query_selector("#__qava_badge") is None
            assert not errors, errors
            ctx.close()
    except Exception as e:  # surface the failure to the async test with context
        import traceback
        result["error"] = traceback.format_exc()


# ── multi-tab recording with an API step added in the side panel (2026-11) ───

from test_automation_studio_unified import stub_api  # noqa: E402,F401


@needs_browser
async def test_extension_records_a_popup_and_a_new_tab_with_an_added_api_step_and_replays(qava, fixture_url, stub_api, tmp_path):
    owner, token = await _user("project_admin")
    proj = await create_project(owner["id"], "Recorder windows", "Client", ["AP"])
    P = f"/api/studio/projects/{proj['id']}"
    with _api(qava, token) as c:
        env = c.post(P + "/environments", json={"name": "Fixture TEST", "application_type": "generic_web", "tier": "TEST",
                                                "base_url": fixture_url, "auth_type": "none"}).json()
        assert c.post(P + f"/environments/{env['id']}/connections",
                      json={"name": "erp", "base_url": stub_api + "/api"}).status_code == 201
        sess = c.post(P + "/recorder/sessions", json={"environment_id": env["id"], "name": "Order with details"}).json()
    ext = _test_copy(tmp_path)
    result = {}
    await asyncio.to_thread(_drive_windows, qava, fixture_url, sess["pairing_code"], ext, tmp_path / "profile", result)
    if result.get("error"):
        pytest.fail(result["error"], pytrace=False)
    with _api(qava, token) as c:
        t = c.get(P + f"/tests/{result['test_id']}").json()
        nodes = t["definition"]["nodes"]
        acts = [(n.get("action"), (n.get("value") or {}).get("value")) for n in nodes]
        names = [a for a, _ in acts]
        # the popup and the new tab are steps of the same test, and the API call sits between recorded actions
        assert ("wait_for_window", "window_2") in acts and ("close_window", "window_2") in acts, acts
        assert ("wait_for_window", "window_3") in acts, acts
        i_api, i_chk = names.index("api_request"), names.index("assert_response")
        assert names.index("close_window") < i_api < i_chk < names.index("wait_for_window", i_api), acts
        assert nodes[i_api]["params"] == {"connection": "erp", "method": "GET", "path": "/invoices/1", "body_type": "none"}
        assert all(not k.startswith("_") for n in nodes for k in n)
        reviewer = await _reviewer(qava, proj, owner)
        assert _submit_and_approve(c, reviewer, P, t["id"]).status_code == 200, t["errors"]
        run = c.post(P + f"/tests/{t['id']}/run", json={"environment_id": env["id"]}).json()["run"]
    statuses = await asyncio.to_thread(_drain_until_idle)
    steps = store.list_run_steps(proj["id"], run["id"])
    assert statuses == ["PASSED"], [(s["path"], s["action"], s["status"], s["message"][:120]) for s in steps]
    wins = {(s["detail"] or {}).get("window") for s in steps if s.get("detail") and s["detail"].get("kind") == "window"}
    assert {"main", "window_2", "window_3"} <= wins, wins
    assert any((s.get("detail") or {}).get("kind") == "api" for s in steps)


def _drive_windows(qava, fx, code, ext, profile, result):
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(str(profile), channel="chromium", headless=True,
                                                        args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker", timeout=15000)
            ext_id = sw.url.split("/")[2]
            app = ctx.new_page()
            app.goto(fx + "/windows.html")
            panel = ctx.new_page()
            errors = []
            panel.on("pageerror", lambda e: errors.append(str(e)))
            panel.goto(f"chrome-extension://{ext_id}/panel.html")
            panel.fill("#qava", qava)
            panel.fill("#code", code)
            panel.click("#b-connect")
            panel.wait_for_selector("#v-ready:not([hidden])", timeout=15000)
            started = panel.evaluate("""async (fx) => { const t = (await chrome.tabs.query({})).find(x => x.url.startsWith(fx));
                return await new Promise((res) => chrome.runtime.sendMessage({type: 'start', tabId: t.id}, res)); }""", fx)
            assert started == {"ok": True}, started
            app.bring_to_front()
            app.wait_for_selector("#__qava_badge", timeout=10000)

            def steps_now():
                return panel.evaluate("() => new Promise(r => chrome.runtime.sendMessage({type: 'steps'}, r))")

            def wait_steps(pred, what):
                for _ in range(80):
                    r = steps_now()
                    if r and pred(r["steps"]):
                        return r["steps"]
                    panel.wait_for_timeout(250)
                raise AssertionError(f"{what}: {[(s['action'], s.get('window')) for s in (r or {}).get('steps', [])]}")

            # 1. a popup the application opens joins the recording
            with ctx.expect_page() as pop_info:
                app.click("#open-details")
            pop = pop_info.value
            try:
                pop.wait_for_selector("#__qava_badge", timeout=6000)
            except Exception:
                dbg = panel.evaluate("""async () => ({tabs: (await chrome.tabs.query({})).map(t => [t.id, t.openerTabId, t.url, t.windowId]),
                    st: await new Promise(r => chrome.runtime.sendMessage({type: 'get-state'}, r))})""")
                raise AssertionError(f"popup did not join: {dbg}")
            pop.fill("#note", "checked in the popup")
            pop.click("#done")                                        # writes back to the opener and closes itself
            app.bring_to_front()
            wait_steps(lambda ss: any(s["action"] == "close_window" for s in ss), "popup close not recorded")
            # 2. API steps added in the side panel, between the recorded actions
            panel.bring_to_front()
            panel.wait_for_function("() => document.querySelectorAll('#steps li.step').length >= 5", timeout=20000)
            assert panel.locator("#steps .badge.win").count() >= 1
            panel.click("#b-add-api")
            panel.locator("#adder input[type=text]").first.fill("/invoices/1")
            panel.click("#adder button:has-text('Add step')")
            panel.wait_for_function("() => /Step added/.test(document.getElementById('msg').textContent)")
            panel.click("#b-add-check")
            panel.locator("#adder input[type=text]").nth(0).fill("Status")
            panel.locator("#adder input[type=text]").nth(1).fill("APPROVED")
            panel.click("#adder button:has-text('Add step')")
            panel.wait_for_function("() => document.querySelectorAll('#steps .badge.added').length === 2", timeout=10000)
            # 3. a link that opens a new tab joins too; a check is picked inside it
            app.bring_to_front()
            with ctx.expect_page() as tab_info:
                app.click("#open-report")
            rep = tab_info.value
            rep.wait_for_selector("#__qava_badge", timeout=10000)
            rep.bring_to_front()
            panel.evaluate("() => new Promise(r => chrome.runtime.sendMessage({type: 'pick', kind: 'text'}, r))")
            rep.wait_for_function("() => /click the element/i.test((document.getElementById('__qava_badge')||{}).textContent||'')")
            rep.click("#total")
            ss = wait_steps(lambda ss: any(s["action"] == "assert_text" and s.get("window") == "window_3" for s in ss),
                            "check in the new tab not recorded")
            assert [s["window"] for s in ss if s["action"] == "fill"] == ["window_2"]
            panel.bring_to_front()
            panel.fill("#name", "Order with details and API check")
            panel.click("#b-finish")
            panel.wait_for_selector("#v-saved:not([hidden])", timeout=20000)
            result["test_id"] = panel.evaluate("() => new Promise(r => chrome.runtime.sendMessage({type: 'get-state'}, s => r(s.saved.id)))")
            assert not errors, errors
            ctx.close()
    except Exception:
        import traceback
        result["error"] = traceback.format_exc()
