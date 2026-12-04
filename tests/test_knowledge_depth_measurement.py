"""Depth matrix and Core HR rubric: logic on synthetic input; committed outputs checked against the controlled packs when present."""
import importlib
import json
import sys
from pathlib import Path

import pytest

from tests._controlled_data import requires_dataset

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
rubric = importlib.import_module("measure_core_hr_rubric")
matrix = importlib.import_module("build_depth_matrix")
ROOT = Path(__file__).resolve().parent.parent


def test_rubric_counts_covered_cells_and_flags_source_gaps():
    pack = {"topics": {
        "a": {"chapters": [1, 2], "matched_total": 2, "process_knowledge": {"business_rules": [{"source_url": "u1"}, {"source_url": "u2"}], "configuration": [{"source_url": "u1"}], "exceptions": []}},
        "b": {"chapters": [], "matched_total": 0, "process_knowledge": {}},
        "c": {"chapters": [1], "matched_total": 1, "process_knowledge": {}}}}
    r = rubric.measure(pack)["summary"]
    assert r["cells"] == 3 * len(rubric.DIMS) and r["covered"] == 2 and r["strong_covered"] == 1  # only business_rules has 2+ distinct chapters
    assert r["topics_with_all_chapters_missing"] == ["b"] and r["topics_evidenced"] == 1


def test_matrix_summary_labels_and_percentages():
    cells = {d: matrix.cell("gap", []) for d in matrix.DIMENSIONS}
    cells["navigation"] = matrix.cell("documented", ["u1", "u2", "u3"])
    cells["setup_dependencies"] = matrix.cell("inferred", ["a"])
    s = matrix.summarise([{"module": "M", "pillar": "projects", "cells": cells}])["projects"]
    assert s["by_state"] == {"documented": 1, "inferred": 1, "gap": 12, "source_missing": 0}
    assert s["strong_cells"] == 1 and s["thin_cells"] == 1
    assert s["documented_pct"] == round(100 / 14, 1) and s["evidence_coverage_pct"] == round(200 / 14, 1)


def test_strength_counts_distinct_evidence_so_a_mention_is_thin():
    assert matrix.cell("documented", ["u", "u", "u"])["strength"] == "thin"  # three mentions of one chapter are still one source
    assert matrix.cell("documented", ["a", "b"])["strength"] == "moderate"
    assert matrix.cell("documented", ["a", "b", "c"])["strength"] == "strong"
    assert matrix.cell("gap", [])["strength"] == "none"


def test_cell_never_claims_documented_without_evidence():
    assert matrix.cell("gap", [], "x")["evidence_count"] == 0


def test_matrix_has_no_cell_without_a_state_or_basis():
    if not matrix.OUT.exists():
        pytest.skip("depth_matrix.json is a controlled output (derived from restricted packs); not present here")
    data = json.loads(matrix.OUT.read_text())
    for m in data["modules"]:
        for d, c in m["cells"].items():
            assert c["state"] in matrix.STATES and c["basis"], (m["module"], d)
            if c["state"] in ("documented", "inferred"):
                assert c["evidence_count"] > 0, (m["module"], d)


@requires_dataset("data/oracle_knowledge/modules/", "data/oracle_knowledge/process_models/")
def test_committed_depth_matrix_matches_controlled_packs():
    assert matrix.OUT.exists()
    assert matrix.build(matrix.ka.external_root() or ROOT)["modules"] == json.loads(matrix.OUT.read_text())["modules"]


@requires_dataset("data/oracle_knowledge/core_hr_functional.json")
def test_committed_rubric_matches_controlled_pack():
    pack = json.loads((rubric.ka.resolve_path("data/oracle_knowledge/core_hr_functional.json")).read_text())
    assert rubric.measure(pack) == json.loads(rubric.OUT.read_text())
