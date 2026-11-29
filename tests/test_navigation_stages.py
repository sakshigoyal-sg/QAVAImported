"""Navigation roadmap Stages B, C and D (docs/architecture/navigation/06, 08, 09)
plus the small frontend security items shipped with them (VAPT-035/036/038).

Static and Node-level checks only (no browser, no server): the browser-driven
behaviour is in tests/test_navigation_studio_ui.py.
"""
import json
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PORTAL = (ROOT / "static/portal.js").read_text(encoding="utf-8")
STUDIO = (ROOT / "static/pages/studio.js").read_text(encoding="utf-8")
SHELL = (ROOT / "static/pages/product-shell.js").read_text(encoding="utf-8")
INDEX = (ROOT / "static/index.html").read_text(encoding="utf-8")
CSS = (ROOT / "static/style.css").read_text(encoding="utf-8")
BOOTH = (ROOT / "static/marketing/oracle-ai-site/event-26d-impact/app.js").read_text(encoding="utf-8")


def _node(script: str) -> dict:
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=60, cwd=str(ROOT))
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _fn(src: str, name: str) -> str:
    """Source of one top-level `function name(...) {...}` (ends at the next line that is just `}`)."""
    m = re.search(r"^(?:async )?function " + re.escape(name) + r"\(.*?^}\n", src, re.S | re.M)
    assert m, name
    return m.group(0)


# ── Stage B/D: Studio routes ────────────────────────────────────────────────

@pytest.fixture(scope="module")
def routes():
    script = (
        "const ST_AREAS=['overview','discovery','record','builder','tests','components','objects','data','suites','runs',"
        "'reports','environments','governance'];const ST_AREA_LABEL=Object.fromEntries(ST_AREAS.map(a=>[a,a]));"
        "function stValidPid(v){const n=Number(v);return Number.isInteger(n)&&n>0?n:null;}"
        "const st={area:'overview',rec:null,recKind:null,ed:null};"
        + _fn(STUDIO, "stParseRoute") + _fn(STUDIO, "stComputeRoute") + _fn(STUDIO, "stTargetRec") +
        "const p=(s)=>stParseRoute(s?s.split('/'):[]);"
        "const c=(area,rec,kind)=>{st.area=area;st.rec=rec;st.recKind=kind||null;return stComputeRoute();};"
        "console.log(JSON.stringify({bare:p(''),area:p('suites'),test:p('tests/412'),comp:p('components/7'),run:p('runs/9031'),"
        "guide:p('tests/412/training-guide'),badId:p('tests/abc'),negId:p('runs/-4'),zero:p('tests/0'),unknown:p('nope'),"
        "extra:p('suites/3'),name:p('tests/TC-0042'),"
        "paths:{overview:c('overview',null),list:c('runs',null),test:c('builder',{area:'builder',id:412},'test'),"
        "comp:c('builder',{area:'builder',id:7},'component'),run:c('runs',{area:'runs',id:9031}),"
        "guide:c('guide',{area:'guide',id:412}),empty:c('builder',null)},"
        "targets:{list:stTargetRec('tests'),rec:stTargetRec('builder',5),str:stTargetRec('discovery','scenarios'),run:stTargetRec('runs','12')}}));"
    )
    return _node(script)


def test_studio_urls_replay_as_area_and_integer_record(routes):
    assert routes["bare"] == {"area": "overview"}                       # the old bookmark still lands on Overview
    assert routes["area"] == {"area": "suites", "bad": False}
    assert routes["test"] == {"area": "builder", "arg": 412, "bad": False, "list": "tests"}
    assert routes["comp"] == {"area": "builder", "arg": 7, "bad": False, "list": "components"}
    assert routes["run"] == {"area": "runs", "arg": 9031, "bad": False}
    assert routes["guide"] == {"area": "guide", "arg": 412}


def test_bad_studio_paths_fall_back_to_the_list_or_overview(routes):
    for k in ("badId", "zero", "name"):
        assert routes[k] == {"area": "tests", "bad": True}, k            # never a name or key in the path
    assert routes["negId"] == {"area": "runs", "bad": True}
    assert routes["unknown"] == {"area": "overview", "bad": True}
    assert routes["extra"] == {"area": "suites", "bad": True}            # suites have no record URL (they are modals)


def test_studio_reports_only_area_segments_and_integer_ids(routes):
    assert routes["paths"] == {"overview": "", "list": "runs", "test": "tests/412", "comp": "components/7",
                               "run": "runs/9031", "guide": "tests/412/training-guide", "empty": "builder"}
    for path in routes["paths"].values():
        assert re.fullmatch(r"(|[a-z-]+(/[0-9]+)?(/training-guide)?)", path), path
    assert routes["targets"] == {"list": None, "rec": {"area": "builder", "id": 5}, "str": None,
                                 "run": {"area": "runs", "id": 12}}


def test_router_owns_the_address_and_studio_never_writes_history():
    assert "history.pushState" not in STUDIO and "history.replaceState" not in STUDIO
    build = _fn(PORTAL, "_buildAppPath")
    assert "stRoutePath()" in build
    sync = _fn(PORTAL, "_syncUrl")
    assert "replaceState" in sync and "pushState" in sync and "_routingSilent" in sync
    # no token and no project id ever goes into a Studio path
    assert "token" not in _fn(STUDIO, "stComputeRoute") and "st.pid" not in _fn(STUDIO, "stComputeRoute")


def test_every_exit_from_a_dirty_flow_builder_asks_with_the_portal_dialog():
    leave = _fn(STUDIO, "stConfirmLeave")
    assert "uiConfirm(" in leave and "Leave without saving?" in leave and "'Stay'" in leave
    assert "stConfirmLeave()" in _fn(STUDIO, "stGo")
    assert "stConfirmLeave()" in _fn(STUDIO, "stBack")
    assert "stConfirmLeave()" in _fn(STUDIO, "stSetProject")
    assert "_pageHasUnsavedChanges(_currentPage)" in _fn(PORTAL, "navigateTo")
    pop = PORTAL[PORTAL.index("window.addEventListener('popstate'"):]
    assert "_pageHasUnsavedChanges(_currentPage)" in pop[:900]
    assert "beforeunload" in STUDIO
    # no native confirm() left in the Studio (stAsk / uiConfirm instead)
    assert not re.search(r"(?<![\w.])confirm\(", STUDIO)
    assert not re.search(r"(?<![\w.])(alert|prompt)\(", STUDIO)


def test_record_views_have_one_labelled_back_control_and_a_structural_breadcrumb():
    assert "${stBackHtml()}" in _fn(STUDIO, "fbRender")
    assert "${stBackHtml()}" in _fn(STUDIO, "stRunDetail")
    assert "${stBackHtml()}" in _fn(STUDIO, "stGuide")
    target = _fn(STUDIO, "stBackTarget")
    assert "← All runs" in target and "← Back to ${" in target
    assert "← Back to test" not in STUDIO                                 # the old unlabelled-origin control
    assert "history.back()" in _fn(STUDIO, "stBack")
    crumbs = _fn(STUDIO, "stCrumbsHtml")
    assert "stParentArea()" in crumbs and "QavaUI.renderBreadcrumb" in crumbs
    # Save version stays in the editor
    assert "await stBuilder(t.id)" in _fn(STUDIO, "fbSave")
    # the portal's Back bar is hidden while a Studio record shows its own control
    assert "stIsRecordView()" in _fn(PORTAL, "_pdUpdateGlobalBackBar")


def test_repository_filters_are_kept_per_kind():
    repo = _fn(STUDIO, "stRepository")
    assert "st.repo[kind]" in repo
    for old in ("st.repoState", "st.repoFolder", "st.repoSort"):
        assert old not in STUDIO, old
    assert 'data-rec="${Number(t.id)}"' in repo


# ── Stage B: broken journeys ────────────────────────────────────────────────

def test_coverage_job_completion_hands_off_instead_of_dead_ending():
    poll = _fn(PORTAL, "_taxCovPollJob")
    assert "_taxCovHandoffHtml(job)" in poll
    hand = _fn(PORTAL, "_taxCovHandoffHtml")
    assert "taxCovOpenStudio()" in hand and "_pageReachable(" in hand   # only links this account can open
    assert "stOpen('discovery', 'scenarios'" in _fn(PORTAL, "taxCovOpenStudio")


def test_impacted_rows_and_the_release_assurance_pointer_are_links():
    imp = _fn(PORTAL, "_automationRenderImpacted")
    assert 'onclick="automationImpactedOpen(${jsArg(t.test_id)}, ${jsArg(t.release)})"' in imp
    assert "automationImpactedFindTest(${jsArg(t.test_id)})" in imp
    assert "navigateTo(\\'impact\\')" in imp
    assert "automationRunDetailOpen(run.run_id)" in _fn(PORTAL, "automationImpactedOpen")


def test_suite_inspector_points_at_the_studio_not_the_legacy_flow_builder():
    assert "navigateTo('flow-builder');fbInit();automationInspectorClose()" not in PORTAL
    actions = PORTAL[PORTAL.index("Open test suites in Automation Studio") - 900:][:2600]
    assert "automationOpenStudio('suites')" in actions and "automationOpenStudio('tests')" in actions
    # the earlier pipeline's run stays, labelled as the fallback, until those suites are migrated
    assert "Earlier pipeline (fallback)" in actions and "_automationRunSuiteReal(${jsArg(s.id)})" in actions


# ── Stage C: legacy consolidation ───────────────────────────────────────────

def test_legacy_flow_builder_entry_points_redirect_and_only_the_fallback_opens_it():
    # Flow Builder page deleted 2026-11-12; old URLs redirect to Studio's Test Discovery
    redirect = _fn(PORTAL, "_legacyRedirect")
    assert "route.page === 'flow-builder'" in redirect
    assert "rest: ['discovery']" in redirect
    # no palette command and no sidebar item reach the legacy page
    assert '"flow-builder", "fbInit"' not in SHELL
    assert not re.search(r'<a class="nav-item"[^>]*data-page="flow-builder"', re.sub(r"<!--.*?-->", "", INDEX, flags=re.S))
    # file is deleted (2026-11-12)
    fb_path = ROOT / "static/pages/flow-builder.js"
    assert not fb_path.exists()
    # page container and script tag are also removed from HTML
    assert 'id="page-flow-builder"' not in INDEX and "/pages/flow-builder.js?v=" not in INDEX


def test_scenario_library_is_ported_into_test_discovery_on_existing_routes():
    assert "['scenarios', 'Scenario library']" in STUDIO
    create = _fn(STUDIO, "stScenarioCreate")
    order = [create.index("/flows`"), create.index("/generate-from-otm-scenario`"), create.index("/migration/import`"),
             create.index("stGo('builder', r.test.id)")]
    assert order == sorted(order)                                        # same generation, then import, then the editor
    lib = _fn(STUDIO, "stScenarioLibrary")
    assert "/otm-scenario-library`" in lib and "e.status === 404" in lib
    ready = _fn(STUDIO, "stScenarioReadiness")
    for word in ("BLOCKED_NEEDS_EVIDENCE", "trigger_text", "business_outcome"):
        assert word in ready or word in STUDIO
    assert "safeHref(sel.oracle_source_url)" in _fn(STUDIO, "stScenarioRender")


def test_release_coverage_page_is_renamed_and_its_duplicate_repository_tab_is_gone():
    assert '<h1 class="page-title">Release coverage and comparison</h1>' in INDEX
    assert "Test Automation &amp; Regression Control Centre" not in INDEX
    assert "automation-tab-repository" not in INDEX and "automation-panel-repository" not in INDEX
    assert "const AUTOMATION_TABS = ['coverage', 'comparison', 'impacted'];" in PORTAL
    assert "route.page === 'automation' && route.rest[0] === 'repository'" in _fn(PORTAL, "_legacyRedirect")
    assert 'automation: ["Release intelligence", "Release coverage and comparison"]' in SHELL
    # the page id and URL segment are unchanged, so bookmarks keep working
    assert 'id="page-automation" class="page hidden assurance-page"' in INDEX
    assert "no backend endpoints exist yet" not in INDEX                 # the stale comment (gap F8)
    # reads the one project context first
    assert "QavaProjectContext.get()" in _fn(PORTAL, "automationInit")
    # the legacy suite routes are still called by the kept fallback (backend untouched)
    assert "/automation-suites" in PORTAL


# ── Stage D: consistent experience ──────────────────────────────────────────

def test_detail_pages_get_the_shared_breadcrumb_and_keep_their_parent_highlighted():
    assert 'id="qv-page-crumbs"' in INDEX
    crumbs = _fn(PORTAL, "_renderPageCrumbs")
    assert "QavaUI.renderBreadcrumb(" in crumbs and "disabled: true" in crumbs      # gate, don't hide
    parents = dict(re.findall(r"'([a-z-]+)': '([a-z-]+)',", PORTAL[PORTAL.index("const _PAGE_NAV_PARENT"):][:500]))
    assert parents == {"impact-detail": "impact", "regression-suite-review": "impact", "automation-run-detail": "automation",
                       "config-results": "config", "release-cycle": "projects"}
    for child, parent in parents.items():
        assert f'id="page-{child}"' in INDEX, child                        # every child page exists
        assert re.search(r'class="nav-item[^"]*"[^>]*data-page="' + parent + '"', INDEX), parent
        assert re.search(r'^\s*"?' + re.escape(child) + r'"?: \[', SHELL, re.M), child
    nav = _fn(PORTAL, "_doNavigate")
    assert "_PAGE_NAV_PARENT[page]" in nav and "aria-current" in nav and "_renderPageCrumbs(page)" in nav


def test_training_guide_no_longer_claims_the_test_repository_rail_item():
    assert "area === 'guide' ? 'tests' : area" not in STUDIO
    go = _fn(STUDIO, "stGoNow")
    assert "stRailHighlight(area === 'guide' ? null : area)" in go and "stRailHighlight(stParentArea())" in go


def test_blocked_environment_removal_lists_what_still_uses_it():
    dlg = _fn(STUDIO, "stEnvBlockedDialog")
    for key in ("active_runs", "recordings", "suites", "schedules", "agents"):
        assert f"d.{key}" in dlg, key
    assert "e.status === 409" in dlg and "stModal(" in dlg
    assert "stEnvBlockedDialog(e, 'removed')" in _fn(STUDIO, "stEnvDelete")


def test_journey_bar_is_styled_in_one_place():
    assert ".assurance-journey button" not in CSS and ".qv-steps button.active" in CSS


# ── VAPT-035: webhook URL is per user and cleared at sign-out ────────────────

def test_webhook_url_is_keyed_by_user_and_removed_on_logout():
    block = PORTAL[PORTAL.index("const _WEBHOOK_KEY_PREFIX"):PORTAL.index("document.addEventListener('DOMContentLoaded'", PORTAL.index("const _WEBHOOK_KEY_PREFIX"))]
    script = (
        "const store={'notify_webhook':'https://old.example/hook'};"
        "const localStorage={getItem:k=>k in store?store[k]:null,setItem:(k,v)=>{store[k]=String(v)},removeItem:k=>{delete store[k]}};"
        "const fields={'tg-webhook':{value:''},'ia-webhook':{value:''}};"
        "const document={getElementById:id=>fields[id]||null};let _currentUserId=null;"
        + block +
        "const out={};"
        "_currentUserId=7;store['notify_webhook.u7']='https://seven.example/hook';_webhookRestore();"
        "out.restored=fields['tg-webhook'].value;out.legacyGone=!('notify_webhook' in store);"
        "_currentUserId=8;_webhookRestore();out.otherUserSees=fields['tg-webhook'].value;"
        "_currentUserId=7;_webhookRestore();_webhookForget();"
        "out.afterLogoutField=fields['ia-webhook'].value;out.afterLogoutKeys=Object.keys(store);"
        "console.log(JSON.stringify(out));"
    )
    out = _node(script)
    assert out == {"restored": "https://seven.example/hook", "legacyGone": True, "otherUserSees": "",
                   "afterLogoutField": "", "afterLogoutKeys": []}
    logout = _fn(PORTAL, "authLogout")
    assert logout.index("_webhookForget()") < logout.index("_setToken(null)")
    assert "localStorage.getItem('notify_webhook')" not in PORTAL and "localStorage.setItem('notify_webhook'" not in PORTAL


# ── VAPT-036: no hand-quoted string arguments in inline handlers ─────────────

_JS_FILES = sorted(list((ROOT / "static/pages").glob("*.js")) + [ROOT / "static/portal.js", ROOT / "static/ui-kit.js",
                                                                 ROOT / "static/project-context.js"])
# 1. an inline handler attribute that opens a quote and interpolates straight into it:  onclick="fn('${x}')"
_ATTR_QUOTED = re.compile(r"""\bon[a-z]+=\\?"[^"\n]*'\$\{""")
# 2. a handler string kept in a variable and interpolated into an attribute later:  onClick: `fn('${x}')`
_PROP_QUOTED = re.compile(r"""\b(?:go|onClick|onclick|handler)\s*:\s*[^\n]*?`[^`\n]*\('\$\{""")
# 3. escapeHtml() used as if it made a value safe inside a JS string
_ESC_QUOTED = re.compile(r"""'\$\{\s*(?:escapeHtml|esc|_esc|_faEsc|_fbEsc)\(""")


@pytest.mark.parametrize("path", _JS_FILES, ids=lambda p: p.name)
def test_inline_handlers_never_hand_quote_an_interpolated_string(path):
    """CLAUDE.md, Security Controls → Inline handlers: every string argument is
    built with jsArg(x). `'${...}'` inside an on*="" attribute is decoded by the
    browser before the handler runs, so an apostrophe in the value breaks out."""
    bad = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if _ATTR_QUOTED.search(line) or _PROP_QUOTED.search(line):
            bad.append(f"{path.name}:{n}: {line.strip()[:140]}")
        elif _ESC_QUOTED.search(line) and re.search(r"\bon[a-z]+=", line):
            bad.append(f"{path.name}:{n}: {line.strip()[:140]}")
    assert not bad, "hand-quoted inline handler argument (use jsArg):\n" + "\n".join(bad)


def test_the_lint_catches_the_patterns_it_is_meant_to():
    assert _ATTR_QUOTED.search("""`<button onclick="iaDetailInit('${jobId}')">`""")
    assert _ATTR_QUOTED.search("""`<a onclick="go('${escapeHtml(name)}')">`""")
    assert _PROP_QUOTED.search("""onClick: jobId ? `iaDetailInit('${jobId}')` : X,""")
    assert not _ATTR_QUOTED.search("""`<button onclick="iaDetailInit(${jsArg(jobId)})">`""")
    assert not _ATTR_QUOTED.search("""`<a onclick="stGo('runs', ${r.id})">`""")
    assert not _PROP_QUOTED.search("""onClick: jobId ? `iaDetailInit(${jsArg(jobId)},{tab:'optin'})` : X,""")


# ── VAPT-038: the booth clears a walked-away visitor's state ─────────────────

def test_booth_idle_timeout_clears_the_visitor_email_and_saved_state():
    out = subprocess.run(["node", "tests/js/booth_harness.js", str(ROOT)], capture_output=True, text=True, timeout=60, cwd=str(ROOT))
    assert out.returncode == 0, out.stderr
    idle = json.loads(out.stdout)["idle"]
    assert idle["ms"] == 3 * 60 * 1000
    assert idle["early"] is False and idle["keptEmail"] == "visitor@example.com"     # still active: nothing cleared
    assert idle["fired"] is True
    assert idle["email"] == "" and idle["consent"] is False and idle["step"] == 0
    assert idle["industries"] == 0 and idle["pillars"] == 0
    assert idle["stored"] is False                                                   # nothing left in sessionStorage
    assert idle["again"] is False                                                    # an empty kiosk is not reset again
    for ev in ("click", "input", "keydown", "touchstart"):
        assert f'"{ev}"' in BOOTH[BOOTH.index("Idle reset (VAPT-038)"):][:3000]
    assert "visibilitychange" in BOOTH
