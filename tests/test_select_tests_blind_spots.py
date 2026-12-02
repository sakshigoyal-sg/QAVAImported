"""dev/select_tests.py must not call a change safe when its tests are outside the Python suite (feedback from Codex T-015)."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("select_tests", Path(__file__).resolve().parent.parent / "dev" / "select_tests.py")
st = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(st)


def test_typescript_playwright_change_is_flagged_not_declared_safe(capsys):
    assert st.main(["tests/playwright/navigation.spec.ts"]) == 0
    out = capsys.readouterr().out
    assert "MANUAL tests/playwright/navigation.spec.ts" in out and "NOT RUN" in out
    assert "no application tests needed" not in out


def test_extracted_router_gets_the_http_coverage_hint(capsys):
    st.main(["core/api_routes/release_explorer.py"])
    out = capsys.readouterr().out
    assert "UNMAPPED core/api_routes/release_explorer.py" in out and "test_api_authz_matrix" in out


def test_docs_only_change_still_needs_no_tests(capsys):
    st.main(["docs/DECISIONS.md"])
    assert "no application tests needed" in capsys.readouterr().out
