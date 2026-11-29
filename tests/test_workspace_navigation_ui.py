"""Workspace navigation (docs/architecture/navigation/10-workspace-navigation.md),
driven through the real SPA in a real browser.

Same isolated setup as tests/test_navigation_studio_ui.py: temp DB, the QAVA app
on a free port in this process, real clicks, page.go_back() / go_forward() /
reload() and direct URLs. The three journeys from the brief:

1. Release Validation -> 26D -> Automation -> one run -> back to 26D Automation.
2. The same run page opened outside a release (the plain /app/automation
   address), and Automation Studio opened from the sidebar's Automation group.
3. Implementation -> FDD Generation / Configuration Studio -> back to Implementation.
"""
import asyncio
import os
import re

import pytest

from core.database import create_execution_record, create_execution_run, create_project
from test_automation_studio_ui import HAVE_PW, _user, qava  # noqa: F401

pytestmark = pytest.mark.anyio
try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None
needs_browser = pytest.mark.skipif(not HAVE_PW, reason="playwright not installed")

SHOTS = os.environ.get("QAVA_NAV_SHOTS", "")  # optional folder for screenshots


@needs_browser
async def test_workspace_navigation_journeys(qava):
    owner, token = await _user("project_admin")
    proj = await create_project(owner["id"], "Project Alpha", "Client", ["AP"])
    pid = proj["id"]
    # Two automated runs in two releases: the release view must show only its own.
    for run_id, release, result in (("r26d0001aaaa", "26D", "fail"), ("r26c0001bbbb", "26C", "pass")):
        await create_execution_run(run_id, pid, f"tc:{pid}:job:TC-1", "job", "TC-1", "TEST", release, "mock", owner["id"])
        await create_execution_record(pid, "job", "TC-1", "Pay an invoice", "", result, "", owner["id"],
                                      source="automated", run_id=run_id)
    await asyncio.to_thread(_journeys, qava, token)


def _path(page):
    return page.evaluate("location.pathname")


def _wait_path(page, path):
    try:
        page.wait_for_function("p => location.pathname === p", arg=path, timeout=15000)
    except Exception:
        raise AssertionError(f"expected {path}, address is {page.evaluate('location.pathname')}")


def _crumbs(page):
    return page.eval_on_selector_all("#qv-page-crumbs-nav li",
                                     "els => els.map(e => e.textContent.replace('/', '').trim())")


def _section(page, sid):
    return page.evaluate("""s => { const el = document.querySelector(`.sidebar .nav-section[data-section="${s}"]`);
      return { open: el.classList.contains('is-open'), active: el.classList.contains('is-active-section'),
               expanded: el.querySelector('.nav-section-toggle').getAttribute('aria-expanded') }; }""", sid)


def _current_nav(page):
    return page.evaluate("""() => Array.from(document.querySelectorAll('.sidebar .nav-item[aria-current="page"]'))
      .filter(e => e.offsetParent !== null).map(e => e.textContent.trim().replace(/\\s+/g, ' '))""")


def _shot(page, name):
    if SHOTS:
        page.screenshot(path=os.path.join(SHOTS, name + ".png"), full_page=False)


def _journeys(base, token):
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        page = br.new_page(viewport={"width": 1440, "height": 900})
        errors, native = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: (native.append(d.message), d.dismiss()))
        page.add_init_script(f"sessionStorage.setItem('portal_token', {token!r});")

        # ── Journey 1: a release, its Automation, one run, and back ──────────
        page.goto(base + "/app/release-validation")
        page.wait_for_selector(".qv-ws-release", timeout=20000)
        assert _section(page, "release-validation") == {"open": True, "active": True, "expanded": "true"}
        assert _section(page, "implementation") == {"open": False, "active": False, "expanded": "false"}
        assert not page.is_visible(".sidebar .nav-item[data-page='automation']")  # no release open yet
        assert _crumbs(page) == [], "a workspace landing has no trail of its own"
        _shot(page, "1-release-list")

        page.click(".qv-ws-release:has-text('26D')")
        _wait_path(page, "/app/release-validation/26D")
        assert page.inner_text("#qv-release-title").startswith("Release 26D")
        assert page.is_visible("#qv-nav-release") and page.get_attribute("#qv-nav-release", "aria-current") == "page"
        assert page.is_visible(".sidebar .nav-item[data-page='automation']")
        assert _crumbs(page) == ["Release Validation", "26D"]

        page.click(".sidebar .nav-item[data-page='automation']")
        _wait_path(page, "/app/release-validation/26D/automation/coverage")
        page.wait_for_function("() => document.getElementById('automation-summary-bar').innerText.includes('Oracle 26D')", timeout=20000)
        page.wait_for_function("() => document.querySelectorAll('#automation-runs-tbody tr').length === 1 && document.querySelector('#automation-runs-tbody').innerText.includes('26D')", timeout=20000)
        assert "26C" not in page.inner_text("#automation-runs-tbody")
        assert "Release 26D only" in page.inner_text("#automation-history-scope")
        assert "1 run from other releases" in page.inner_text("#automation-history-scope")
        assert "Oracle 26D" in page.inner_text("#automation-summary-bar"), "the summary follows the release too"
        assert "r26c" not in page.inner_text("#automation-kpi-row"), "the last-run card is the release's own run"
        assert _crumbs(page) == ["Release Validation", "26D", "Automation"]
        assert page.inner_text("#qv-parent-link") == "← Back to 26D"
        assert _current_nav(page) == ["Automation"]
        assert _section(page, "release-validation")["active"]
        _shot(page, "2-release-automation")

        page.click("#automation-runs-tbody tr")
        page.wait_for_function("() => /^\\/app\\/release-validation\\/26D\\/automation-run-detail\\/[A-Za-z0-9_-]+$/.test(location.pathname)", timeout=15000)
        run_path = _path(page)
        assert _crumbs(page) == ["Release Validation", "26D", "Automation", "Execution Evidence"]
        assert page.inner_text("#ard-page-back-btn") == "← Back to Automation · 26D"
        assert _current_nav(page) == ["Automation"], "the run keeps its parent highlighted"
        _shot(page, "3-release-run")

        # Reload and a direct link restore the run, the release and the highlight.
        page.reload()
        page.wait_for_function("() => !document.getElementById('ard-page-body').classList.contains('hidden')", timeout=20000)
        assert _path(page) == run_path
        assert _crumbs(page) == ["Release Validation", "26D", "Automation", "Execution Evidence"]
        assert page.inner_text("#ard-page-back-btn") == "← Back to Automation · 26D"
        assert _section(page, "release-validation")["active"]

        page.click("#ard-page-back-btn")
        _wait_path(page, "/app/release-validation/26D/automation/coverage")
        assert _crumbs(page) == ["Release Validation", "26D", "Automation"]
        page.go_back()
        _wait_path(page, run_path)
        page.go_forward()
        _wait_path(page, "/app/release-validation/26D/automation/coverage")

        # Into Automation Studio from the release, and back into the same release.
        assert page.evaluate("_currentPage") == "automation", "a slower replay of the run must not take the page back"
        page.click("#page-automation .page-header button[onclick*=\"'tests'\"]")
        _wait_path(page, "/app/automation-studio/tests")
        page.wait_for_selector("#pd-global-back-btn", state="visible", timeout=20000)
        page.click("#pd-global-back-btn")
        _wait_path(page, "/app/release-validation/26D/automation/coverage")
        assert _crumbs(page) == ["Release Validation", "26D", "Automation"]

        # Breadcrumb release segment returns to the release home.
        page.click("#qv-page-crumbs-nav a:has-text('26D')")
        _wait_path(page, "/app/release-validation/26D")

        # ── Journey 2: the same pages outside a release ────────────────────
        page.goto(base + "/app/automation/coverage")
        page.wait_for_function("() => document.querySelectorAll('#automation-runs-tbody tr').length === 2", timeout=20000)
        assert page.is_hidden("#automation-history-scope")
        assert _crumbs(page) == ["Release Validation", "Release coverage and comparison"]
        assert _current_nav(page) == ["Automation"], "the page on screen keeps its entry even with no release open"
        page.click("#automation-runs-tbody tr:has-text('26C')")
        page.wait_for_function("() => location.pathname.startsWith('/app/automation-run-detail/')", timeout=15000)
        assert page.inner_text("#ard-page-back-btn") == "← Back to Release coverage and comparison"
        assert _crumbs(page) == ["Release Validation", "Release coverage and comparison", "Execution Evidence"]
        page.click("#ard-page-back-btn")
        _wait_path(page, "/app/automation/coverage")

        # An old run address with no id lands on its list.
        page.goto(base + "/app/automation-run-detail")
        _wait_path(page, "/app/automation/coverage")
        # A non-release page under a release is corrected to the release home.
        page.goto(base + "/app/release-validation/26D/knowledge-base")
        _wait_path(page, "/app/release-validation/26D")

        # Automation Studio from the sidebar's Automation group (a collapsed section).
        page.goto(base + "/app/implementation")
        page.wait_for_selector("#qv-implementation-landing .qv-ws-card", timeout=20000)
        assert not page.is_visible(".sidebar .nav-subitem[data-studio-area='runs']")
        page.click(".nav-section[data-section='automation'] .nav-section-toggle")
        assert _section(page, "automation") == {"open": True, "active": False, "expanded": "true"}
        assert _section(page, "implementation")["open"], "the active section stays open"
        page.click(".sidebar .nav-subitem[data-studio-area='runs']")
        _wait_path(page, "/app/automation-studio/runs")
        page.wait_for_function("() => (document.getElementById('st-crumb') || {}).innerText === 'Execution Centre'", timeout=20000)

        # ── Journey 3: Implementation -> FDD Generation / Configuration Studio -> back ──
        page.goto(base + "/app/implementation")
        page.wait_for_selector("#qv-implementation-landing .qv-ws-card", timeout=20000)
        page.wait_for_function("() => document.getElementById('qv-implementation-subtitle').innerText.includes('Project Alpha')", timeout=15000)
        assert _section(page, "implementation") == {"open": True, "active": True, "expanded": "true"}
        _shot(page, "4-implementation")
        page.click("#qv-implementation-landing .qv-ws-card:has-text('FDD Generation')")
        _wait_path(page, "/app/fdd")
        assert _crumbs(page) == ["Implementation", "Project Alpha", "FDD Generation"]
        assert page.inner_text("#qv-parent-link") == "← Back to Implementation"
        assert page.is_hidden("#pd-global-back-bar"), "one back control only"
        _shot(page, "5-fdd")
        page.click("#qv-parent-link")
        _wait_path(page, "/app/implementation")
        page.go_back()
        _wait_path(page, "/app/fdd")
        page.reload()
        page.wait_for_function("() => document.querySelectorAll('#qv-page-crumbs-nav li').length === 3", timeout=20000)
        assert _crumbs(page) == ["Implementation", "Project Alpha", "FDD Generation"]

        page.click(".sidebar .nav-item[data-page='config-studio']")
        _wait_path(page, "/app/config-studio")
        assert _crumbs(page) == ["Implementation", "Project Alpha", "Configuration Studio"]
        page.click("#qv-page-crumbs-nav a:has-text('Implementation')")
        _wait_path(page, "/app/implementation")

        # ── keyboard: a sidebar entry is reachable, visibly focused and opens with Enter ──
        page.focus(".sidebar .nav-item[data-page='implementation']")
        page.keyboard.press("Tab")                                   # keyboard focus, so :focus-visible applies
        assert page.evaluate("() => document.activeElement.dataset.page") == "fdd"
        outline = page.evaluate("() => getComputedStyle(document.activeElement).outlineStyle")
        page.keyboard.press("Enter")
        _wait_path(page, "/app/fdd")
        assert page.get_attribute(".sidebar .nav-item[data-page='fdd']", "tabindex") == "0"
        page.focus(".nav-section[data-section='knowledge'] .nav-section-toggle")
        page.keyboard.press("Enter")
        assert _section(page, "knowledge")["expanded"] == "true"

        # ── a scoped client account: one flat list of its allowed pages, nothing else ──
        page.evaluate("_applyFeatureScope({email: 'client@example.com', allowed_features: ['projects', 'impact', 'automation', 'fdd']})")
        page.wait_for_function("() => document.querySelector('.sidebar').classList.contains('nav-flat')", timeout=10000)
        visible = page.evaluate("""() => Array.from(document.querySelectorAll('.sidebar .nav-item'))
          .filter(e => e.offsetParent !== null).map(e => e.dataset.page || e.dataset.studioArea || e.id)""")
        assert visible == ["projects", "impact", "automation", "fdd"], visible   # Dashboard, then its groups in sidebar order
        # Groups are always-open labels, not controls: visible, only for groups the account has, out of the Tab order.
        headers = page.evaluate("""() => Array.from(document.querySelectorAll('.nav-section-toggle'))
          .filter(b => b.offsetParent !== null).map(b => [b.textContent.trim(), b.tabIndex])""")
        assert headers == [["Release Validation", -1], ["Implementation", -1]], headers
        page.click(".nav-section[data-section='implementation'] .nav-section-toggle", force=True)
        assert page.is_visible(".sidebar .nav-item[data-page='fdd']")      # still open after a click on its label
        # No entry is indented as if it had a parent the flat list does not show.
        pads = page.evaluate("""() => Array.from(document.querySelectorAll('.sidebar .nav-item'))
          .filter(e => e.offsetParent !== null).map(e => getComputedStyle(e).paddingLeft)""")
        assert len(set(pads)) == 1, pads        # same indent everywhere in the groups
        # The trail matches that sidebar: the page under its own sidebar name, never a hidden workspace.
        page.click(".sidebar .nav-item[data-page='impact']")
        _wait_path(page, "/app/impact")
        crumb = page.inner_text("#qv-page-crumbs").replace("\n", " ")
        side = page.evaluate("""() => Array.from(document.querySelector(".sidebar .nav-item[data-page='impact']").childNodes)
          .filter(n => n.nodeType === 3).map(n => n.textContent).join(' ').replace(/\\s+/g, ' ').trim()""")
        assert crumb.endswith(side), (crumb, side)
        assert "Release Validation" not in crumb and "Implementation" not in crumb, crumb
        assert not page.is_visible("#qv-parent-link")
        _shot(page, "6-scoped-account")

        assert not errors, errors
        assert not native, native
        br.close()
    assert outline != "none", outline
