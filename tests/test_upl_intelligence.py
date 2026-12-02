"""Integrity of the UPL-1.0 acquisition manifest and the derived artifacts (data-only; the staging area is not required)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KNOW = ROOT / "data" / "oracle_knowledge"
UPL = KNOW / "upl_intelligence"


def _j(p):
    return json.loads(p.read_text())


def test_only_licence_verified_eligible_repos_are_acquired():
    from core.source_authorization import eligible_repos
    man = _j(KNOW / "upl_staging_manifest.json")
    assert man["_meta"]["live_store_written"] is False
    eligible = set(eligible_repos())
    assert {r["repo"] for r in man["repos"]} == eligible  # exactly the eligible set: no unlicensed or extra repo
    for r in man["repos"]:
        assert r["status"] == "acquired", r["repo"]
        assert r["licence_at_revision"]["version"] == "1.0" and len(r["commit"]) == 40


def test_derived_artifacts_carry_attribution_and_stay_unreviewed():
    for f in UPL.glob("*.json"):
        meta = _j(f)["_meta"]
        assert meta["sme_review"] == "pending" and meta["live_store_written"] is False, f.name
        assert "Universal Permissive License" in meta["attribution"], f.name


def test_skill_index_excludes_skills_that_declare_another_licence():
    skills = _j(UPL / "skill_index.json")["skills"]
    ids = {s["provenance"]["path"] for s in skills}
    assert not any("fusion-resilient-agentic-data-pipeline" in p or "ateam-fusion-skill-prompt-architect" in p for p in ids)
    assert all(s["provenance"]["licence"] == "UPL-1.0" and s["provenance"]["commit"] for s in skills)


def test_dependency_graph_has_no_dangling_edges_and_labels_its_evidence_class():
    g = _j(UPL / "hcm_setup_dependencies.json")
    ids = {n["id"] for n in g["nodes"]}
    assert g["counts"]["dangling_edges"] == 0
    assert all(e["from"] in ids and e["to"] in ids and e["evidence_class"] == "vendor_published_dependency" for e in g["edges"])


def test_flow_candidates_are_never_presented_as_verified():
    f = _j(UPL / "flow_vendor_skill_candidates.json")
    for rows in f["flows"].values():
        assert all(r["evidence_class"] == "lexical_candidate_requires_sme_confirmation" for r in rows)
