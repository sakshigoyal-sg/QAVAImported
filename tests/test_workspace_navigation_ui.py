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
import json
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


def _rail(page):
    """The workspace the rail marks as current, the icons shown, and the pane's title."""
    return page.evaluate("""() => ({
      active: (document.querySelector('.qv-rail-btn[aria-current]') || {dataset: {}}).dataset.section,
      shown: Array.from(document.querySelectorAll('.qv-rail-btn[data-section]')).filter(b => b.offsetParent !== null).map(b => b.dataset.section),
      title: document.getElementById('qv-pane-title').textContent })""")


def _pane_items(page):
    """Pages listed in the pane right now (the open workspace's entries, nothing from other workspaces)."""
    return page.evaluate("""() => Array.from(document.querySelectorAll('.sidebar .nav-item'))
      .filter(e => e.offsetParent !== null).map(e => e.dataset.page || e.dataset.studioArea || e.id || e.textContent.trim())""")


def _current_nav(page):
    return page.evaluate("""() => Array.from(document.querySelectorAll('.sidebar .nav-item[aria-current="page"], .sidebar .nav-item.has-sections[aria-current="true"]'))
      .filter(e => e.offsetParent !== null && !e.classList.contains('qv-section-item')).map(e => e.textContent.trim().replace(/\\s+/g, ' '))""")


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
        rail = _rail(page)
        assert rail["active"] == "release-validation" and rail["title"] == "Release Validation", rail
        assert rail["shown"] == ["projects", "release-validation", "implementation", "automation", "knowledge", "administration"], rail
        assert _pane_items(page) == ["release-validation", "platform-intel", "taxonomy-coverage"], _pane_items(page)  # only this workspace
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
        assert _rail(page)["active"] == "release-validation"
        _shot(page, "2-release-automation")

        page.evaluate("window.scrollTo(0, 300)")                     # a page opens at its top, not where the last one was left
        page.click("#automation-runs-tbody tr")
        page.wait_for_function("() => /^\\/app\\/release-validation\\/26D\\/automation-run-detail\\/[A-Za-z0-9_-]+$/.test(location.pathname)", timeout=15000)
        run_path = _path(page)
        assert _crumbs(page) == ["Release Validation", "26D", "Automation", "Execution Evidence"]
        assert page.evaluate("window.scrollY") == 0, "the run opens at its top, with the heading and Back control in view"
        assert page.inner_text("#ard-page-back-btn") == "← Back to Automation · 26D"
        assert _current_nav(page) == ["Automation"], "the run keeps its parent highlighted"
        _shot(page, "3-release-run")

        # The Automation views stay in the pane while a run is open, and each one shows its own content.
        labels = "els => els.map(e => e.firstChild.textContent)"
        assert page.eval_on_selector_all(".sidebar .qv-section-item", labels) == ["Coverage", "Release comparison", "Failed and impacted tests"]
        assert not page.is_visible(".sidebar .qv-section-item.active"), "a run belongs to no single view"
        assert not page.evaluate("document.body.classList.contains('qv-pane-hidden')")
        page.click(".sidebar .qv-section-item:has-text('Release comparison')")
        _wait_path(page, "/app/release-validation/26D/automation/comparison")
        assert page.is_hidden("#automation-dashboard") and page.is_visible("#automation-panel-comparison")
        assert page.is_hidden("#automation-panel-impacted")
        page.click(".sidebar .qv-section-item:has-text('Failed and impacted tests')")
        _wait_path(page, "/app/release-validation/26D/automation/impacted")
        assert page.is_visible("#automation-panel-impacted") and page.is_hidden("#automation-panel-comparison") and page.is_hidden("#automation-dashboard")
        page.click(".sidebar .qv-section-item:has-text('Coverage')")
        _wait_path(page, "/app/release-validation/26D/automation/coverage")
        assert page.is_visible("#automation-dashboard") and page.is_hidden("#automation-panel-impacted")
        assert page.is_hidden("#qv-auto-tabs"), "the page's own tab strip steps aside while the pane is open"
        page.click("#automation-runs-tbody tr")
        page.wait_for_function("() => /^\\/app\\/release-validation\\/26D\\/automation-run-detail\\/[A-Za-z0-9_-]+$/.test(location.pathname)", timeout=15000)

        # Reload and a direct link restore the run, the release and the highlight.
        page.reload()
        page.wait_for_function("() => !document.getElementById('ard-page-body').classList.contains('hidden')", timeout=20000)
        assert _path(page) == run_path
        assert _crumbs(page) == ["Release Validation", "26D", "Automation", "Execution Evidence"]
        assert page.inner_text("#ard-page-back-btn") == "← Back to Automation · 26D"
        assert _rail(page)["active"] == "release-validation"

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

        # The Automation workspace opens Automation Studio (full width, with its own rail and Back control).
        page.goto(base + "/app/implementation")
        page.wait_for_selector("#qv-implementation-landing .qv-ws-card", timeout=20000)
        page.click(".qv-rail-btn[data-section='automation']")
        page.wait_for_function("() => location.pathname.startsWith('/app/automation-studio')", timeout=20000)
        assert page.evaluate("document.body.classList.contains('studio-fullwidth')")
        assert not page.is_visible("#qv-rail"), "the Studio brings its own navigation"

        # ── Journey 3: Implementation -> FDD Generation / Configuration Studio -> back ──
        page.goto(base + "/app/implementation")
        page.wait_for_selector("#qv-implementation-landing .qv-ws-card", timeout=20000)
        page.wait_for_function("() => document.getElementById('qv-implementation-subtitle').innerText.includes('Project Alpha')", timeout=15000)
        assert _rail(page)["active"] == "implementation"
        assert _pane_items(page)[0] == "implementation" and "fdd" in _pane_items(page) and "impact" not in _pane_items(page)
        _shot(page, "4-implementation")
        page.click("#qv-implementation-landing .qv-ws-card:has-text('FDD Generation')")
        _wait_path(page, "/app/functional-design-documents")
        assert _crumbs(page) == ["Implementation", "Project Alpha", "FDD Generation"]
        assert page.inner_text("#qv-parent-link") == "← Back to Implementation"
        assert page.is_hidden("#pd-global-back-bar"), "one back control only"
        _shot(page, "5-fdd")
        page.click("#qv-parent-link")
        _wait_path(page, "/app/implementation")
        page.go_back()
        _wait_path(page, "/app/functional-design-documents")
        page.reload()
        page.wait_for_function("() => document.querySelectorAll('#qv-page-crumbs-nav li').length === 3", timeout=20000)
        assert _crumbs(page) == ["Implementation", "Project Alpha", "FDD Generation"]

        page.click(".sidebar .nav-item[data-page='config-studio']")
        _wait_path(page, "/app/config-studio/documents")
        assert _crumbs(page) == ["Implementation", "Project Alpha", "Configuration Studio"]
        page.click("#qv-page-crumbs-nav a:has-text('Implementation')")
        _wait_path(page, "/app/implementation")

        # ── keyboard: rail icons and pane entries are reachable, visibly focused, and open with Enter ──
        page.focus(".sidebar .nav-item[data-page='implementation']")
        page.keyboard.press("Tab")                                   # keyboard focus, so :focus-visible applies
        assert page.evaluate("() => document.activeElement.dataset.page") == "fdd"
        outline = page.evaluate("() => getComputedStyle(document.activeElement).outlineStyle")
        page.keyboard.press("Enter")
        _wait_path(page, "/app/functional-design-documents")
        page.focus(".qv-rail-btn[data-section='knowledge']")
        assert page.evaluate("() => getComputedStyle(document.activeElement).outlineStyle") != "none"
        page.keyboard.press("Enter")
        page.wait_for_function("() => location.pathname === '/app/copilot'", timeout=15000)
        assert _rail(page)["active"] == "knowledge" and _rail(page)["title"] == "Knowledge"

        # ── the pane hides and shows; the rail stays; the page takes the width ──
        width_open = page.evaluate("() => document.getElementById('main-content').getBoundingClientRect().left")
        page.click("#qv-pane-hide")
        assert page.evaluate("document.body.classList.contains('qv-pane-hidden')")
        assert not page.is_visible(".sidebar") and page.is_visible("#qv-rail")
        assert page.is_visible("#qv-pane-toggle"), "the way back is at the top of the rail"
        assert page.get_attribute("#qv-pane-toggle", "aria-expanded") == "false"
        assert page.evaluate("document.activeElement.id") == "qv-pane-toggle", "focus moves to the control that brings it back"
        assert page.evaluate("() => document.getElementById('main-content').getBoundingClientRect().left") < width_open
        page.click(".qv-rail-btn[data-section='release-validation']")      # navigation still works with it hidden
        _wait_path(page, "/app/release-validation/26D")                     # back into the release that is open
        assert not page.is_visible(".sidebar")
        page.reload()                                                       # the choice is remembered
        page.wait_for_selector("#qv-rail", timeout=20000)
        assert page.evaluate("document.body.classList.contains('qv-pane-hidden')")
        page.keyboard.press("Tab")
        page.focus("#qv-pane-toggle")
        page.keyboard.press("Enter")
        assert page.is_visible(".sidebar") and page.get_attribute("#qv-pane-toggle", "aria-expanded") == "true"
        assert not page.is_visible("#qv-pane-toggle"), "one hide control only: the pane's own header has it"

        # ── a sub-menu collapses; the page on screen always stays listed ──
        page.goto(base + "/app/release-validation/26D/feature-adoption")
        page.wait_for_selector(".sidebar .nav-item[data-page='feature-adoption'].active", timeout=20000)
        assert page.is_visible(".sidebar .nav-item[data-page='automation']")
        page.click("#qv-nav-release .qv-group-toggle")
        assert page.get_attribute("#qv-nav-release .qv-group-toggle", "aria-expanded") == "false"
        assert not page.is_visible(".sidebar .nav-item[data-page='automation']")
        assert page.is_visible(".sidebar .nav-item[data-page='feature-adoption']"), "the current page stays visible"
        assert _path(page) == "/app/release-validation/26D/feature-adoption", "collapsing never navigates"
        page.focus("#qv-nav-release .qv-group-toggle")
        page.keyboard.press("Enter")
        assert page.is_visible(".sidebar .nav-item[data-page='automation']")

        # ── the Dashboard pane: the project's views, and where to go from the health picture ──
        page.click(".qv-rail-btn[data-section='projects']")
        page.wait_for_selector("#qv-pane-projects .qv-view:has-text('Health Dashboard')", timeout=20000)  # the Projects list link shows first, the views follow once a project opens
        labels = page.eval_on_selector_all("#qv-pane-projects > *", "els => els.map(e => e.textContent.trim())")
        assert labels == ["Health Dashboard", "Attention Queue", "Test Management", "Run History", "Integrations"], labels  # flat: no headings, no shortcuts
        page.click("#qv-pane-projects .qv-view:has-text('Attention Queue')")
        page.click(".qv-rail-btn[data-section='projects']")                # same workspace again: the open view stays
        page.wait_for_timeout(800)
        assert page.evaluate("_currentProjectTab") == "overview"

        # A page opened from the Dashboard (Release Cycle) keeps the project's views in the pane; choosing one returns to it.
        page.evaluate("navigateTo('release-cycle')")
        page.wait_for_function("() => _currentPage === 'release-cycle'", timeout=15000)
        page.wait_for_selector("#qv-pane-projects .qv-view", state="visible", timeout=10000)
        assert page.eval_on_selector_all("#qv-pane-projects .qv-view", "els => els.length") == 5
        assert page.evaluate("document.querySelectorAll('#qv-pane-projects .qv-view.active').length") == 0
        page.click("#qv-pane-projects .qv-view:has-text('Test Management')")
        page.wait_for_function("() => _currentPage === 'projects'", timeout=15000)
        page.wait_for_function("() => _currentProjectTab !== 'overview'", timeout=15000)
        assert page.evaluate("!!window._pdCurrentProjectId"), "the project stays open"

        # ── sections inside a page: listed in the pane, carried in the address, replayed on Back and reload ──
        def section(pg):
            return pg.evaluate("() => ((document.querySelector('.sidebar .qv-section-item.active') || {}).firstChild || {}).textContent")
        page.goto(base + "/app/platform-knowledge-graph/modules")
        page.wait_for_function("() => document.querySelector('.sidebar .qv-section-item.active')?.firstChild?.textContent === 'Modules'", timeout=20000)
        assert page.eval_on_selector_all(".sidebar .qv-section-item", "els => els.length") == 8
        page.click(".sidebar .qv-section-item:has-text('Business Processes')")
        _wait_path(page, "/app/platform-knowledge-graph/business-processes")
        assert section(page) == "Business Processes"
        page.go_back()
        _wait_path(page, "/app/platform-knowledge-graph/modules")
        page.wait_for_function("() => document.querySelector('.sidebar .qv-section-item.active')?.firstChild?.textContent === 'Modules'", timeout=10000)
        page.reload()
        page.wait_for_function("() => document.querySelector('.sidebar .qv-section-item.active')?.firstChild?.textContent === 'Modules'", timeout=20000)
        assert _path(page) == "/app/platform-knowledge-graph/modules"

        page.goto(base + "/app/config-studio/requirements")
        page.wait_for_function("() => document.querySelector('.sidebar .qv-section-item.active')?.firstChild?.textContent === 'Requirements'", timeout=20000)
        page.click(".sidebar .qv-section-item:has-text('Changes')")
        _wait_path(page, "/app/config-studio/changes")
        assert page.evaluate("cs.tab") == "changes", "the page shows what the pane and the address say"
        page.goto(base + "/app/config-studio")                              # no section: the open one is written in
        _wait_path(page, "/app/config-studio/documents")
        page.goto(base + "/app/config-studio/not-a-section")                # an unknown one is corrected, not kept
        _wait_path(page, "/app/config-studio/documents")

        # Every view of every page with views: choosing it shows content of its own (no two views alike), keeps the
        # list in the pane, marks the chosen one, and writes it in the address. Nothing throws on the way.
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        def crawl(path, distinct=True):
            page.goto(base + path)
            page.wait_for_selector(".sidebar .qv-section-item", timeout=30000)
            names = page.eval_on_selector_all(".sidebar .qv-section-item", "els => els.map(e => e.firstChild.textContent)")
            assert len(names) >= 3, (path, names)
            seen = {}
            for name in names:
                page.click(f".sidebar .qv-section-item:text-is('{name}')")
                page.wait_for_function("(n) => (document.querySelector('.sidebar .qv-section-item.active') || {firstChild: {}}).firstChild.textContent === n", arg=name, timeout=15000)
                page.wait_for_timeout(400)
                assert page.eval_on_selector_all(".sidebar .qv-section-item", "els => els.map(e => e.firstChild.textContent)") == names, (path, name)
                assert not page.evaluate("document.body.classList.contains('qv-pane-hidden')"), "choosing a view never closes the menu"
                text = page.evaluate("() => document.getElementById('page-' + _currentPage).innerText")
                for other, other_text in (seen.items() if distinct else []):
                    assert text != other_text, f"{path}: '{name}' shows the same as '{other}'"
                seen[name] = text
            return names
        crawl("/app/config-studio", distinct=False)    # this test account has no configuration project: every view shows its empty state
        crawl("/app/platform-knowledge-graph")
        crawl("/app/release-explorer")
        crawl("/app/automation")
        assert not errors, errors

        page.goto(base + "/app/release-explorer/opt-in")
        page.wait_for_function("() => document.querySelector('.sidebar .qv-section-item.active')?.firstChild?.textContent === 'Opt-in'", timeout=30000)
        assert page.evaluate("rx.tab") == "optin"
        # One place for the views: the pane. The page's own tab strip steps aside while the pane is open
        # and returns when the pane is hidden (then it is the only way to switch views).
        assert not page.is_visible("#rx-tabs"), "views are in the pane, not twice"
        page.click("#qv-pane-hide")
        page.wait_for_function("() => document.body.classList.contains('qv-pane-hidden')")
        assert page.is_visible("#rx-tabs"), "with the pane hidden the page keeps its own tabs"
        page.click("#qv-pane-toggle")
        page.wait_for_function("() => !document.body.classList.contains('qv-pane-hidden')")
        assert not page.is_visible("#rx-tabs")
        page.click(".sidebar .qv-section-item:has-text('Geographic')")
        _wait_path(page, "/app/release-explorer/geographic")                # full words, never "geo"
        page.go_back()
        _wait_path(page, "/app/release-explorer/opt-in")
        assert not page.is_visible(".sidebar .nav-item[data-page='kb'] + .qv-sections"), "only the open page lists sections"

        # A change opened inside Release Explorer has its own address; the pane's views still work while it is open.
        page.evaluate("document.querySelector('#page-release-explorer [onclick*=\"rxOpen\"]').click()")
        page.wait_for_function("() => /^\\/app\\/release-explorer\\/opt-in\\/[A-Za-z0-9_-]+$/.test(location.pathname)", timeout=15000)
        change_path = _path(page)
        assert page.is_visible("#rx-view-detail")
        page.click(".sidebar .qv-section-item:has-text('Overview')")
        _wait_path(page, "/app/release-explorer/overview")
        assert page.is_hidden("#rx-view-detail") and page.is_visible("#rx-view-main"), "choosing a view closes the open change"
        page.go_back()
        _wait_path(page, change_path)
        page.wait_for_function("() => !document.getElementById('rx-view-detail').classList.contains('hidden')", timeout=15000)
        page.reload()                                                       # the address restores the change itself
        page.wait_for_function("() => !document.getElementById('rx-view-detail').classList.contains('hidden') && !!rx.detailCache[rx.openId]", timeout=30000)
        assert _path(page) == change_path
        page.go_back()
        _wait_path(page, "/app/release-explorer/opt-in")

        # Keyboard: choosing a section with Enter must not throw focus back to the top of the document.
        page.focus(".sidebar .qv-section-item:has-text('Geographic')")
        page.keyboard.press("Enter")
        _wait_path(page, "/app/release-explorer/geographic")
        page.wait_for_function("() => document.activeElement?.classList.contains('qv-section-item') && document.activeElement.firstChild.textContent === 'Geographic'", timeout=10000)

        # ── FDD Generation: a full-word address; the original /app/fdd still opens it and is rewritten ──
        page.goto(base + "/app/fdd")
        _wait_path(page, "/app/functional-design-documents")
        page.wait_for_function("() => !_routingSilent", timeout=10000)          # the router has finished replaying the address
        assert not page.is_visible(".sidebar .qv-sections"), "no result yet: no result views to list"
        err = page.evaluate("() => { fddCurrentData = {test_cases: []}; try { fddSwitchTab('testcases'); return null; } catch (e) { return String(e); } }")  # a generated result exists
        assert err is None, err
        _wait_path(page, "/app/functional-design-documents/test-cases")
        assert section(page) == "Test cases"
        page.click(".sidebar .qv-section-item:has-text('Raw JSON')")
        _wait_path(page, "/app/functional-design-documents/raw-json")
        page.go_back()
        _wait_path(page, "/app/functional-design-documents/test-cases")
        page.goto(base + "/app/functional-design-documents/raw-json")           # no result to show after a cold load
        _wait_path(page, "/app/functional-design-documents")

        # ── Analysis Detail: restorable by analysis id, with its tab in the address ──
        analysis = {"impacted_modules": [{"module_name": "Payables", "pillar": "ERP", "severity": "High", "change_type": "New",
                                          "risk_score": 7, "impact_description": "x"}]}
        summary = {"job_type": "impact_analysis", "status": "completed", "project_id": None,
                   "stats": {"release_version": "26D", "overall_risk": "Medium"}}
        page.route("**/api/jobs/job-aaa111/summary", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(summary)))
        page.route("**/download/job-aaa111?format=json", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps({"analysis": analysis})))
        page.goto(base + "/app/impact-detail/job-aaa111/opt-in-changes")
        page.wait_for_function("() => document.querySelector('.sidebar .qv-section-item.active')?.firstChild?.textContent === 'Opt-in changes'", timeout=30000)
        assert page.eval_on_selector_all(".sidebar .qv-section-item", "els => els.length") == 7
        assert page.eval_on_selector_all(".sidebar .qv-section-item .qv-count", "els => els.length") == 7, "the page's tab counts moved into the pane"
        assert not page.is_visible(".iad-tabs")
        assert _rail(page)["active"] == "release-validation"
        page.click(".sidebar .qv-section-item:has-text('Findings')")
        _wait_path(page, "/app/impact-detail/job-aaa111/findings")
        page.go_back()
        _wait_path(page, "/app/impact-detail/job-aaa111/opt-in-changes")
        page.wait_for_function("() => document.querySelector('.sidebar .qv-section-item.active')?.firstChild?.textContent === 'Opt-in changes'", timeout=30000)
        page.reload()
        page.wait_for_function("() => document.querySelector('.sidebar .qv-section-item.active')?.firstChild?.textContent === 'Opt-in changes'", timeout=30000)
        page.goto(base + "/app/impact-detail")                                  # the old form has no analysis to show
        _wait_path(page, "/app/impact")

        # ── a scoped client account: the same rail and pane, trimmed to its pages ──
        page.goto(base + "/app/functional-design-documents")                                         # a client signs in fresh, outside any release
        page.wait_for_selector("#qv-rail", timeout=20000)
        page.evaluate("sessionStorage.removeItem('qava.releaseScope')")
        page.evaluate("_applyFeatureScope({email: 'client@example.com', allowed_features: ['projects', 'impact', 'automation', 'fdd']})")
        page.wait_for_function("() => document.querySelector('.sidebar').classList.contains('nav-flat')", timeout=10000)
        assert _rail(page)["shown"] == ["projects", "release-validation", "implementation"], _rail(page)
        page.click(".qv-rail-btn[data-section='release-validation']")
        _wait_path(page, "/app/impact")
        assert _pane_items(page) == ["impact", "automation"], _pane_items(page)   # no release chip, no Releases list
        assert _rail(page)["title"] == "Release Validation"
        crumb = page.inner_text("#qv-page-crumbs").replace("\n", " ")
        side = page.evaluate("""() => Array.from(document.querySelector(".sidebar .nav-item[data-page='impact']").childNodes)
          .filter(n => n.nodeType === 3).map(n => n.textContent).join(' ').replace(/\\s+/g, ' ').trim()""")
        assert side == "Release Analysis", side
        assert crumb.endswith(side), (crumb, side)                    # the trail uses the sidebar's own name
        assert "Release Validation" not in crumb and "Implementation" not in crumb, crumb
        assert not page.is_visible("#qv-parent-link")
        page.click(".qv-rail-btn[data-section='implementation']")
        _wait_path(page, "/app/functional-design-documents")
        assert _pane_items(page) == ["fdd"], _pane_items(page)
        page.click(".qv-rail-btn[data-section='release-validation']")
        _wait_path(page, "/app/impact")
        page.click(".sidebar .nav-item[data-page='automation']")
        _wait_path(page, "/app/automation/coverage")
        assert page.inner_text("#page-automation .page-title") == "Automation", "heading, sidebar and trail use one name"
        assert _crumbs(page)[-1] == "Automation"
        _shot(page, "6-scoped-account")

        assert not errors, errors
        assert not native, native
        br.close()
    assert outline != "none", outline


# ── the sitemap document is generated from the live navigation ─────────────────

SITEMAP_DOC = os.path.join(os.path.dirname(__file__), "..", "docs", "architecture", "navigation", "11-sitemap.md")
SITEMAP_ORDER = [("projects", "Dashboard"), ("release-validation", "Release Validation"), ("implementation", "Implementation"),
                 ("automation", "Automation"), ("knowledge", "Knowledge"), ("administration", "Administration")]


def _render_sitemap(rows):
    out = []
    for key, title in SITEMAP_ORDER:
        mine = [r for r in rows if r["workspace"] == key]
        if not mine:
            continue
        out += [f"### {title}", "", "| Page | Address | Sections |", "|---|---|---|"]
        for r in mine:
            if r["sections"]:
                secs = "<br>".join(f"{x['label']} `{x['path']}`" for x in r["sections"])
            else:
                secs = ""
            out.append(f"| {r['label']} | `{r['path']}` | {secs} |")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


@needs_browser
async def test_sitemap_matches_the_live_navigation(qava):
    owner, token = await _user("super_admin")
    await create_project(owner["id"], "Project Alpha", "Client", ["AP"])
    rows = await asyncio.to_thread(_sitemap_rows, qava, token)
    rendered = _render_sitemap(rows)
    with open(SITEMAP_DOC, encoding="utf-8") as fh:
        doc = fh.read()
    start, end = "<!-- sitemap:start -->\n", "<!-- sitemap:end -->"
    head, rest = doc.split(start, 1)
    current, tail = rest.split(end, 1)
    if os.environ.get("QAVA_WRITE_SITEMAP"):
        with open(SITEMAP_DOC, "w", encoding="utf-8") as fh:
            fh.write(head + start + "\n" + rendered + "\n" + end + tail)
        return
    assert current.strip() == rendered.strip(), "navigation changed: regenerate docs/architecture/navigation/11-sitemap.md (see its header)"
    pages = {r["page"] for r in rows}
    assert {"projects", "impact", "release-explorer", "config-studio", "automation-studio", "platform-kg", "platform-settings"} <= pages


def _sitemap_rows(base, token):
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        page = br.new_page(viewport={"width": 1440, "height": 900})
        page.add_init_script(f"sessionStorage.setItem('portal_token', {token!r});")
        page.goto(base + "/app/implementation")
        page.wait_for_selector("#qv-rail", timeout=20000)
        page.wait_for_selector("#qv-implementation-landing .qv-ws-card", timeout=20000)
        rows = page.evaluate("qvSitemap()")
        br.close()
    return rows
