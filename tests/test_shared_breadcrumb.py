"""Navigation Stage A: the shared breadcrumb component and its two consumers.

* ``QavaUI.renderBreadcrumb`` (static/ui-kit.js) is exercised under node — it is a
  pure, string-returning helper exported through module.exports like errorState.
* The Release assurance journey's gate (static/portal.js
  ``_assuranceJourneySegments``) is extracted from portal.js and run under node
  against the real demo1/demo2 ``allowed_features`` lists from
  core/seed_accounts.py, so "gate, don't hide" is pinned for scoped accounts.
* Structural guards pin both call sites (Studio's st-crumbs, the three
  .assurance-journey mounts) onto the shared component.

The browser-level click-through lives in tests/playwright/breadcrumb.spec.ts.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from core.seed_accounts import DEMO1_ALLOWED_FEATURES, DEMO2_ALLOWED_FEATURES

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"
KIT_PATH = STATIC / "ui-kit.js"
PORTAL = (STATIC / "portal.js").read_text(encoding="utf-8")
INDEX = (STATIC / "index.html").read_text(encoding="utf-8")
STUDIO = (STATIC / "pages" / "studio.js").read_text(encoding="utf-8")
CSS = (STATIC / "style.css").read_text(encoding="utf-8")

NODE = shutil.which("node")


def _extract(src: str, start: str) -> str:
    """Pull one top-level declaration (const [...] / function) out of portal.js."""
    i = src.index(start)
    if start.startswith("const") and src[i:].split("=", 1)[1].lstrip().startswith("'"):
        return src[i:src.index("\n", i)]
    j = src.index("\n}", i) if start.startswith("function") else src.index("\n];", i)
    return src[i:j + 3]


def _run_node(script: str) -> dict:
    if not NODE:
        pytest.skip("node is not installed")
    proc = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=60, cwd=str(ROOT))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def js():
    gate_src = "\n".join([
        _extract(PORTAL, "const _ASSURANCE_JOURNEY_STEPS"),
        _extract(PORTAL, "const _ASSURANCE_JOURNEY_GATED_REASON"),
        _extract(PORTAL, "function _assuranceJourneySegments"),
    ])
    script = f"""
const K = require({json.dumps(str(KIT_PATH))});
{gate_src}
const r = (s, o) => K.renderBreadcrumb(s, o);
const demo1 = {json.dumps(DEMO1_ALLOWED_FEATURES.split(","))};
const demo2 = {json.dumps(DEMO2_ALLOWED_FEATURES.split(","))};
const pages = ['platform-intel', 'taxonomy-coverage', 'automation'];
const journey = {{}};
for (const [who, allowed] of [['full', []], ['demo1', demo1], ['demo2', demo2]]) {{
  journey[who] = {{}};
  for (const p of pages) {{
    const segs = _assuranceJourneySegments(p, allowed);
    journey[who][p] = {{
      segs,
      html: r(segs, {{ variant: 'steps', className: 'assurance-journey', ariaLabel: 'Release assurance journey' }}),
    }};
  }}
}}
console.log(JSON.stringify({{
  trail: r([{{ label: 'Automation Studio', onclick: "stGo('overview');return false" }}, {{ label: 'Tests', id: 'st-crumb' }}],
           {{ className: 'st-crumbs', id: 'st-crumbs' }}),
  deep: r([{{ label: 'A', onclick: 'go(1)' }}, {{ label: 'B', href: '/x' }}, {{ label: 'C' }}]),
  single: r([{{ label: 'Only' }}]),
  empty: r([]),
  none: r(null),
  xss: r([{{ label: '<img src=x onerror=alert(1)>', onclick: 'go()' }}, {{ label: '"><script>' }}]),
  jsarg: r([{{ label: 'Root', onclick: 'stGo(&quot;tests&quot;);return false' }}, {{ label: 'Leaf' }}]),
  rawquote: r([{{ label: 'Root', onclick: 'go("a")' }}, {{ label: 'Leaf' }}]),
  badHref: r([{{ label: 'Root', href: 'javascript:alert(1)' }}, {{ label: 'Leaf' }}]),
  disabledTrail: r([{{ label: 'Gated', disabled: true, disabledReason: 'Not for you', onclick: 'go()' }}, {{ label: 'Here' }}]),
  label: r([{{ label: 'A', onclick: 'x()' }}, {{ label: 'B' }}], {{ ariaLabel: 'Studio path' }}),
  journey,
}}));
"""
    return _run_node(script)


# ── component: trail variant ────────────────────────────────────────────────

def test_trail_markup_keeps_st_crumbs_shape(js):
    h = js["trail"]
    assert h.startswith('<nav class="qv-crumbs st-crumbs" id="st-crumbs" aria-label="Breadcrumb"><ol>')
    assert '<a href="#" onclick="stGo(\'overview\');return false">Automation Studio</a><i aria-hidden="true">/</i>' in h
    assert '<b aria-current="page" id="st-crumb">Tests</b>' in h
    assert h.endswith("</ol></nav>")


def test_last_segment_is_current_plain_text_and_deeper_trails_work(js):
    h = js["deep"]
    assert h.count("<li>") == 3
    assert h.count('<i aria-hidden="true">/</i>') == 2
    assert '<a href="#" onclick="go(1)">A</a>' in h
    assert '<a href="/x">B</a>' in h
    assert '<b aria-current="page">C</b>' in h
    assert h.count("aria-current") == 1


def test_fewer_than_two_segments_renders_nothing(js):
    assert js["single"] == js["empty"] == js["none"] == ""


def test_labels_are_escaped(js):
    h = js["xss"]
    assert "<img" not in h and "<script" not in h
    assert "&lt;img src=x onerror=alert(1)&gt;" in h
    assert "&quot;&gt;&lt;script&gt;" in h


def test_onclick_follows_jsarg_convention_without_double_escaping(js):
    # jsArg() output is already attribute-escaped; the kit must not escape it again.
    assert 'onclick="stGo(&quot;tests&quot;);return false"' in js["jsarg"]
    assert "&amp;quot;" not in js["jsarg"]
    # A raw double quote can never close the attribute early.
    assert 'onclick="go(&quot;a&quot;)"' in js["rawquote"]


def test_unsafe_href_is_dropped(js):
    assert "javascript:" not in js["badHref"]
    assert '<a href="#">Root</a>' in js["badHref"]


def test_disabled_trail_segment_is_visible_inert_and_explained(js):
    h = js["disabledTrail"]
    assert "Gated" in h
    assert "onclick" not in h and "<a " not in h
    assert 'aria-disabled="true"' in h and 'title="Not for you"' in h
    rid = re.search(r'aria-describedby="([^"]+)"', h).group(1)
    assert f'<span class="qv-sr-only" id="{rid}">Not for you</span>' in h


def test_custom_aria_label(js):
    assert 'aria-label="Studio path"' in js["label"]


# ── assurance journey: steps variant + gate-not-hide ────────────────────────

def _buttons(html):
    return re.findall(r"<button[^>]*>.*?</button>", html)


def test_full_access_journey_matches_previous_markup_in_effect(js):
    for page, idx in (("platform-intel", 0), ("taxonomy-coverage", 1), ("automation", 2)):
        h = js["journey"]["full"][page]["html"]
        assert h.startswith('<nav class="qv-steps assurance-journey" aria-label="Release assurance journey"><ol>')
        btns = _buttons(h)
        assert len(btns) == 3
        for i, b in enumerate(btns):
            assert f'<span aria-hidden="true">{i + 1}</span>' in b
            if i == idx:
                assert 'class="active" aria-current="step"' in b and "onclick" not in b
            else:
                assert "onclick=\"navigateTo(" in b and "disabled" not in b
    # The original click targets, unchanged.
    h = js["journey"]["full"]["automation"]["html"]
    assert "navigateTo('platform-intel');platformIntelInit()" in h.replace("&#39;", "'")
    assert "navigateTo('taxonomy-coverage');platformTaxonomyCoverageInit()" in h.replace("&#39;", "'")


@pytest.mark.parametrize("who", ["demo1", "demo2"])
def test_scoped_accounts_get_disabled_not_hidden_steps(js, who):
    # demo1/demo2 have 'automation' but neither platform-intel nor taxonomy-coverage.
    j = js["journey"][who]["automation"]
    btns = _buttons(j["html"])
    assert len(btns) == 3, "gated steps must still be rendered"
    for b in btns[:2]:
        assert " disabled" in b
        assert "onclick" not in b
        assert "title=\"Not part of this account&#39;s current toolkit\"" in b
    assert 'aria-current="step"' in btns[2]
    # Only the current step is live → the existing "fewer than 2 live" rule drops the bar.
    assert sum(1 for s in j["segs"] if not s.get("disabled")) == 1
    # From a page the account could reach only by deep link, 2 steps are live and the
    # unreachable one stays visible but inert.
    t = js["journey"][who]["taxonomy-coverage"]
    btns = _buttons(t["html"])
    assert " disabled" in btns[0] and "onclick" not in btns[0]
    assert "onclick" in btns[2] and "disabled" not in btns[2]
    assert sum(1 for s in t["segs"] if not s.get("disabled")) == 2


def test_portal_render_applies_the_hidden_rule_through_the_component():
    code = PORTAL[PORTAL.index("function _renderAssuranceJourneys"):PORTAL.index("function _gateAssuranceJourneySteps")]
    assert "QavaUI.renderBreadcrumb(segs" in code
    assert "variant: 'steps'" in code
    assert "live < 2 ? ' hidden' : ''" in code
    gate = PORTAL[PORTAL.index("function _gateAssuranceJourneySteps"):]
    gate = gate[:gate.index("\n}")]
    assert "_renderAssuranceJourneys(allowed || [])" in gate
    assert "_gateAssuranceJourneySteps(allowed);" in PORTAL  # still called from _applyFeatureScope


# ── call sites ──────────────────────────────────────────────────────────────

def test_assurance_journeys_render_through_mounts():
    assert 'class="assurance-journey"' not in INDEX
    for page in ("platform-intel", "taxonomy-coverage", "automation"):
        assert f'<div class="assurance-journey-mount" data-assurance-step="{page}"></div>' in INDEX
    # Mounts must precede portal.js, which renders them on load.
    assert INDEX.rindex("assurance-journey-mount") < INDEX.index('<script src="/portal.js?v=')
    assert INDEX.index('<script src="/ui-kit.js?v=') < INDEX.index('<script src="/portal.js?v=')


def test_studio_crumbs_use_shared_component():
    assert '<nav class="st-crumbs"' not in STUDIO
    assert "${stCrumbsHtml('overview')}" in STUDIO
    fn = STUDIO[STUDIO.index("function stCrumbsHtml"):]
    fn = fn[:fn.index("\n}")]
    assert "QavaUI.renderBreadcrumb(" in fn
    assert "stGo(${jsArg('overview')});return false" in fn
    assert "id: 'st-crumb'" in fn and "className: 'st-crumbs'" in fn
    assert "crumbs.outerHTML = stCrumbsHtml(area)" in STUDIO


def test_shared_breadcrumb_css_exists_and_bespoke_blocks_are_gone():
    for sel in (".qv-crumbs", ".qv-steps button[disabled]", ".qv-steps button:focus-visible",
                ".qv-crumbs a:focus-visible", ".qv-sr-only"):
        assert sel in CSS
    # Stage D: the two drifted bespoke blocks were removed; .qv-steps is the
    # only place the journey bar is styled.
    assert ".assurance-journey button" not in CSS
    assert ".assurance-journey {" not in CSS
