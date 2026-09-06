"""
Packet UX-1 Part 2, Packet B — Business Process Coverage's new project-scoped
section. Pure string/structural assertions, no browser/DB dependency, matching
tests/test_ux1_assurance_shell.py's style.

Guards two things: the section exists and is wired to real data sources
(process-map, OTM scenario library), and the page never claims a governed
"X of Y scenarios covered" denominator or a branching Pillar->Module tree —
neither exists in this codebase (see core/otm_scenario_library.py and
core/taxonomy_coverage.py's own docstrings).
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
PORTAL = (ROOT / "static" / "portal.js").read_text(encoding="utf-8")


def test_project_process_coverage_section_exists():
    assert 'id="tax-cov-project-select"' in INDEX
    assert 'id="tax-cov-project-section"' in INDEX


def _project_selected_body() -> str:
    marker = "async function _taxCovProjectSelected(projectId)"
    assert marker in PORTAL
    return PORTAL.split(marker, 1)[1].split("\nasync function", 1)[0]


def test_project_section_wired_to_real_data_sources():
    body = _project_selected_body()
    assert "/process-map" in body
    assert "/otm-scenario-library" in body


def test_never_claims_a_scenario_coverage_denominator():
    import re
    body = _project_selected_body()
    assert "of 24" not in body
    assert not re.search(r"\d+\s+(?:of|/)\s+\d+\s+(?:governed )?scenarios? covered", body, re.IGNORECASE)
    # The real, honest framing this replaces it with:
    assert 'not a "covered of total" figure' in body or "no such governed denominator" in body


def test_reuses_existing_process_map_modal_not_a_reimplementation():
    body = _project_selected_body()
    assert "pmOpenForProject(" in body
