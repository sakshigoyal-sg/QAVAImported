"""VAPT-036: inline handlers never hand-quote an interpolated string.

CLAUDE.md, Security Controls -> "Inline handlers": every string argument of an
inline on*="" handler is built with jsArg(x). `'${x}'` inside the attribute is
HTML-decoded by the browser before the handler runs, so an apostrophe in the
value (even an escapeHtml()'d one) ends the JS string.

Scope: every .js file under static/ (vendor bundles included) and
static/index.html. tests/test_navigation_stages.py keeps the narrower original
check; this file is the repo-wide one. Static only: no browser, no server.
"""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"

FILES = sorted(STATIC.rglob("*.js")) + [STATIC / "index.html"]

# on*="...'${   (also the \" form used inside a JS string literal)
ATTR_DQ = re.compile(r"""\bon[a-z]+\s*=\s*\\?"[^"\n]*'\$\{""")
# on*='..."${   (attribute in single quotes, argument hand-quoted with double quotes)
ATTR_SQ = re.compile(r"""\bon[a-z]+\s*=\s*\\?'[^'\n]*"\$\{""")
# a handler kept in a property and put into an attribute later:  onClick: `fn('${x}')`
PROP = re.compile(r"""\b(?:go|onClick|onclick|handler)\s*:\s*[^\n]*?`[^`\n]*\('\$\{""")
# string concatenation instead of a template literal:  onclick="fn(\'' + x + '\')"
CONCAT = re.compile(r"""\bon[a-z]+\s*=\s*\\?"[^"\n]*\\'\s*'\s*\+""")

# (path relative to static/, exact stripped line) -> why the value is provably constant.
# Keep this empty unless a case cannot be written with jsArg; never add a value
# that comes from the server, the URL or user input.
ALLOW = {
    ("ui-kit.js",
     "return '<button type=\"button\" class=\"btn-outline ui-retry\" onclick=\"QavaUI.retry(\\'' + id + '\\')\">' +"):
        "id is 'r' + an incrementing counter (ui-kit.js's own retrySeq) -- digits only, "
        "never contains a quote; jsArg isn't available here because ui-kit.js loads before portal.js.",
}  # type: dict


def _violations(path: Path):
    rel = path.relative_to(STATIC).as_posix()
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if len(line) > 20000:          # minified vendor bundle line: checked below as one string
            hit = ATTR_DQ.search(line) or ATTR_SQ.search(line)
        else:
            hit = ATTR_DQ.search(line) or ATTR_SQ.search(line) or PROP.search(line) or CONCAT.search(line)
        if hit and (rel, line.strip()) not in ALLOW:
            out.append("%s:%d: %s" % (rel, n, line.strip()[:160]))
    return out


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.relative_to(STATIC).as_posix())
def test_no_hand_quoted_inline_handler_argument(path):
    bad = _violations(path)
    assert not bad, "hand-quoted inline handler argument (use jsArg):\n" + "\n".join(bad)


def test_allow_list_entries_still_exist():
    for (rel, line) in ALLOW:
        text = (STATIC / rel).read_text(encoding="utf-8")
        assert line in text, "stale allow-list entry: %s: %s" % (rel, line)


def test_the_patterns_catch_what_they_should():
    assert ATTR_DQ.search("""`<button onclick="iaDetailInit('${jobId}')">`""")
    assert ATTR_DQ.search("""`<a onclick="go('${escapeHtml(name)}')">`""")
    assert ATTR_DQ.search("""'<a onchange=\\"pick(1, '${id}')\\">'""")
    assert ATTR_SQ.search("""`<a onclick='go("${name}")'>`""")
    assert PROP.search("""onClick: jobId ? `iaDetailInit('${jobId}')` : X,""")
    assert CONCAT.search("""'<a onclick="go(\\'' + name + '\\')">'""")
    assert not ATTR_DQ.search("""`<button onclick="iaDetailInit(${jsArg(jobId)})">`""")
    assert not ATTR_DQ.search("""`<a onclick="stGo('runs', ${r.id})">`""")
    assert not ATTR_DQ.search("""`<a class="x" title='${t}' onclick="go()">`""")
    assert not PROP.search("""onClick: jobId ? `iaDetailInit(${jsArg(jobId)},{tab:'optin'})` : X,""")


def test_jsarg_helper_is_still_defined():
    assert re.search(r"^function jsArg\(", (STATIC / "portal.js").read_text(encoding="utf-8"), re.M)
