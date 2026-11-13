"""
Review pass over the SPA page modules (static/pages/*.js except studio.js and flow-builder.js) and the public
Oracle AI World booth page (static/marketing/oracle-ai-site/event-26d-impact/).

* every touched script passes `node --check` (skipped when node is not installed);
* the pure helpers of the booth page and of the shared F2UI helpers (static/pages/product-shell.js) are
  exercised in a Node vm with a DOM stub (tests/js/*.js), so no browser is needed;
* the booth's data and delivery: the exporter's opt-in rule, the public payload's field allow-list, the
  controlled vocabulary shared with app.py, and the gzip / ETag delivery of the two public JSON files;
* a few source-level guards for fixes that are easy to regress (no raw-JSON alerts, no invented "Create action",
  no staged fake progress, no hand-quoted inline-handler arguments).
"""
import gzip
import importlib.util
import json
import os
import re
import shutil
import subprocess

import httpx
import pytest

import core.event_catalogue as event_catalogue

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")

BOOTH_DIR = "static/marketing/oracle-ai-site/event-26d-impact"
JS_FILES = [
    "static/pages/product-shell.js", "static/pages/release-cycle.js", "static/pages/release-explorer.js",
    "static/pages/feature-adoption.js", "static/pages/impact-detail.js", "static/pages/regression-suite-review.js",
    "static/pages/config-review.js", "static/pages/config-studio.js", "static/pages/automation-pricing.js",
    BOOTH_DIR + "/app.js", "tests/js/booth_harness.js", "tests/js/f2ui_harness.js",
]


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def _harness(name):
    res = subprocess.run([NODE, os.path.join(ROOT, "tests", "js", name), ROOT], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


@pytest.fixture(scope="module")
def booth():
    if NODE is None:
        pytest.skip("node is not installed")
    return _harness("booth_harness.js")


@pytest.fixture(scope="module")
def f2ui():
    if NODE is None:
        pytest.skip("node is not installed")
    return _harness("f2ui_harness.js")


# ── syntax ────────────────────────────────────────────────────────────────────

@needs_node
@pytest.mark.parametrize("rel", JS_FILES)
def test_script_passes_node_check(rel):
    res = subprocess.run([NODE, "--check", os.path.join(ROOT, rel)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


# ── booth page helpers ────────────────────────────────────────────────────────

def test_booth_priority_rule_is_the_disclosed_one(booth):
    assert booth["prio"] == {"low": "Low", "ends": "High", "larger": "High", "agentic": "High", "optin": "Medium", "setup": "Medium"}


def test_booth_action_badge_ignores_oracles_potential_setup(booth):
    assert booth["action"] == {"potential": False, "required": True, "optin": True, "none": False}


def test_booth_never_links_anything_but_https_and_escapes_text(booth):
    assert booth["safeUrl"]["js"] == "" and booth["safeUrl"]["data"] == "" and booth["safeUrl"]["http"] == ""
    assert booth["safeUrl"]["https"].startswith("https://docs.oracle.com/")
    assert "<" not in booth["esc"] and "&lt;a" in booth["esc"] and "&quot;" in booth["esc"] and "&#39;" in booth["esc"]


def test_booth_api_errors_become_readable_text(booth):
    assert booth["apiErr"] == {"list": "a b", "str": "plain", "none": "", "obj": ""}


def test_share_link_round_trips_and_drops_anything_outside_the_vocabulary(booth):
    assert booth["hash"].startswith("#v=1&i=")
    assert booth["parsed"]["industries"] == ["Manufacturing", "Healthcare"]
    assert booth["parsed"]["pillars"] == ["ERP", "SCM"]
    assert booth["parsed"]["modules"] == {"ERP": ["Financials"], "SCM": ["Inventory Management"]}
    # a hand-edited link: unknown industry, pillar, module and a script tag
    after = booth["afterBad"]
    assert after["industries"] == ["Manufacturing"]
    assert after["pillars"] == ["ERP"]
    assert after["modules"] == {"ERP": ["Financials"]}
    assert booth["notHash"] is None


def test_unverified_pillar_always_appears_in_results_and_never_blocks_continue(booth):
    r = booth["results"]
    assert r["total"] == booth["expectedFinancials"] > 0
    assert r["unverified"] == ["CX"]          # it used to vanish when no module was chosen for it
    assert booth["cxOnly"] == {"canContinue": True, "unverified": ["CX"]}
    assert booth["hcmNoModules"]["nothing"] == ["HCM"] and booth["hcmNoModules"]["canContinue"] is False


def test_modules_without_any_change_are_not_offered(booth):
    assert "Other ERP changes" not in booth["erpModulesOffered"]
    assert booth["deadOffered"] == [[], [], []]
    assert "Financials" in booth["erpModulesOffered"]


def test_relevance_notes_use_exact_names_then_documented_aliases_and_never_invent(booth):
    assert booth["rel"]["exact"] and booth["rel"]["alias"] and booth["rel"]["aliasRisk"]
    assert booth["rel"]["none"] is None          # a module with no note shows no note at all
    assert booth["aliasesOk"] is True            # every alias names a picker module and an existing note


# ── the vocabulary the page offers must be accepted by the server ────────────

def test_booth_vocabulary_matches_the_servers(booth):
    import app as _app
    pillars = set(booth["vocab"]["pillars"])
    assert pillars == _app._EVENT_PILLARS
    assert set(booth["vocab"]["industries"]) == _app._EVENT_INDUSTRIES
    offered = {m for mods in booth["vocab"]["modules"].values() for m in mods}
    # a module the visitor can tick but the server rejects would make the lead POST fail with a 422
    assert offered <= _app._EVENT_MODULES, sorted(offered - _app._EVENT_MODULES)


# ── booth data ────────────────────────────────────────────────────────────────

ALLOWED_PUBLIC_FIELDS = {
    "id", "name", "pillars", "ui_modules", "product_area", "module", "summary", "oracle_impact", "oracle_enablement",
    "oracle_url", "is_ai_related", "is_agentic", "is_redwood", "needs_workflow_review", "opt_in_required",
    "opt_in_ends_26d", "geo_signal", "tax_signal", "affected_objects", "impacted_business_processes",
    "impacted_regions", "oracle_recommended_actions", "is_newly_added",
}


def _catalogue():
    data = event_catalogue.get_catalogue()
    if data is None:
        pytest.skip("event catalogue not built")
    return data


def test_public_payload_carries_only_allow_listed_fields():
    """Stricter than the 'no internal field' test: a new field added to the export has to be added here on purpose."""
    for row in _catalogue()["changes"]:
        assert set(row) == ALLOWED_PUBLIC_FIELDS, set(row) ^ ALLOWED_PUBLIC_FIELDS
        assert row["oracle_url"].startswith("https://")


def _exporter():
    spec = importlib.util.spec_from_file_location("export_26d_event_catalogue", os.path.join(ROOT, "scripts", "export_26d_event_catalogue.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("ox,expected", [("26D", True), ("27B", False), ("27C", False), ("27D", False), ("20A", False), (None, False), ("", False)])
def test_opt_in_closes_in_26d_only_when_oracle_says_26d(ox, expected):
    """ox is the release an opt-in ENDS in; bool(ox) used to badge every opt-in 'closes in 26D'."""
    row = {"id": "26D-T1", "n": "n", "p": ["ERP"], "a": "Financials", "m": "General Ledger", "s": "s",
           "oi": "Small scale", "oe": "Opt In", "ox": ox}
    out = _exporter().public_row(row, {}, "https://docs.oracle.com/x.htm")
    assert out["opt_in_ends_26d"] is expected
    assert out["opt_in_required"] is True


def test_every_opt_in_flagged_as_closing_in_26d_is_26d_in_the_explorer_data():
    src = os.path.join(ROOT, "data", "release_explorer", "26D", "changes.json")
    if not os.path.isfile(src):
        pytest.skip("internal release_explorer dataset not present")
    with open(src, encoding="utf-8") as f:
        ox = {r["id"]: r.get("ox") for r in json.load(f)["rows"]}
    flagged = [r["id"] for r in _catalogue()["changes"] if r["opt_in_ends_26d"]]
    assert flagged, "expected at least one opt-in closing in 26D"
    assert all(ox.get(i) == "26D" for i in flagged), [i for i in flagged if ox.get(i) != "26D"]


# ── delivery of the two public JSON files ────────────────────────────────────

def test_http_parts_gzip_etag_and_not_modified():
    ok = event_catalogue.http_parts("catalogue", "gzip, deflate", "")
    assert ok is not None
    status, body, headers = ok
    assert status == 200 and headers["Content-Encoding"] == "gzip" and "max-age" in headers["Cache-Control"]
    assert headers["Vary"] == "Accept-Encoding"
    assert json.loads(gzip.decompress(body))["count"] == _catalogue()["count"]
    status_id, body_id, headers_id = event_catalogue.http_parts("catalogue", "identity", "")
    assert status_id == 200 and "Content-Encoding" not in headers_id and len(body_id) > len(body) * 3
    status_304, body_304, _ = event_catalogue.http_parts("catalogue", "gzip", headers["ETag"])
    assert status_304 == 304 and body_304 == b""
    assert event_catalogue.http_parts("catalogue", "gzip", '"something-else"')[0] == 200
    assert event_catalogue.http_parts("nothing", "gzip", "") is None


def test_http_parts_none_when_the_file_is_missing(tmp_path, monkeypatch):
    monkeypatch.setitem(event_catalogue._PATHS, "catalogue", str(tmp_path / "missing.json"))
    assert event_catalogue.http_parts("catalogue", "gzip", "") is None


@pytest.mark.anyio
async def test_public_routes_are_compressed_validated_and_cacheable():
    import app as _app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
        for path in ("/api/event/26d-impact/catalogue", "/api/event/26d-impact/industry-relevance"):
            r = await c.get(path, headers={"Accept-Encoding": "gzip"})
            assert r.status_code == 200 and r.headers["content-encoding"] == "gzip", path
            assert "max-age" in r.headers["cache-control"] and r.headers["etag"]
            again = await c.get(path, headers={"If-None-Match": r.headers["etag"]})
            assert again.status_code == 304 and again.content == b""
        body = (await c.get("/api/event/26d-impact/catalogue", headers={"Accept-Encoding": "gzip"})).json()
        assert body["count"] == len(body["changes"]) > 0


# ── shared F2UI helpers and shell metadata ───────────────────────────────────

def test_friendly_errors_never_show_raw_exception_text(f2ui):
    f = f2ui["friendly"]
    assert f["network"].startswith("Could not reach the server")
    assert "undefined" not in f["engine"] and f["engine"] == "Something went wrong. Please try again."
    assert f["api"] == "Session expired. Please sign in again."
    assert f["fallback"] == "Custom fallback" and f["plain"] == "Plain message"


def test_api_detail_is_always_text(f2ui):
    d = f2ui["detail"]
    assert d["string"] == "text" and d["list"] == "m1; m2" and d["empty"] == "" and d["none"] == "fallback"
    assert d["blockers"] == "Override needed. r1 r2"


def test_csv_cells_cannot_run_as_spreadsheet_formulas(f2ui):
    c = f2ui["csv"]
    assert c["formula"] == "'=cmd|calc" and c["plus"] == "'+1" and c["at"] == "'@SUM(A1)"
    assert c["comma"] == '"a,b"' and c["quote"] == '"say ""hi"""' and c["newline"] == '"a\nb"'
    assert c["nul"] == "" and c["plain"] == "plain"


def test_page_titles_name_the_page_and_every_sidebar_page_has_one(f2ui):
    assert f2ui["titleRx"] == "Release Explorer · QAVA"
    assert f2ui["titleUnknown"] == "some-new-page · QAVA"      # the fallback that used to show for 10+ real pages
    assert f2ui["leaveHookRan"] == "ran"
    nav_pages = set(re.findall(r'<a class="nav-item"[^>]*data-page="([a-z-]+)"', _read("static/index.html")))
    assert nav_pages, "no sidebar pages found"
    assert nav_pages <= set(f2ui["metaPages"]), sorted(nav_pages - set(f2ui["metaPages"]))
    assert {"release-explorer", "feature-adoption", "config-review", "config-studio"} <= set(f2ui["commandPages"])


# ── source-level guards ──────────────────────────────────────────────────────

PAGE_FILES = [f for f in JS_FILES if f.startswith("static/pages/")]


@pytest.mark.parametrize("rel", PAGE_FILES + [BOOTH_DIR + "/app.js"])
def test_no_inline_handler_hand_quotes_an_interpolated_value(rel):
    """CLAUDE.md Security Controls: string arguments to inline handlers go through jsArg(), never '${...}'."""
    bad = re.findall(r"""on[a-z]+="[^"]*'\$\{""", _read(rel))
    assert not bad, bad


def test_booth_main_is_not_a_live_region():
    html = _read(BOOTH_DIR + "/index.html")
    main = re.search(r"<main[^>]*>", html).group(0)
    assert "aria-live" not in main
    assert 'id="evt-live"' in html and 'role="status"' in html


def test_no_invented_actions_or_fake_progress():
    for rel in ("static/pages/config-review.js", "static/pages/feature-adoption.js"):
        text = _read(rel)
        assert "Create action" not in text and "Action created" not in text, rel
        assert "Flag for follow-up" in text and "this browser" in text, rel
    assert "CRV_TOTAL_SECONDS" not in _read("static/pages/config-review.js")


def test_config_studio_messages_survive_the_rerender_they_precede():
    text = _read("static/pages/config-studio.js")
    assert "keepMsg" in text and "silent" in text
    assert "csRender({ keepMsg: true })" in text
    code = "\n".join(line for line in text.split("\n") if not line.lstrip().startswith("//"))
    assert code.count("window.prompt(") == 1 and code.count("window.confirm(") == 1   # only the fallback in _csAsk


def test_exporter_no_longer_treats_any_release_code_as_26d():
    assert 'bool(row.get("ox"))' not in _read("scripts/export_26d_event_catalogue.py")
