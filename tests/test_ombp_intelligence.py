"""OMBP processing infrastructure and its non-consumption guarantees, over synthetic fixtures only.

The workbook-derived tables (alias merges, related links, keyword links, data-quality notes) and the generated map are controlled local
datasets (ADR-100 hold) and are not in this repository. Assertions about their actual content live in the local, git-ignored
tests/controlled/test_ombp_workbook_facts.py. Everything here uses invented names so it runs with no controlled data present.
"""
import json
import re
from pathlib import Path

import pytest

import scripts.build_ombp_intelligence as B
from core import oracle_ombp as O
from core.source_authorization import decision, load_registry, validate_registry

ROOT = Path(__file__).resolve().parent.parent

SRC = {
    "_meta": {"files": ["synthetic.xlsx"], "contains_no": ["roles", "process stages", "business scenarios", "tags", "dependencies"]},
    "navigator_rows": [
        {"name": "Widget Intake to Widget Dispatch", "pillar": "P1", "test_scripts": 4},
        {"name": "Gadget Quote to Gadget Invoice", "pillar": "P2", "test_scripts": 6},
    ],
    "industry_sheets": {
        "alpha": ["Widget Intake to Widget Dispatch", "Gizmo Intake to Gizmo Dispatch", "Gadget Quote to Gadget Invoice", "Gadget Quote to Gadget Invoice"],
        "beta": ["Gizmo Intake to Gizmo Dispatch", "Gadget Quote to Gadget Invoice"],
        "mods": ["Widget Intake to Widget Dispatch"],
    },
    "stated_industry_coverage": {"alpha": [2, 3, 66.7], "beta": [1, 2, 50.0]},
    "stated_module_coverage": {"mods": [1, 1]},
    "industry_counts_raw": {"alpha": 4},
}
CFG = {
    "word_fix": {"dispatches": "dispatch"},
    "alias": {"gizmo intake to gizmo dispatch": ["widget intake to widget dispatch", "medium", "synthetic wording"]},
    "related": {"gadget quote to gadget invoice": "widget intake to widget dispatch"},
    "keyword_modules": [["widget", ["Widgets"]], ["gadget", ["Gadgets", "Not A Pack"]]],
    "data_quality_notes": ["synthetic note"],
    "industry_notes": {"beta": "synthetic industry note"},
    "module_sheets": {"mods": "MODS"},
}
MODS = {"Widgets": "PillarA", "Gadgets": "PillarB"}


@pytest.fixture()
def built():
    return B.build(src=SRC, cfg=CFG, mods=MODS, flows={"Widgets": ["Flow X"]})


def _by_key(built):
    return {o["canonical_key"]: o for o in built["ombp_catalog.json"]["ombps"]}


def test_build_is_deterministic_and_pure(built):
    assert json.dumps(built, sort_keys=True) == json.dumps(B.build(src=SRC, cfg=CFG, mods=MODS, flows={"Widgets": ["Flow X"]}), sort_keys=True)


def test_alias_merge_is_flagged_with_its_tier_and_unlisted_names_stay_distinct(built):
    o = _by_key(built)["widget intake to widget dispatch"]
    assert any(m[1] == "medium" for m in o["inferred"]["spelling_merges"])
    assert set(o["spellings"]) == {"Widget Intake to Widget Dispatch", "Gizmo Intake to Gizmo Dispatch"}
    assert "gadget quote to gadget invoice" in _by_key(built)  # a related name is linked, never merged
    assert B.canon("Gadget Quote to Gadget Invoice", CFG)[0] != B.canon("Widget Intake to Widget Dispatch", CFG)[0]


def test_related_names_are_reported_as_links_not_merges(built):
    assert _by_key(built)["gadget quote to gadget invoice"]["inferred"]["related_ombp_not_merged"] == "widget intake to widget dispatch"


def test_records_have_no_fabricated_dimensions_and_are_always_sme_pending(built):
    for o in built["ombp_catalog.json"]["ombps"]:
        assert set(o) == {"id", "name", "canonical_key", "spellings", "documented", "inferred", "evidence"}
        assert o["evidence"]["sme_review"] == "pending" and o["evidence"]["executable_verified"] is False
        assert o["inferred"]["basis"] == "inferred_keyword"
    meta = built["ombp_catalog.json"]["_meta"]
    assert {"roles", "process stages", "business scenarios", "tags", "dependencies"} <= set(meta["contains_no"])
    assert "unverified" in meta["executable_coverage"] and meta["sme_review"] == "pending"


def test_documented_cells_come_from_the_source_and_totals_add_up(built):
    cat = built["ombp_catalog.json"]
    assert cat["summary"]["test_scripts_total"] == sum(r["test_scripts"] for r in SRC["navigator_rows"])
    assert cat["summary"]["navigator_automated_claimed"] == len({B.canon(r["name"], CFG)[0] for r in SRC["navigator_rows"]})


def test_fusion_module_links_name_only_existing_packs(built):
    for o in built["ombp_catalog.json"]["ombps"]:
        assert set(o["inferred"]["fusion_modules"]) <= set(MODS)
    assert "Not A Pack" not in json.dumps(built)
    assert _by_key(built)["widget intake to widget dispatch"]["inferred"]["flows"] == ["Flow X"]


def test_recomputed_coverage_is_monotonic_and_stated_figures_sit_beside_it(built):
    for ind, row in built["ombp_industry_matrix.json"]["industries"].items():
        c = row["navigator_covered"]
        assert c["strict"]["count"] <= c["plus_high"]["count"] <= c["plus_medium"]["count"] <= row["distinct_ombps"]
        assert row["stated_in_workbook"] is not None
    assert built["ombp_industry_matrix.json"]["industries"]["beta"]["note"] == "synthetic industry note"
    assert "mods" not in built["ombp_industry_matrix.json"]["industries"]  # a module sheet is not an industry
    assert built["ombp_automation_gaps.json"]["data_quality"] == ["synthetic note"]


def test_absent_config_is_empty_and_nothing_is_merged_or_linked(tmp_path):
    cfg = B.load_config(tmp_path / "missing.json")
    assert cfg["alias"] == {} and cfg["related"] == {} and cfg["keyword_modules"] == []
    out = B.build(src=SRC, cfg=cfg, mods=MODS, flows={})
    assert len(out["ombp_catalog.json"]["ombps"]) == 3  # no alias merge: three distinct canonical names
    assert all(o["inferred"]["fusion_modules"] == [] for o in out["ombp_catalog.json"]["ombps"])


@pytest.mark.parametrize("content", ["{not json", "[]", '"text"'])
def test_malformed_config_raises_instead_of_passing_as_empty(tmp_path, content):
    f = tmp_path / "builder_config.json"
    f.write_text(content)
    with pytest.raises(ValueError):  # json.JSONDecodeError is a ValueError
        B.load_config(f)


@pytest.fixture()
def lookup(tmp_path, built, monkeypatch):
    for name, body in built.items():
        (tmp_path / name).write_text(json.dumps(body))
    monkeypatch.setattr(O, "_DIR", tmp_path)
    monkeypatch.setattr(O, "_cache", {})
    return tmp_path


def test_lookups_serve_the_generated_files_and_report_absence(lookup):
    o = O.find_ombp("gizmo intake to gizmo dispatch")  # any spelling resolves to the canonical record
    assert o and o["canonical_key"] == "widget intake to widget dispatch"
    assert O.find_ombp("No Such Process") is None
    assert {x["name"] for x in O.ombps_for_module("Gadgets")} == {"Gadget Quote to Gadget Invoice"}
    assert O.list_ombps(industry="beta") and O.industry_coverage("alpha")["distinct_ombps"] == 2
    assert O.status()["sme_review"] == "pending"


def test_lookups_return_explicit_empty_results_when_the_map_is_absent(tmp_path, monkeypatch):
    monkeypatch.setattr(O, "_DIR", tmp_path / "absent")
    monkeypatch.setattr(O, "_cache", {})
    assert O.list_ombps() == [] and O.find_ombp("Anything") is None and O.ombps_for_module("Payables") == []
    assert O.industry_coverage("alpha") is None and O.automation_gaps() == {}
    assert O.status() == {"sme_review": None, "reuse_status": None, "executable_coverage": None}


def test_source_registry_holds_reuse_and_stays_valid():
    reg = load_registry()
    assert validate_registry(reg) == []
    for action in ("embedding_indexing", "runtime_retrieval", "commercial_product_use", "customer_facing_reproduction"):
        assert not decision("infobeans_internal_ombp_workbooks", action)["allowed"]


def test_ombp_map_is_not_consumed_by_prompts_retrieval_or_ingestion():
    offenders = []
    for py in list((ROOT / "core").rglob("*.py")) + list((ROOT / "agent").rglob("*.py")) + list((ROOT / "generators").rglob("*.py")):
        if py.name == "oracle_ombp.py":
            continue
        text = py.read_text(errors="ignore")
        if re.search(r"oracle_ombp|ombp_intelligence", text):
            offenders.append(str(py.relative_to(ROOT)))
    assert offenders == [], f"OMBP map must stay internal-only (ADR-100 hold): {offenders}"
