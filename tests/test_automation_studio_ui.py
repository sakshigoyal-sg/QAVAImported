"""Automation Studio UI, driven through the real SPA in a real browser.

Not a screenshot test: every check below goes through the screen a user would
use (forms, modals, drag and drop, the "More..." menu) and is then confirmed
against the API, so a decorative control or a client-only change fails here.

Setup: an isolated temp DB and evidence folder, the QAVA app served by uvicorn
on a free port in this process, and the local fixture application
(tests/fixtures/studio_app/, NOT Oracle Fusion). Runs are executed by calling
the real worker (work_once) while the page polls, exactly as in production.
"""
import asyncio
import functools
import http.server
import socket
import threading
import time
import uuid
from pathlib import Path

import httpx
import pytest

import core.database as _database
import core.settings as _settings
from core.auth import create_access_token, hash_password
from core.automation_studio import store, worker
from core.database import add_project_member, create_project, create_user_with_role, init_db

pytestmark = pytest.mark.anyio
FIXTURE = Path(__file__).parent / "fixtures" / "studio_app"
try:
    from playwright.sync_api import sync_playwright
    HAVE_PW = True
except ImportError:
    HAVE_PW = False
needs_browser = pytest.mark.skipif(not HAVE_PW, reason="playwright not installed")


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.fixture
def fixture_url():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(FIXTURE)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture
async def qava(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "studio.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    monkeypatch.setenv("STUDIO_EVIDENCE_ROOT", str(tmp_path / "evidence"))
    monkeypatch.setenv("STUDIO_ALLOW_LOOPBACK_HTTP", "true")
    from cryptography.fernet import Fernet
    monkeypatch.setenv("PORTAL_FERNET_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(_database, "_fernet", None)
    await init_db()
    import uvicorn
    from app import app
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off"))
    server.install_signal_handlers = lambda: None
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    th.join(5)


async def _user(role):
    email = f"{role}-{uuid.uuid4().hex[:8]}@test.local"
    u = await create_user_with_role(email, email.split("@")[0], hash_password("Correct-Horse-1"), role)
    return u, create_access_token(u["id"], u["email"])


class Studio:
    """Small page-object over the SPA; every method waits for the real render."""

    def __init__(self, page, base):
        self.p, self.base = page, base
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.on("dialog", self._dialog)
        self.dialog_answers = []

    def _dialog(self, d):
        if d.type == "prompt":
            d.accept(self.dialog_answers.pop(0) if self.dialog_answers else "UI test")
        else:
            d.accept()

    def open(self, token):
        self.p.add_init_script(f"sessionStorage.setItem('portal_token', {token!r});")
        self.p.goto(self.base + "/app/automation-studio")
        self.p.wait_for_selector("#st-body h1", timeout=20000)

    def go(self, area, arg=None):
        self.p.evaluate("([a, x]) => stGo(a, x)", [area, arg])
        self.p.wait_for_function("() => { const b = document.getElementById('st-body'); return b && !/^\\s*Loading…\\s*$/.test(b.innerText) && b.querySelector('h1,h2,.st-empty'); }", timeout=20000)
        return self.p.inner_text("#st-body h1") if self.p.query_selector("#st-body h1") else ""

    def msg(self):
        return self.p.inner_text("#st-msg")

    def modal_click(self, text):
        self.p.click(f"#st-modal button:has-text('{text}')")


def _api(base, token):
    return httpx.Client(base_url=base, headers={"Authorization": f"Bearer {token}"}, timeout=30)


async def _reviewer(base, proj, owner):
    """VAPT-023: an approval comes from someone other than the test's author and
    submitter. Returns an API client for a second project_admin member."""
    u, token = await _user("project_admin")
    await add_project_member(proj["id"], u["id"], "project_admin", owner["id"])
    return _api(base, token)


def _submit_and_approve(author, reviewer, P, test_id):
    """Author submits for review; the reviewer approves. Returns the approval response."""
    r = author.post(P + f"/tests/{test_id}/state", json={"action": "submit"})
    assert r.status_code == 200, r.text
    return reviewer.post(P + f"/tests/{test_id}/state", json={"action": "approve"})


def _drain_until_idle(max_runs=10):
    """Run the real worker on its own thread (as a separate worker process
    would): the test's own Playwright already owns this thread's event loop."""
    out = []

    def go():
        for _ in range(max_runs):
            s = worker.work_once("ui-test-worker")
            if s is None:
                break
            out.append(s)
    t = threading.Thread(target=go)
    t.start()
    t.join(300)
    return out


@needs_browser
async def test_full_authoring_journey_through_the_ui(qava, fixture_url):
    owner, token = await _user("project_admin")
    proj = await create_project(owner["id"], "UI Journey", "Client", ["AP"])
    pid = proj["id"]
    reviewer = await _reviewer(qava, proj, owner)
    await asyncio.to_thread(_journey, qava, fixture_url, token, pid, reviewer)


def _journey(base, fixture_url, token, pid, reviewer):
    api = _api(base, token)
    P = f"/api/studio/projects/{pid}"
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        page = br.new_page(viewport={"width": 1440, "height": 900})
        ui = Studio(page, base)
        ui.open(token)

        # ── every area renders its own heading with no script error ──
        headings = {}
        for a in ("overview", "discovery", "record", "builder", "tests", "components", "objects", "data", "suites",
                  "runs", "reports", "environments", "governance"):
            headings[a] = ui.go(a)
        assert headings["overview"].endswith("Automation overview")
        assert headings["environments"] == "Environments" and headings["governance"] == "Settings & Governance"
        assert headings["builder"] == "Flow Builder"                        # empty state when no test is open
        # Overview: the getting-started checklist reflects real project state (nothing done yet)
        ui.go("overview")
        body = page.inner_text("#st-body")
        assert "Get started" in body and "0 of 4 done" in body
        # shell: breadcrumb follows the area, the rail collapses and remembers it
        assert page.inner_text("#st-crumb") == "Overview"
        page.click(".st-rail-collapse")
        assert "collapsed" in page.get_attribute("#st-shell", "class")
        page.click(".st-rail-collapse")
        assert "collapsed" not in page.get_attribute("#st-shell", "class")

        # ── Environments: register through the form ──
        ui.go("environments")
        page.click("#st-body button:has-text('Register environment')")
        # dialogs live outside the Studio page: their design tokens must still resolve (solid panel)
        assert page.evaluate("getComputedStyle(document.querySelector('.st-modal')).backgroundColor") == "rgb(255, 255, 255)"
        page.fill("#en-name", "Fixture TEST")
        page.select_option("#en-app", "oracle_fusion")
        page.fill("#en-url", fixture_url)
        page.select_option("#en-tier", "TEST")
        page.fill("#en-user", "tester")
        page.fill("#en-pw", "Fixture-Pass-1")
        page.click("#st-modal summary")
        page.fill("#en-lp-start", "login.html")
        ui.modal_click("Save")
        page.wait_for_selector("#st-body .st-card:has-text('Fixture TEST')")
        body = page.inner_text("#st-body")
        assert "Fixture-Pass-1" not in body and "password stored (encrypted)" in body and "Fixture app" in body
        envs = api.get(P + "/environments").json()["environments"]
        assert len(envs) == 1 and envs[0]["has_password"] and envs[0]["login_profile"]["start_path"] == "login.html"
        env_id = envs[0]["id"]
        # PROD is refused at registration time? No: PROD can be registered but never recorded/run. Check the run dialog later.
        page.click("#st-body button:has-text('Check connection')")
        page.wait_for_function("() => /Reachable/.test(document.getElementById('st-msg').innerText)", timeout=15000)

        # ── Test Data: data set through the grid editor, then a secret ──
        ui.go("data")
        page.click("#st-body button:has-text('New data set')")
        page.fill("#ds-name", "Suppliers")
        page.fill("#ds-grid th input", "supplier")
        page.press("#ds-grid th input", "Tab")
        page.click("#st-modal button:has-text('+ Row')")
        cells = page.query_selector_all("#ds-grid td input")
        cells[0].fill("Acme Corporation")
        cells[1].fill("Globex Ltd")
        ui.modal_click("Save")
        page.wait_for_selector("#st-body h3:has-text('Suppliers')")
        ds = api.get(P + "/datasets").json()["datasets"]
        assert ds[0]["columns"] == ["supplier"] and [r["supplier"] for r in ds[0]["rows"]] == ["Acme Corporation", "Globex Ltd"]
        page.click("#st-body .st-tabs button:has-text('Secrets')")
        page.wait_for_selector("#sec-name")
        page.fill("#sec-name", "fixture_note")
        page.fill("#sec-val", "Secret-Canary-55")
        page.click("#st-body button:has-text('Save secret')")
        page.wait_for_selector("#st-body td.st-mono:has-text('fixture_note')")
        assert "Secret-Canary-55" not in page.content()
        assert "Secret-Canary-55" not in api.get(P + "/secrets").text

        # ── Object Repository: add an object by hand ──
        ui.go("objects")
        page.click("#st-body button:has-text('Add object')")
        page.fill("#so-name", "User ID field")
        page.fill("#so-page", "Sign In")
        page.select_option("#so-cands select", "label")
        page.fill("#so-cands input", "User ID")
        ui.modal_click("Add")
        page.wait_for_selector("#st-body td:has-text('User ID field')")
        obj = api.get(P + "/objects").json()["objects"][0]
        assert obj["candidates"] == [{"strategy": "label", "value": "User ID"}]

        # ── Create a test and build it in the Flow Builder ──
        ui.go("tests")
        page.click("#st-body button:has-text('New test')")
        page.fill("#st-new-name", "Sign-in page shows fields")
        page.fill("#st-new-folder", "Smoke")
        ui.modal_click("Create")
        page.wait_for_selector("#fb-canvas .qfc-start")
        tid = page.evaluate("st.ed.test.id")
        # 1) double-click to append "Open page", set its URL in the inspector
        page.dblclick(".fb2-pi[data-new='navigate']")
        page.fill("#fbv-value", "login.html")
        # 2) "Open page" is selected (a step, not a container), so double-clicking
        # Stage inserts it right after — the React Flow canvas auto-lays-out
        # rather than accepting drops at an exact position, so the old canvas's
        # per-container drop zones are replaced by "selection decides where the
        # next palette item lands" (see fbAppend in static/pages/studio.js).
        page.dblclick(".fb2-pi[data-new='@group']")
        assert page.evaluate("st.ed.defn.nodes.map(n => n.type)") == ["step", "group"]
        page.fill("#fbi-name", "Check the page")
        # 3) the empty Stage is now selected, so the next item lands INSIDE it
        page.dblclick(".fb2-pi[data-new='assert_visible']")
        page.select_option("#fb-inspector .st-field select", "object")
        assert page.evaluate("st.ed.defn.nodes[1].children[0].target.object_id") == obj["id"]
        # 4) deselect (back to root level), then a decision with a typed-locator
        # verification in its Then branch
        page.evaluate("fbSelect(null)")
        page.dblclick(".fb2-pi[data-new='@if']")
        page.fill("#fbi-desc", "Password field shown?")
        page.click("#fb-inspector button:has-text('+ Locator')")
        page.select_option("#fb-inspector .fb2-cand select", "label")
        page.fill("#fb-inspector .fb2-cand input", "Password")
        # the decision is selected -> the next item lands in its Then branch
        page.dblclick(".fb2-pi[data-new='assert_visible']")
        page.click("#fb-inspector button:has-text('+ Locator')")
        page.select_option("#fb-inspector .fb2-cand select", "role")
        page.fill("#fb-inspector .fb2-cand input", "button:Sign In")
        # 5) deselect (back to root level), then a loop over the data set
        # containing a screenshot
        page.evaluate("fbSelect(null)")
        page.dblclick(".fb2-pi[data-new='@loop']")
        page.select_option("#fb-inspector .st-field select", "rows")
        page.select_option("#fb-inspector .st-field:nth-of-type(2) select", str(ds[0]["id"]))
        page.dblclick(".fb2-pi[data-new='screenshot']")
        # 6) reorder: move the decision above the stage with the Up button
        if_id = page.evaluate("st.ed.defn.nodes[2].id")
        page.evaluate("(id) => fbSelect(id)", if_id)
        page.click("#fb-inspector button:has-text('↑ Up')")
        assert page.evaluate("st.ed.defn.nodes.map(n => n.type)") == ["step", "if", "group", "loop"]
        assert "Unsaved changes" in page.inner_text("#fb-dirty")
        # undo / redo (toolbar and keyboard) restore the exact definition
        page.click(".fb2-toolbar button[aria-label='Undo']")
        assert page.evaluate("st.ed.defn.nodes.map(n => n.type)") == ["step", "group", "if", "loop"]
        page.keyboard.press("Control+y")
        assert page.evaluate("st.ed.defn.nodes.map(n => n.type)") == ["step", "if", "group", "loop"]
        # the action library filters as you type
        page.fill("#fb-pal-q", "verify text")
        visible = page.eval_on_selector_all(".fb2-pi:not(.hide)", "xs => xs.map(x => x.dataset.new)")
        assert "assert_text" in visible and "click" not in visible
        page.fill("#fb-pal-q", "")
        # 7) Save version: fbSave now shows ui-kit's own prompt dialog (never a
        # native prompt()), so fill and confirm it directly instead of the
        # Studio helper's native-dialog auto-accept.
        page.click("#fb-save")
        page.wait_for_selector(".ui-dialog .field-input")
        page.fill(".ui-dialog .field-input", "Built in the UI test")
        page.click(".ui-dialog button.btn-primary")
        page.wait_for_function("() => /Saved version 2/.test(document.getElementById('st-msg').innerText)", timeout=15000)
        saved = api.get(P + f"/tests/{tid}").json()
        assert saved["latest_version"] == 2 and saved["errors"] == [], saved["errors"]
        d = saved["definition"]
        assert d["schema"] == "qava.flow/1"
        assert [n["type"] for n in d["nodes"]] == ["step", "if", "group", "loop"]
        assert d["nodes"][0]["value"] == {"kind": "literal", "value": "login.html"}
        assert d["nodes"][1]["condition"]["target"]["candidates"] == [{"strategy": "label", "value": "Password"}]
        assert d["nodes"][1]["then"][0]["target"]["candidates"] == [{"strategy": "role", "value": "button:Sign In"}]
        assert d["nodes"][2]["name"] == "Check the page" and d["nodes"][2]["children"][0]["target"] == {"object_id": obj["id"]}
        assert d["nodes"][3]["mode"] == "rows" and d["nodes"][3]["dataset_id"] == ds[0]["id"]
        assert saved["assertions"] == 2
        # 8) reopen from the repository: the canvas shows the saved flow
        ui.go("tests")
        page.click(f"#st-body tr.click:has-text('Sign-in page shows fields')")
        page.wait_for_selector("#fb-canvas .qfc-decision")
        assert page.evaluate("st.ed.defn.nodes.length") == 4 and "Saved" == page.inner_text("#fb-dirty")
        # 9) step list and technical view render the same definition
        page.click(".fb2-toolbar button:has-text('Step list')")
        assert page.query_selector_all("#fb-canvas tr.click").__len__() == 7
        page.click(".fb2-toolbar button:has-text('Technical view')")
        assert '"qava.flow/1"' in page.input_value("#fb-json")
        page.click(".fb2-toolbar button:has-text('Canvas')")
        # 10) version history and compare
        page.select_option("select[aria-label='More actions']", "versions")
        page.wait_for_selector("#st-modal .fb-vc")
        for cb in page.query_selector_all("#st-modal .fb-vc"):
            cb.check()
        ui.modal_click("Compare two selected")
        page.wait_for_selector("#fb-cmp .st-card")
        assert "Added" in page.inner_text("#fb-cmp")
        ui.modal_click("Close")
        # 11) submit for review through the More menu; the author cannot approve their
        #     own test (VAPT-023), so the UI reports the refusal and a second person approves
        page.select_option("select[aria-label='More actions']", "submit")
        page.wait_for_function("() => /In review/.test(document.getElementById('st-msg').innerText)", timeout=15000)
        assert api.get(P + f"/tests/{tid}").json()["state"] == "IN_REVIEW"
        # the UI does not offer the author an Approve it knows will be refused: the option is
        # disabled and the reason is on screen; the server still refuses a direct call
        page.wait_for_selector("#fb-self-approval")
        assert "someone else has to approve it" in page.inner_text("#fb-self-approval")
        assert page.is_disabled("select[aria-label='More actions'] option[value='approve']")
        refused = api.post(P + f"/tests/{tid}/state", json={"action": "approve"})
        assert refused.status_code in (403, 409), refused.text
        assert reviewer.post(P + f"/tests/{tid}/state", json={"action": "approve"}).status_code == 200
        assert api.get(P + f"/tests/{tid}").json()["state"] == "APPROVED"

        # ── Run from the builder, worker executes, result page shows real step rows ──
        page.click(".st-head button:has-text('Run')")
        page.wait_for_selector("#fbr-env")
        assert "PROD" not in page.inner_text("#fbr-env")
        page.select_option("#fbr-ds", str(ds[0]["id"]))
        ui.modal_click("▶ Run")
        page.wait_for_selector(".st-banner")
        rid = page.evaluate("st.runId")
        assert _drain_until_idle() == ["PASSED"], [(s["path"], s["status"], s["message"]) for s in store.list_run_steps(pid, rid)]
        page.wait_for_selector(".st-banner.PASSED", timeout=20000)
        txt = page.inner_text("#st-body")
        assert "This run used the local fixture application" in txt
        rows = api.get(P + f"/runs/{rid}").json()["steps"]
        statuses = [s["status"] for s in rows]
        assert not {"FAILED", "NOT_RUN", "BLOCKED"} & set(statuses), statuses
        # The run was data-driven (2 rows) and the loop inside also walks the 2 rows:
        # 2 iterations x 2 checks, and 2 x 2 loop screenshots.
        assert sum(1 for s in rows if s["is_assertion"] and s["status"] == "PASSED") == 4
        assert sum(1 for s in rows if s["action"] == "screenshot") == 4
        assert {s["iteration"] for s in rows if s["iteration"]} >= {"row 1", "row 2"} or len({s["iteration"] for s in rows}) >= 2
        page.wait_for_function("() => [...document.querySelectorAll('img.st-thumb')].some(i => i.src.startsWith('blob:'))", timeout=15000)

        # ── Suites: build one in the editor, run it ──
        ui.go("suites")
        page.click("#st-body button:has-text('New suite')")
        page.fill("#su-name", "UI smoke")
        page.select_option("#su-env", str(env_id))
        page.select_option("#su-add", str(tid))
        page.click("#st-modal button:has-text('Add')")
        ui.modal_click("Save")
        page.wait_for_selector("#st-body h3:has-text('UI smoke')")
        page.click("#st-body button:has-text('Run suite')")
        ui.modal_click("▶ Run")
        page.wait_for_selector(".st-banner")
        suite_rid = page.evaluate("st.runId")
        _drain_until_idle()
        page.wait_for_selector(".st-banner.PASSED", timeout=20000)
        assert api.get(P + f"/runs/{suite_rid}").json()["kind"] == "suite"

        # ── Reports and Overview now reflect those runs ──
        ui.go("reports")
        assert "Sign-in page shows fields" in page.inner_text("#st-body")
        ui.go("overview")
        assert "Get started" not in page.inner_text("#st-body")

        # ── Governance: tabs for access, rules and the audit trail of what we just did ──
        ui.go("governance")
        assert "Project access" in page.inner_text("#st-body")
        page.click(".st-tabs button:has-text('Rules')")
        page.wait_for_selector("#st-body h3:has-text('Rules QAVA enforces')")
        page.click(".st-tabs button:has-text('Audit trail')")
        page.wait_for_selector("#gov-audit")
        assert "studio_" in page.inner_text("#gov-audit").lower()
        page.fill("#gov-q", "zz-no-such-event")
        assert page.eval_on_selector_all("#gov-audit tr:not([hidden])", "rs => rs.length") == 1   # header only

        # ── 375 px: no horizontal page scroll on any area ──
        page.set_viewport_size({"width": 375, "height": 812})
        wide = {}
        for a in ("overview", "tests", "builder", "data", "suites", "runs", "environments", "governance", "reports"):
            ui.go(a, tid if a == "builder" else None)
            w = page.evaluate("document.documentElement.scrollWidth")
            if w > 380:
                wide[a] = w
        assert not wide, wide
        assert not ui.errors, ui.errors
        br.close()


@needs_browser
async def test_permissions_hide_and_refuse_privileged_controls(qava, fixture_url):
    owner, otoken = await _user("project_admin")
    analyst, atoken = await _user("analyst")
    viewer, vtoken = await _user("viewer")
    proj = await create_project(owner["id"], "Perm", "Client", ["AP"])
    await add_project_member(proj["id"], analyst["id"], "analyst", owner["id"])
    await add_project_member(proj["id"], viewer["id"], "viewer", owner["id"])
    P = f"/api/studio/projects/{proj['id']}"
    with _api(qava, otoken) as c:
        env = c.post(P + "/environments", json={"name": "Fx", "base_url": fixture_url, "tier": "TEST",
                                                "credential_username": "tester", "password": "Fixture-Pass-1"}).json()
        c.post(P + "/environments", json={"name": "Live", "base_url": fixture_url, "tier": "PROD"})
        t = c.post(P + "/tests", json={"name": "Owner test"}).json()
    outsider, xtoken = await _user("org_admin")
    await asyncio.to_thread(_perm_checks, qava, atoken, vtoken, xtoken, t["id"], env["id"])


def _perm_checks(base, atoken, vtoken, xtoken, tid, env_id):
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        # Analyst: can author and run, cannot manage environments or secrets, cannot approve
        page = br.new_page(viewport={"width": 1280, "height": 900})
        ui = Studio(page, base)
        ui.open(atoken)
        ui.go("environments")
        assert page.query_selector("#st-body button:has-text('Register environment')") is None
        assert page.query_selector("#st-body button:has-text('Remove')") is None
        ui.go("data")
        page.click("#st-body .st-tabs button:has-text('Secrets')")
        page.wait_for_selector("#st-body .st-card")
        assert "Only environment managers can set secrets" in page.inner_text("#st-body")
        ui.go("builder", tid)
        page.wait_for_selector("#fb-canvas")
        opts = page.eval_on_selector_all("select[aria-label='More actions'] option", "os => os.map(o => o.value)")
        assert "approve" not in opts and "submit" in opts
        # the run dialog never offers the PROD environment
        page.click(".st-head button:has-text('Run')")
        assert "Live" not in page.inner_text("#fbr-env")
        page.close()
        # Viewer: read-only builder, no create buttons
        page = br.new_page(viewport={"width": 1280, "height": 900})
        ui = Studio(page, base)
        ui.open(vtoken)
        ui.go("tests")
        assert page.query_selector("#st-body button:has-text('New test')") is None
        ui.go("builder", tid)
        page.wait_for_selector("#fb-canvas")
        assert page.query_selector("#fb-save") is None and "Read-only" in page.inner_text(".fb2-palette")
        page.close()
        # Same-org admin who is not a member sees no project at all
        page = br.new_page(viewport={"width": 1280, "height": 900})
        ui = Studio(page, base)
        page.add_init_script(f"sessionStorage.setItem('portal_token', {xtoken!r});")
        page.goto(base + "/app/automation-studio")
        page.wait_for_selector("#st-body .st-empty", timeout=20000)
        assert "No projects yet" in page.inner_text("#st-body")
        # Every module in the rail must keep saying so, never call the API with
        # a missing project id ("Input should be a valid integer" regression)
        studio_calls = []
        page.on("request", lambda r: "/api/studio/projects/" in r.url and studio_calls.append(r.url))
        for area in ("tests", "components", "objects", "data", "suites", "runs", "reports", "environments", "governance"):
            page.click(f".st-rail a[data-area='{area}']")
            page.wait_for_timeout(150)
            body = page.inner_text("#st-body")
            assert "No projects yet" in body and "valid integer" not in body, (area, body)
        assert not studio_calls, studio_calls
        assert not ui.errors, ui.errors
        page.close()
        # A module clicked while the project list is still loading opens once it
        # arrives, instead of failing with a request for project "null"
        page = br.new_page(viewport={"width": 1280, "height": 900})
        ui = Studio(page, base)
        bad = []
        page.on("response", lambda r: "/api/studio/" in r.url and r.status >= 400 and bad.append((r.status, r.url)))
        # Delay only the project list, in the page, so the click lands mid-load
        page.add_init_script("""(() => { const f = window.fetch; window.fetch = async (u, o) => {
            if (String(u).endsWith('/api/copilot/projects')) await new Promise((r) => setTimeout(r, 1500));
            return f(u, o); }; })();""")
        page.add_init_script(f"sessionStorage.setItem('portal_token', {atoken!r});")
        page.goto(base + "/app/automation-studio")
        page.wait_for_selector(".st-rail a[data-area='runs']", timeout=20000)
        page.click(".st-rail a[data-area='runs']")
        page.wait_for_function("() => { const h = document.querySelector('#st-body h1'); return h && h.innerText.includes('Execution Centre'); }", timeout=20000)
        assert not bad, bad
        assert not ui.errors, ui.errors
        br.close()


@needs_browser
async def test_api_errors_are_shown_not_swallowed(qava, fixture_url):
    owner, token = await _user("project_admin")
    proj = await create_project(owner["id"], "Err", "Client", ["AP"])
    await asyncio.to_thread(_error_states, qava, token, proj["id"])


def _error_states(base, token, pid):
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        page = br.new_page(viewport={"width": 1280, "height": 900})
        ui = Studio(page, base)
        alerts = []
        page.remove_listener("dialog", ui._dialog)
        page.on("dialog", lambda d: (alerts.append(d.message), d.accept()))
        ui.open(token)
        # Without an environment, Record & Create explains what to do instead of offering a dead button
        ui.go("record")
        assert page.query_selector("#st-body button:has-text('Start recording')") is None
        assert "Register an environment first" in page.inner_text("#st-body")
        # Approving a test with no verification is refused, and the reason is shown
        ui.go("tests")
        page.click("#st-body button:has-text('New test')")
        page.fill("#st-new-name", "No checks")
        ui.modal_click("Create")
        page.wait_for_selector("#fb-canvas")
        page.dblclick(".fb2-pi[data-new='navigate']")
        page.fill("#fbv-value", "login.html")
        page.click("#fb-save")
        page.wait_for_selector(".ui-dialog .field-input")
        page.click(".ui-dialog button.btn-primary")
        page.wait_for_function("() => /Saved version/.test(document.getElementById('st-msg').innerText)", timeout=15000)
        # a draft is never offered Approve (it must be submitted for review first) ...
        assert page.query_selector("select[aria-label='More actions'] option[value='approve']") is None
        # ... and once submitted, its own author is told why Approve is not available to them
        # (the no-verification refusal itself is a server rule: tests/test_automation_studio_e2e.py)
        page.select_option("select[aria-label='More actions']", "submit")
        page.wait_for_selector("#fb-self-approval", timeout=15000)
        assert page.is_disabled("select[aria-label='More actions'] option[value='approve']")
        # A data set with an invalid column name is rejected with the server's message
        ui.go("data")
        page.click("#st-body button:has-text('New data set')")
        page.fill("#ds-name", "Bad")
        page.fill("#ds-grid th input", "bad column!")
        page.press("#ds-grid th input", "Tab")
        ui.modal_click("Save")
        # shown inside the dialog (never a native alert), and the dialog stays open
        page.wait_for_selector("#st-modal .st-modal-err", timeout=10000)
        assert page.inner_text("#st-modal .st-modal-err").strip(), "invalid data set saved without an error"
        assert not alerts, alerts
        assert not ui.errors, ui.errors
        br.close()
