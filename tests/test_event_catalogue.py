"""
Oracle AI World event booth page (2026-10-25) — the public 26D catalogue
export (scripts/export_26d_event_catalogue.py) and its read-only accessor
(core/event_catalogue.py).
"""
import json
import os
import subprocess
import sys

import pytest

import core.event_catalogue as event_catalogue

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="module")
def catalogue():
    data = event_catalogue.get_catalogue()
    if data is None:
        pytest.skip("event catalogue not built — run scripts/export_26d_event_catalogue.py first")
    return data


def test_catalogue_excludes_internal_fields(catalogue):
    for row in catalogue["changes"]:
        assert "tc" not in row
        assert "an" not in row
        assert "ci" not in row
        assert "ca" not in row
        assert "tp" not in row


def test_catalogue_excludes_industries_only_and_empty_drafts(catalogue):
    for row in catalogue["changes"]:
        assert row["pillars"], f"{row['id']} has no ERP/SCM/HCM pillar"
        assert set(row["pillars"]) <= {"ERP", "SCM", "HCM"}


def test_catalogue_has_no_cx_or_epm_content(catalogue):
    assert "CX" not in catalogue["pillars_available"]
    assert "EPM" not in catalogue["pillars_available"]
    assert set(catalogue["pillars_not_yet_verified"]) == {"CX", "EPM"}


def test_oi_oe_normalized(catalogue):
    seen_oi = {row["oracle_impact"] for row in catalogue["changes"]}
    assert "Small Scale" not in seen_oi  # normalized to "Small scale"
    assert "Large Scale" not in seen_oi  # normalized to "Larger scale"
    seen_oe = {row["oracle_enablement"] for row in catalogue["changes"]}
    assert "Not stated" not in seen_oe  # normalized to "Not specified by Oracle"


def test_every_row_has_oracle_doc_link(catalogue):
    for row in catalogue["changes"]:
        assert row["oracle_url"].startswith("http")


def test_platform_pillar_present_for_agentic_and_redwood_changes(catalogue):
    plat = "Platform, AI Agents and Redwood"
    agentic = [r for r in catalogue["changes"] if r["is_agentic"]]
    assert agentic, "expected at least one agentic AI change"
    assert all(plat in r["ui_modules"] for r in agentic)


def test_get_industry_relevance_loads():
    data = event_catalogue.get_industry_relevance()
    assert data is not None
    assert "ERP" in data
    assert "Other" in data["ERP"]["Financials"]


def test_bad_release_or_missing_files_return_none(tmp_path, monkeypatch):
    monkeypatch.setattr(event_catalogue, "CATALOGUE_PATH", str(tmp_path / "missing.json"))
    event_catalogue._load_json.cache_clear()
    assert event_catalogue.get_catalogue() is None


def test_export_script_runs_cleanly():
    """Smoke-test the export script itself against the real internal dataset —
    skips cleanly if that dataset hasn't been built in this environment."""
    src = os.path.join(ROOT, "data/release_explorer/26D/changes.json")
    if not os.path.isfile(src):
        pytest.skip("internal release_explorer dataset not present in this environment")
    result = subprocess.run(
        [sys.executable, os.path.join(ROOT, "scripts/export_26d_event_catalogue.py")],
        capture_output=True, text=True, cwd=ROOT,
    )
    assert result.returncode == 0, result.stderr
    assert "wrote" in result.stdout
