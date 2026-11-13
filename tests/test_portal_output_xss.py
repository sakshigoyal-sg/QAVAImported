"""Regression tests for VAPT-002 and VAPT-003 (2026-11-10 internal VAPT pre-assessment).

VAPT-002: the Copilot / test-chat markdown renderer (`_cpRenderMarkdown`) re-linked a
second URL inside an already-built markdown link's href, which closed the attribute and
let model output add an on* handler. VAPT-003: the Knowledge Base grid put the model's
`priority` value into a class attribute with only whitespace replaced.

The checks run the real functions from static/portal.js under node
(tests/js/output_xss_harness.js); no browser or server is needed.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


@pytest.fixture(scope="module")
def js():
    if not NODE:
        pytest.skip("node is not installed")
    proc = subprocess.run(
        [NODE, str(ROOT / "tests" / "js" / "output_xss_harness.js")],
        capture_output=True, text=True, timeout=60, cwd=str(ROOT),
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


ATTACKS = ["poc", "quoteInUrl", "apostropheInUrl", "nestedLabel", "plainTwice",
           "jsScheme", "boldInUrl", "codeBlock"]


@pytest.mark.parametrize("name", ATTACKS)
def test_markdown_renderer_never_emits_event_handlers(js, name):
    r = js[name]
    assert not r["handlerAttr"], r["html"]
    assert r["anchorsWellFormed"], r["anchors"]


def test_vapt002_poc_link_has_a_single_clean_href(js):
    html = js["poc"]["html"]
    assert html.count("<a ") == html.count("</a>")
    # The attacker text may survive as harmless characters inside a URL path, but never
    # as an attribute: each anchor has exactly the three attributes, and no nested <a>.
    for a in js["poc"]["anchors"]:
        assert a.count('="') == 3, a
    assert "<a href=\"https://docs.oracle.example/ <a" not in html


def test_javascript_scheme_is_never_a_link(js):
    assert js["jsScheme"]["anchors"] == []


def test_normal_markdown_still_renders(js):
    n = js["normal"]
    assert '<a href="https://docs.oracle.com/en/cloud/" target="_blank" rel="noopener">the notes</a>' in n["link"]
    assert 'href="https://docs.oracle.com/a?b=1&amp;c=2"' in n["plain"]
    assert "<strong>Bold</strong>" in n["bold"] and "<em>it</em>" in n["bold"]


def test_vapt003_kb_priority_class_is_reduced_to_safe_characters(js):
    k = js["kbPriority"]
    assert k["found"], "kb-priority class expression in portal.js changed shape; update the harness"
    assert set(k["poc"]) <= set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
    assert k["normal"] == "High"
    assert k["spaced"] == "Very-High"


def test_kb_recommendation_priority_class_uses_the_same_sanitiser():
    src = (ROOT / "static" / "portal.js").read_text(encoding="utf-8")
    assert "kb-priority-${String(r.priority||'').replace(/[^A-Za-z0-9_-]+/g,'-')}" in src
    assert "kb-priority-${(a.priority||'').replace(/\\s+/g,'-')}" not in src
