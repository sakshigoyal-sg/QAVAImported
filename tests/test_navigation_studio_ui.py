"""Navigation roadmap Stages B-D, driven through the real SPA in a real browser.

Same isolated setup as tests/test_automation_studio_ui.py (temp DB, the QAVA
app on a free port in this process). Everything here uses real clicks,
page.go_back() / go_forward() / reload() and direct URLs, because calling
stGo() from the test would skip exactly the history handling under test.

Conventions under test: docs/architecture/navigation/08-routing-and-return-conventions.md
"""
import asyncio
import json
import re

import pytest

from core.database import create_project
from test_automation_studio_ui import HAVE_PW, _api, _user, qava  # noqa: F401

pytestmark = pytest.mark.anyio
try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None
needs_browser = pytest.mark.skipif(not HAVE_PW, reason="playwright not installed")

STUDIO = "/app/automation-studio"
RECORD_URL = re.compile(r"^/app/automation-studio(/[a-z-]+(/[0-9]+(/training-guide)?)?)?$")


@needs_browser
async def test_studio_routes_back_control_and_unsaved_changes(qava):
    owner, token = await _user("project_admin")
    proj = await create_project(owner["id"], "Nav", "Client", ["AP"])
    await asyncio.to_thread(_studio_navigation, qava, token, proj["id"])


def _path(page):
    return page.evaluate("location.pathname")


def _wait_path(page, path):
    page.wait_for_function("p => location.pathname === p", arg=path, timeout=15000)


def _wait_builder(page, key):
    page.wait_for_function("k => { const h = document.querySelector('#st-body h1'); return h && h.innerText.includes(k); }", arg=key, timeout=20000)


def _wait_heading(page, text):
    page.wait_for_function("t => { const h = document.querySelector('#st-body h1'); return h && h.innerText.trim() === t; }", arg=text, timeout=20000)


def _studio_navigation(base, token, pid):
    api = _api(base, token)
    P = f"/api/studio/projects/{pid}"
    a = api.post(P + "/tests", json={"name": "Nav alpha"}).json()
    b = api.post(P + "/tests", json={"name": "Other beta"}).json()
    comp = api.post(P + "/tests", json={"name": "Nav part", "kind": "component"}).json()
    assert a.get("id") and b.get("id") and comp.get("id"), (a, b, comp)
    assert comp.get("kind") == "component", comp

    with sync_playwright() as pw:
        br = pw.chromium.launch()
        page = br.new_page(viewport={"width": 1440, "height": 900})
        errors, native = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: (native.append(d.message), d.dismiss()))
        page.add_init_script(f"sessionStorage.setItem('portal_token', {token!r});")
        seen_paths = []

        def note():
            seen_paths.append(_path(page))

        # ── the old bookmark still lands on Overview and keeps its address ──
        page.goto(base + STUDIO)
        page.wait_for_selector("#st-body h1", timeout=20000)
        assert _path(page) == STUDIO
        assert page.inner_text("#st-crumb") == "Overview"

        # ── a rail area has its own address ──
        page.click(".st-rail a[data-area='tests']")
        _wait_heading(page, "Test Repository")
        _wait_path(page, STUDIO + "/tests")
        # filter the list, then open a record
        page.fill("#st-repo-q", "Nav")
        page.press("#st-repo-q", "Enter")
        page.wait_for_function("() => document.querySelectorAll('#st-body tr[data-rec]').length === 1", timeout=15000)
        page.click("#st-body .st-seg button:has-text('Draft')")
        page.wait_for_function("() => document.querySelector('#st-body .st-seg button.active').innerText === 'Draft'", timeout=15000)
        assert _path(page) == STUDIO + "/tests"                      # search text and filters never reach the URL
        page.click(f"#st-body tr[data-rec='{a['id']}']")
        _wait_builder(page, a["test_key"])
        _wait_path(page, f"{STUDIO}/tests/{a['id']}")
        note()
        assert page.inner_text("#st-back") == "← Back to Test Repository"
        crumbs = page.eval_on_selector_all("#st-crumbs li", "els => els.map(e => e.textContent.replace('/', '').trim())")
        assert crumbs == ["Automation Studio", "Test Repository", a["test_key"]], crumbs
        assert page.get_attribute(".st-rail a[data-area='builder']", "aria-current") == "page"

        # ── browser Back: the list, with its search, state chip and the row marked ──
        page.go_back()
        _wait_heading(page, "Test Repository")
        assert _path(page) == STUDIO + "/tests"
        assert page.input_value("#st-repo-q") == "Nav"
        assert page.inner_text("#st-body .st-seg button.active") == "Draft"
        page.wait_for_selector(f"#st-body tr[data-rec='{a['id']}'].st-row-return", timeout=10000)
        # ── browser Forward: the same test again ──
        page.go_forward()
        _wait_builder(page, a["test_key"])
        assert _path(page) == f"{STUDIO}/tests/{a['id']}"
        assert page.inner_text("#st-back") == "← Back to Test Repository"

        # ── the back control uses the browser's own Back when the origin is right beneath ──
        page.go_back()
        _wait_heading(page, "Test Repository")
        page.click(f"#st-body tr[data-rec='{a['id']}']")
        _wait_builder(page, a["test_key"])
        page.click("#st-back")
        _wait_heading(page, "Test Repository")
        assert _path(page) == STUDIO + "/tests"
        page.go_forward()                                            # so Forward returns to the record
        _wait_builder(page, a["test_key"])
        assert _path(page) == f"{STUDIO}/tests/{a['id']}"

        # ── Components keeps its own filters (the Test Repository's "Nav"/Draft are not applied) ──
        page.click(".st-rail a[data-area='components']")
        _wait_heading(page, "Components")
        _wait_path(page, STUDIO + "/components")
        assert page.input_value("#st-repo-q") == ""
        assert page.inner_text("#st-body .st-seg button.active") == "Any state"
        page.click(f"#st-body tr[data-rec='{comp['id']}']")
        _wait_builder(page, comp["test_key"])
        _wait_path(page, f"{STUDIO}/components/{comp['id']}")
        note()
        assert page.inner_text("#st-back") == "← Back to Components"
        page.click(".st-rail a[data-area='tests']")
        _wait_heading(page, "Test Repository")
        assert page.input_value("#st-repo-q") == "Nav"               # and the Test Repository still has its own

        # ── the label names the screen the record was opened from (Reports & Analytics) ──
        page.click(".st-rail a[data-area='reports']")
        _wait_heading(page, "Reports & Analytics")
        _wait_path(page, STUDIO + "/reports")
        page.evaluate("id => stGo('builder', id)", b["id"])           # a Reports row calls exactly this
        _wait_builder(page, b["test_key"])
        assert page.inner_text("#st-back") == "← Back to Reports & Analytics"
        note()
        # a rail click clears the trail: the same test now falls back to its list
        page.click(".st-rail a[data-area='builder']")
        _wait_builder(page, b["test_key"])
        assert page.inner_text("#st-back") == "← Back to Test Repository"

        # ── deep link and reload restore the record; no origin means the parent list ──
        page.goto(f"{base}{STUDIO}/tests/{a['id']}")
        _wait_builder(page, a["test_key"])
        assert _path(page) == f"{STUDIO}/tests/{a['id']}"
        assert page.inner_text("#st-back") == "← Back to Test Repository"
        page.reload()
        _wait_builder(page, a["test_key"])
        assert _path(page) == f"{STUDIO}/tests/{a['id']}"
        # a component reached through /tests/<id> is corrected to its real parent, in place
        page.goto(f"{base}{STUDIO}/tests/{comp['id']}")
        _wait_builder(page, comp["test_key"])
        _wait_path(page, f"{STUDIO}/components/{comp['id']}")
        assert page.inner_text("#st-back") == "← Back to Components"

        # ── a record that does not exist: its list, the address replaced, a plain message ──
        page.goto(f"{base}{STUDIO}/tests/99999999")
        _wait_heading(page, "Test Repository")
        _wait_path(page, STUDIO + "/tests")
        page.wait_for_function("() => /not available in this project/.test(document.getElementById('st-msg').innerText)", timeout=10000)
        page.goto(f"{base}{STUDIO}/runs/99999999")
        _wait_heading(page, "Execution Centre")
        _wait_path(page, STUDIO + "/runs")
        # ── unknown area and a non-integer id are corrected, never an error page ──
        page.goto(f"{base}{STUDIO}/nope")
        page.wait_for_selector("#st-body h1", timeout=20000)
        _wait_path(page, STUDIO)
        page.goto(f"{base}{STUDIO}/tests/TC-0001")
        _wait_heading(page, "Test Repository")
        _wait_path(page, STUDIO + "/tests")

        # ── Save version stays in the editor and adds no history entry ──
        page.goto(f"{base}{STUDIO}/tests/{a['id']}")
        _wait_builder(page, a["test_key"])
        page.wait_for_selector("#fb-canvas")
        page.dblclick(".fb2-pi[data-new='navigate']")
        page.fill("#fbv-value", "login.html")
        assert page.evaluate("stHasUnsavedChanges()") is True
        before = page.evaluate("history.length")
        page.click("#fb-save")
        page.wait_for_selector(".ui-dialog .field-input")
        page.click(".ui-dialog button.btn-primary")
        page.wait_for_function("() => /Saved version/.test(document.getElementById('st-msg').innerText)", timeout=15000)
        assert page.evaluate("history.length") == before
        assert _path(page) == f"{STUDIO}/tests/{a['id']}"
        assert page.inner_text("#st-back") == "← Back to Test Repository"

        # ── unsaved edits: every way out asks with the portal dialog; Stay keeps edits and address ──
        def make_dirty():
            page.dblclick(".fb2-pi[data-new='navigate']")
            page.wait_for_function("() => stHasUnsavedChanges()", timeout=10000)

        def stay():
            page.wait_for_selector(".ui-dialog", timeout=10000)
            assert "unsaved changes in " + a["test_key"] in page.inner_text(".ui-dialog")
            page.click(".ui-dialog [data-dialog-cancel]")
            page.wait_for_selector(".ui-dialog", state="detached", timeout=10000)
            assert page.evaluate("stHasUnsavedChanges()") is True
            page.wait_for_function("p => location.pathname === p", arg=f"{STUDIO}/tests/{a['id']}", timeout=10000)
            assert page.query_selector("#fb-canvas") is not None

        # give this record an entry beneath it, so browser Back has somewhere to go inside the Studio
        page.click(".st-rail a[data-area='tests']")
        _wait_heading(page, "Test Repository")
        page.click("#st-body .st-seg button:has-text('Any state')")
        page.wait_for_selector(f"#st-body tr[data-rec='{a['id']}']")
        page.click(f"#st-body tr[data-rec='{a['id']}']")
        _wait_builder(page, a["test_key"])
        page.wait_for_selector("#fb-canvas")
        make_dirty()
        page.click(".st-rail a[data-area='runs']"); stay()            # rail click
        page.click("#st-back"); stay()                                # back control
        page.go_back(); stay()                                        # browser Back
        page.click(".st-rail-foot a"); stay()                         # "All QAVA modules" (leaves the Studio)
        page.click("#st-crumbs li:nth-last-child(2) a"); stay()       # breadcrumb link (its list)
        # Leave proceeds and discards
        page.click(".st-rail a[data-area='runs']")
        page.wait_for_selector(".ui-dialog", timeout=10000)
        page.click(".ui-dialog button.btn-danger")
        _wait_heading(page, "Execution Centre")
        _wait_path(page, STUDIO + "/runs")
        assert page.evaluate("stHasUnsavedChanges()") is False

        # ── a Studio modal owns no history entry: Back closes it and navigates ──
        page.click(".st-rail a[data-area='tests']")
        _wait_heading(page, "Test Repository")
        n = page.evaluate("history.length")
        page.click("#st-body button:has-text('New test')")
        page.wait_for_selector("#st-modal")
        assert page.evaluate("history.length") == n
        page.go_back()
        page.wait_for_selector("#st-modal", state="detached", timeout=10000)
        _wait_heading(page, "Execution Centre")

        # ── deleting the open test replaces its address with the list ──
        page.goto(f"{base}{STUDIO}/tests/{b['id']}")
        _wait_builder(page, b["test_key"])
        n = page.evaluate("history.length")
        page.select_option("select[aria-label='More actions']", "delete")
        page.wait_for_selector(".ui-dialog")
        page.click(".ui-dialog button.btn-danger")
        _wait_heading(page, "Test Repository")
        _wait_path(page, STUDIO + "/tests")
        assert page.evaluate("history.length") == n

        # ── Stage C: legacy entry points resolve into the Studio, with the address corrected ──
        page.goto(base + "/app/flow-builder")
        _wait_heading(page, "Test Discovery")
        _wait_path(page, STUDIO + "/discovery")
        assert page.evaluate("document.getElementById('page-flow-builder').classList.contains('hidden')") is True
        page.goto(base + "/app/automation/repository")
        _wait_heading(page, "Test Repository")
        _wait_path(page, STUDIO + "/tests")
        # the command palette offers the Studio and no longer the legacy Flow Builder
        cmds = page.evaluate("PRODUCT_COMMANDS.map(c => c[2])")
        assert "automation-studio" in cmds and "flow-builder" not in cmds
        # navigateTo('flow-builder') from any old call site lands in Test Discovery
        page.evaluate("navigateTo('flow-builder')")
        _wait_heading(page, "Test Discovery")
        assert _path(page) == STUDIO + "/discovery"

        # ── Stage C: the scenario library lives in Test Discovery ──
        page.click("#st-body .st-tabs button:has-text('Scenario library')")
        page.wait_for_function("() => /No scenario library is registered/.test(document.getElementById('st-disc-tab').innerText)", timeout=15000)

        # with a registered library (the three routes it uses are answered here, in the same shapes the
        # real ones return) a scenario becomes a draft test opened in this Flow Builder
        calls = []
        lib = {"id": 1, "scenarios": [
            {"canonical_id": "OTM-001", "title": "Plan a shipment", "journey_name": "Plan", "trigger_text": "An order release arrives",
             "business_outcome": "A planned shipment exists", "automation_design_classification": "CANDIDATE",
             "ai_functional_review_status": "REVIEWED", "oracle_source_url": "javascript:alert(1)", "oracle_source_title": "Doc"},
            {"canonical_id": "OTM-002", "title": "Blocked one", "journey_name": "Settle", "trigger_text": "x", "business_outcome": "y",
             "automation_design_classification": "BLOCKED_NEEDS_EVIDENCE", "blocking_reason": "No evidence yet"}],
            "project_overlay": {"overlay": {}}, "project_journey_draft": {"steps": []}}

        def fulfil(route, body, status=200):
            calls.append((route.request.method, re.sub(r"^https?://[^/]+", "", route.request.url)))
            route.fulfill(status=status, content_type="application/json", body=json.dumps(body))

        page.route(f"**/api/copilot/projects/{pid}/otm-scenario-library", lambda r: fulfil(r, lib))
        page.route(f"**/api/copilot/projects/{pid}/flows", lambda r: fulfil(r, {"flow": {"id": 5}, "version": {"id": 55}}, 201) if r.request.method == "POST" else r.continue_())
        page.route(f"**/api/copilot/projects/{pid}/flow-versions/55/generate-from-otm-scenario", lambda r: fulfil(r, {"version": {"id": 55, "flow_id": 5}}))
        page.route(f"**{P}/migration/import", lambda r: fulfil(r, {"result": "NEEDS_REVIEW", "test": {"id": a["id"], "test_key": a["test_key"]}}, 201))
        page.click("#st-body .st-tabs button:has-text('Documents')")
        page.click("#st-body .st-tabs button:has-text('Scenario library')")
        page.wait_for_selector("#st-scn-table tr")
        assert page.eval_on_selector_all("#st-scn-table tr", "r => r.length") == 2
        page.click("#st-scn-table tr:has-text('OTM-002')")
        page.wait_for_selector("#st-scn-create")
        assert page.is_disabled("#st-scn-create") and "No evidence yet" in page.inner_text("#st-scn-detail")
        page.click("#st-scn-table tr:has-text('OTM-001')")
        page.wait_for_function("() => document.querySelector('#st-scn-detail h3').innerText.includes('OTM-001')")
        assert page.get_attribute("#st-scn-detail a[target=_blank]", "href") == "#"   # a non-http source link is neutralised
        assert page.is_enabled("#st-scn-create")
        page.click("#st-scn-create")
        _wait_builder(page, a["test_key"])
        _wait_path(page, f"{STUDIO}/tests/{a['id']}")
        assert page.inner_text("#st-back") == "← Back to Test Discovery"
        assert [c[1].split("/")[-1] for c in calls if c[0] == "POST"] == ["flows", "generate-from-otm-scenario", "import"]
        sent = [c for c in calls if c[0] == "POST"]
        assert sent[1][1].endswith("/flow-versions/55/generate-from-otm-scenario")
        page.unroute_all()

        # the labelled fallback is the only way into the legacy page
        page.click("#st-back")
        _wait_heading(page, "Test Discovery")
        page.click("#st-body .st-tabs button:has-text('Scenario library')")
        page.wait_for_selector("#st-disc-tab a:has-text('open the earlier Flow Builder')")
        page.click("#st-disc-tab a:has-text('open the earlier Flow Builder')")
        page.wait_for_function("() => !document.getElementById('page-flow-builder').classList.contains('hidden')", timeout=10000)
        assert _path(page) == "/app/flow-builder"
        assert page.inner_text("#qv-page-crumbs").replace("\n", " ").startswith("Automation Studio")
        assert "Flow Builder (earlier version)" in page.inner_text("#qv-page-crumbs")
        assert "active" in page.get_attribute(".nav-item[data-page='automation-studio']", "class")

        # ── the release coverage page: renamed, no duplicate repository tab, links into the Studio ──
        page.goto(base + "/app/automation")
        page.wait_for_function("() => !document.getElementById('page-automation').classList.contains('hidden')", timeout=15000)
        assert page.inner_text("#page-automation h1.page-title") == "Release coverage and comparison"
        assert page.title() == "Release coverage and comparison · QAVA"
        assert page.query_selector("#automation-tab-repository") is None
        assert "Release coverage and comparison" in page.inner_text(".nav-item[data-page='automation']")
        page.click("#page-automation button:has-text('Reports and analytics in Automation Studio')")
        _wait_heading(page, "Reports & Analytics")
        _wait_path(page, STUDIO + "/reports")
        page.go_back()                                               # one hop, one history entry
        page.wait_for_function("() => !document.getElementById('page-automation').classList.contains('hidden')", timeout=15000)
        assert _path(page).startswith("/app/automation")

        # ── account menu: change password and log out of all devices (portal dialogs, no native prompt) ──
        page.click(".sidebar-user button[aria-label='Account']")
        page.click("#account-menu button:has-text('Change password')")
        page.wait_for_selector("#account-dialog")
        kinds = page.eval_on_selector_all("#account-dialog input", "els => els.map(e => e.type + ':' + e.autocomplete)")
        assert kinds == ["password:current-password", "password:new-password", "password:new-password"], kinds
        page.fill("#account-current-password", "Correct-Horse-1")
        page.fill("#account-new-password", "short")
        page.fill("#account-confirm-password", "short")
        page.click("#account-password-submit")
        assert "12 or more characters" in page.inner_text("#account-password-error")
        page.fill("#account-new-password", "A-much-longer-passphrase-1")
        page.fill("#account-confirm-password", "A-much-longer-passphrase-2")
        page.click("#account-password-submit")
        assert "do not match" in page.inner_text("#account-password-error")
        sent = []
        page.route("**/auth/change-password", lambda r: (sent.append(r.request.post_data_json), r.fulfill(
            status=401, content_type="application/json", body=json.dumps({"detail": "Current password is incorrect."})))[1])
        page.fill("#account-confirm-password", "A-much-longer-passphrase-1")
        page.click("#account-password-submit")
        page.wait_for_function("() => /Current password is incorrect/.test(document.getElementById('account-password-error').innerText)")
        assert sent == [{"current_password": "Correct-Horse-1", "new_password": "A-much-longer-passphrase-1"}]
        page.unroute_all()
        page.route("**/auth/change-password", lambda r: r.fulfill(status=200, content_type="application/json",
                                                                  body=json.dumps({"access_token": token, "token_type": "bearer"})))
        page.click("#account-password-submit")
        page.wait_for_selector("#account-dialog", state="detached")
        page.wait_for_function("() => /Password changed\\. Other sessions were signed out\\./.test(document.body.innerText)")
        assert page.evaluate("sessionStorage.getItem('portal_token')") == token
        page.unroute_all()
        out_calls = []
        page.route("**/auth/logout-all", lambda r: (out_calls.append(r.request.method), r.fulfill(status=200, content_type="application/json", body="{}"))[1])
        page.click(".sidebar-user button[aria-label='Account']")
        page.click("#account-menu button:has-text('Log out of all devices')")
        page.wait_for_selector(".ui-dialog")
        page.click(".ui-dialog button.btn-danger")
        page.wait_for_function("() => sessionStorage.getItem('portal_token') === null")
        assert out_calls == ["POST"]

        # ── across everything above ──
        assert not native, native                                    # never a native confirm/alert/prompt
        assert not errors, errors
        for p in seen_paths:
            assert RECORD_URL.match(p), p                            # only area segments and integer ids
        assert "token" not in " ".join(seen_paths)
        br.close()
