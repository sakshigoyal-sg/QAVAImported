"""Skill discovery and activation proxy plus generated-reference drift. No network, no model calls."""
from _controlled_data import requires_dataset
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dev"))
import check_skill_activation as csa  # noqa: E402


def test_expected_skill_is_in_top_three_for_every_case():
    r = csa.run(k=3, overlap=0.55)
    assert r["misses"] == [], r["misses"]
    assert r["hit_top1"] >= 22


def test_no_two_skill_descriptions_are_near_duplicates():
    assert csa.run()["overlapping_pairs"] == []


@requires_dataset("data/oracle_knowledge/modules/index.json", "data/oracle_knowledge/process_models/cross_module.json", "data/oracle_knowledge/process_models/core_hr.json", "data/oracle_knowledge/domain_coverage.json")
def test_generated_skill_references_are_current():
    p = subprocess.run([sys.executable, str(ROOT / "scripts/build_skill_references.py"), "--check"], capture_output=True, text=True)
    assert p.returncode == 0, p.stdout
