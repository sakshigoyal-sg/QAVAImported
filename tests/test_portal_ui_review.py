"""Guards for the portal SPA review pass (honest data, shared UI kit, accessibility).

Two kinds of check, neither needs a browser or a database:

* behaviour of the pure helpers, executed under node by tests/js/portal_ui_review_checks.js
  (ui-kit.js's error/empty/loading helpers, the real failure-classification mapping and the
  leave-and-return state keeper extracted from portal.js);
* structural guards on static/portal.js, static/index.html and static/style.css that pin the
  things this pass fixed, so a later edit cannot quietly reintroduce them.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PORTAL = (ROOT / "static" / "portal.js").read_text(encoding="utf-8")
WORKBOOK_REVIEW = (ROOT / "static" / "pages" / "config-workbook-review.js").read_text(encoding="utf-8")
INDEX = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
KIT = (ROOT / "static" / "ui-kit.js").read_text(encoding="utf-8")

NODE = shutil.which("node")


def _code(text: str) -> str:
    """Source with comment-only lines removed (explanatory comments may name what was removed)."""
    return re.sub(r"(?m)^\s*//.*$", "", text)


@pytest.fixture(scope="module")
def js():
    if not NODE:
        pytest.skip("node is not installed")
    proc = subprocess.run(
        [NODE, str(ROOT / "tests" / "js" / "portal_ui_review_checks.js")],
        capture_output=True, text=True, timeout=60, cwd=str(ROOT),
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


# ── error text ───────────────────────────────────────────────────────────────

def test_friendly_error_never_shows_raw_internals(js):
    f = js["friendly"]
    assert f["network"].startswith("Can't reach the server")
    assert f["loadFailed"] == f["network"]
    assert "unexpected reply" in f["jsonBody"]
    for key in ("emptyObject", "objectString", "nullValue", "traceback"):
        assert f[key] == "Something went wrong. Please try again."
    assert "[object" not in json.dumps(f)
    assert f["customFallback"] == "Nope"
    assert f["emptyFallback"] == ""          # '' means "nothing usable", callers rely on it
    assert "too long" in f["abort"]
    assert f["plain"] == "Select at least one test case."
    assert f["long"] <= 280


def test_validation_detail_arrays_become_readable_sentences(js):
    assert js["friendly"]["pydantic"] == "email: field required; password: too short"
    assert js["friendly"]["detailObject"] == "Quota exceeded"
    assert js["apiError"]["s422"] == "x: bad"


def test_api_error_message_by_status(js):
    a = js["apiError"]
    assert "server ran into a problem" in a["s500"] and "boom" not in a["s500"].lower()
    assert "couldn't find" in a["s404"]
    assert a["s400"] == "Pick a project first"       # server-authored 4xx text wins
    assert "Too many requests" in a["s429"]
    assert a["fallback"] == "Teapot"


def test_internal_codes_are_translated(js):
    assert js["humanize"]["known"] == "Needs human review"
    assert js["humanize"]["unknown"] == "Some new code"
    assert js["humanize"]["empty"] == ""


def test_file_problems_name_the_file_the_types_and_the_limit(js):
    p = js["fileProblem"]
    assert p["ok"] == ""
    assert "not a supported file type" in p["type"] and ".pdf, .docx" in p["type"]
    assert "151.0 MB" in p["size"] and "150 MB" in p["size"]
    assert "empty" in p["empty"]
    assert p["none"]
    assert "not a supported file type" in p["noExt"]


def test_state_markup_escapes_and_offers_retry(js):
    m = js["markup"]
    assert "&lt;script&gt;" in m["error"] and "<script>" not in m["error"]
    assert 'role="alert"' in m["error"] and "QavaUI.retry(" in m["error"]
    assert "QavaUI.retry" not in m["errorNoRetry"]
    assert "&lt;b&gt;" in m["empty"]
    assert 'role="status"' in m["loading"]


# ── failure classification: real fields only ─────────────────────────────────

def test_failure_info_uses_the_recorded_classification_and_message(js):
    f = js["failure"]
    assert f["locator"]["category"] == "Element not found"
    assert f["locator"]["reasonText"] == 'waiting for selector "#x"'
    assert f["lower"] == "Environment problem"          # case-insensitive match on the real code
    assert f["unknown"]["category"] == "Unclassified, needs review"
    assert f["free"]["category"] == "Data issue"          # a typed failure type is shown as typed
    assert f["free"]["categoryKey"] == "RECORDED"
    assert f["rootCause"] == "Role not assigned"


def test_unclassified_failures_read_as_unclassified_never_a_guess(js):
    f = js["failure"]
    for key in ("none", "missing", "nullRec"):
        assert f[key]["category"] == "Not yet classified"
        assert f[key]["reasonText"] == "No failure message was recorded for this run."
    # 300 different test-case ids, no recorded classification: one answer, not a spread.
    assert f["sweep"] == ["Not yet classified"]


def test_fabricated_failure_causes_are_gone_from_the_source():
    for needle in ("_categorizeFailure", "_FAILURE_CATEGORIES", "_hashStr", "_mixHash",
                   "self-healing adapted most of the run", "A required setup value",
                   "isn't provisioned with the duty role"):
        assert needle not in PORTAL, needle
    assert "Math.random" not in PORTAL


# ── honest stand-ins for data that does not exist ────────────────────────────

def test_real_data_provider_returns_honest_empties():
    body = PORTAL.split("async function _buildRealAutomationData", 1)[1].split("\nfunction automationRefresh", 1)[0]
    assert "getRegressionSummary: () => null" in body
    assert "getReleaseComparison: () => []" in body
    assert "getImpactedTests: () => []" in body
    assert "release_26b" not in body                      # the hard-coded zero baseline
    assert "automation_ready: null" in body               # no hash-based 'ready to automate' split
    assert "needs_functional_review: failed" not in body


def test_health_status_reflects_the_latest_run_not_all_time_failures():
    body = PORTAL.split("async function _buildRealAutomationData", 1)[1].split("\nfunction automationRefresh", 1)[0]
    assert "runs[0].failed > 0 ? 'Attention Needed'" in body
    assert "'No runs yet'" in body


def test_no_simulated_execution_remains():
    assert "crTriggerSuite" not in PORTAL + WORKBOOK_REVIEW
    assert "_crCompleteSuiteRun" not in PORTAL + WORKBOOK_REVIEW
    assert "cr-suite-run-modal" not in INDEX and "cr-suite-runs-tbody" not in INDEX
    sim = PORTAL.split("function automationRunSimulate()", 1)[1].split("\n}\n", 1)[0]
    assert "runRegression(" not in sim and "_automationExtraRuns.unshift" not in sim


def test_run_progress_shows_only_real_numbers():
    poll = PORTAL.split("async function _automationPollSuiteRun", 1)[1].split("\nfunction _automationRenderSuiteRunResults", 1)[0]
    assert "ramped" not in _code(poll) and "remainingMin" not in _code(poll)
    assert "_demoPacingEnabled()" in poll
    assert "consecutiveErrors" in poll                    # a dead endpoint cannot poll forever


def test_demo_pacing_applies_to_demo_accounts_only():
    assert "function _demoPacingEnabled() { return !!_isScopedDemoAccount; }" in PORTAL
    tg = PORTAL.split("function _tgRevealWithFloor", 1)[1].split("\n}\n", 1)[0]
    assert tg.index("_demoPacingEnabled()") < tg.index("TG_MIN_FLOOR_MS")
    fdd = PORTAL.split("function _fddRevealWithFloor", 1)[1].split("\n}\n", 1)[0]
    assert fdd.index("_demoPacingEnabled()") < fdd.index("FDD_MIN_FLOOR_MS")
    review = WORKBOOK_REVIEW.split("async function crStartReview", 1)[1].split("\n  function _crSetProgress", 1)[0]
    assert "const MIN_DURATION_MS = pace ? 30000 : 0;" in review


def test_sample_data_is_labelled():
    assert "id = 'automation-data-notice'" in PORTAL or "el.id = 'automation-data-notice'" in PORTAL
    assert "Sample data." in PORTAL
    assert "workingProjectId" in PORTAL                   # real project resolved for every account


# ── native dialogs, copy and limits ──────────────────────────────────────────

def test_portal_uses_no_native_dialogs_except_the_load_failure_fallback():
    cleaned = re.sub(r"window\.(alert|confirm|prompt)\(", "", PORTAL)
    assert not re.search(r"(?<![\w.$])(alert|confirm|prompt)\(", cleaned)


def test_upload_limits_in_the_copy_match_the_enforced_limit():
    assert "const MAX_FILE_SIZE_MB   = 150;" in PORTAL
    for text in (PORTAL, INDEX):
        assert "up to 30 MB" not in text
        assert "up to 50 MB" not in text


def test_misleading_training_pool_copy_is_gone():
    for needle in ("Cross-Provider Training Pool", "agent auto-trained", "AUTO-TRAINED",
                   "learn from each other"):
        assert needle not in _code(PORTAL) and needle not in INDEX, needle


def test_leave_warning_no_longer_claims_the_job_vanishes():
    assert "will not appear in History" not in INDEX
    assert "keeps running on the server" in INDEX


def test_running_jobs_survive_leaving_and_returning(js):
    k = js["keepState"]
    assert k["idle"] is False
    assert k["running"] is True
    assert k["finishedAway"] is True and k["finishedAwayOnlyOnce"] is False
    assert k["finishedWhileViewing"] is False
    nav = PORTAL.split("function _doNavigate(page)", 1)[1].split("_pdUpdateGlobalBackBar(page);", 1)[0]
    for page in ("testgen", "impact", "video", "fdd"):
        assert f"page === '{page}'" in nav
    assert nav.count("_keepJobState(page)") == 4


# ── shared UI kit wiring ─────────────────────────────────────────────────────

def test_ui_kit_loads_before_portal_js():
    kit = INDEX.index('src="/ui-kit.js')
    portal = INDEX.index('src="/portal.js')
    assert kit < portal
    assert re.search(r'/ui-kit\.js\?v=\w+', INDEX) and re.search(r'/portal\.js\?v=\w+', INDEX)


def test_ui_kit_exposes_what_portal_and_pages_rely_on():
    for name in ("root.showToast = showToast", "root.uiConfirm = uiConfirm", "root.uiPrompt = uiPrompt",
                 "root.QavaUI = api", "root.friendlyError = friendlyError"):
        assert name in KIT
    # pages/impact-detail.js feature-detects showToast(message, kind)
    assert "function showToast(message, kind, opts)" in KIT


def test_dialog_focus_management_is_generic():
    for needle in ("DIALOG_SEL", "aria-modal", "'Escape'", "e.key === 'Tab'", "__qvReturnFocus", "data-dialog-cancel"):
        assert needle in KIT, needle
    # the one existing confirm modal that has no close button declares its cancel action
    assert re.search(r'<button[^>]*data-dialog-cancel[^>]*onclick="navWarnStay\(\)"', INDEX)


def test_clickable_non_buttons_become_keyboard_operable():
    for needle in ("CLICKABLE_SEL", "tabindex", "data-kbd", "onKbdKeydown"):
        assert needle in KIT, needle


# ── layout / css ─────────────────────────────────────────────────────────────

def test_mobile_nav_drawer_css_is_ordered_so_the_media_query_wins():
    hidden = CSS.index(".ui-nav-toggle, .ui-nav-scrim { display: none; }")
    media = CSS.index("body.nav-open .sidebar { transform: none; visibility: visible;")
    assert hidden < media          # a later base rule would override the media query's display
    assert "@media (max-width: 820px)" in CSS[hidden:media]


def test_toast_dialog_and_state_styles_exist():
    for selector in (".ui-toasts", ".ui-toast-error", ".field-error", ".ui-state-error", ".ui-spinner",
                     "[role=\"button\"]:focus-visible"):
        assert selector in CSS, selector


def test_topbar_cannot_force_horizontal_scroll_on_phones():
    assert ".product-command-trigger span, .product-command-trigger kbd { display: none; }" in CSS


# ── later additions: contrast, escaping, loading and error states ────────────

def test_text_red_token_and_amber_text_meet_contrast():
    assert re.search(r"--ib-red-text:\s*#d61433", CSS)
    assert re.search(r"\.drop-link\s*\{\s*color:\s*var\(--ib-red-text\)", CSS)
    chip = re.search(r"\.pd-chip-blocked\s*\{[^}]*\}", CSS).group(0)
    assert "color: var(--amber)" in chip and "color: var(--hd-amber" not in chip


def test_inline_handlers_never_splice_data_into_selectors_or_unsafe_links():
    assert "_kgTabSelectByType(${jsArg(n.type)})" in PORTAL
    assert "platform-type-tab[data-type=\\\\'${n.type}" not in PORTAL
    # downloads go through the short-lived download token, never a bare link
    assert 'href="/download/${data.job_id}?format=excel" target="_blank"' not in PORTAL


def test_loading_and_error_states_are_shared():
    assert PORTAL.count("QavaUI.loadingState(") >= 10
    assert PORTAL.count("QavaUI.errorState(") >= 12
    hist = PORTAL.split("async function loadHistory()", 1)[1].split("\n}\n", 1)[0]
    assert "if (!res.ok) throw new Error(await _apiErr(res" in hist     # a failed request is not "no jobs"
    assert "emptyEl.classList.add('hidden')" in hist                     # and never shown beside the error


def test_validation_detail_is_normalised_wherever_it_is_thrown():
    thrown = re.findall(r"new Error\((\w+(?:\?)?\.detail) \|\|", PORTAL)
    assert thrown == []        # every `new Error(x.detail || ...)` goes through QavaUI.detailToText
    assert PORTAL.count("new Error(QavaUI.detailToText(") >= 25


def test_phone_topbar_has_no_empty_controls():
    # the label of the search button is hidden under 820px, so it needs its own icon,
    # and the context selectors wrap instead of being squeezed to nothing
    assert ".product-command-trigger::before" in CSS
    assert ".product-context-control { min-width: 0; flex: 1 1 150px; }" in CSS
    assert 'aria-label="Search and navigate"' in INDEX
