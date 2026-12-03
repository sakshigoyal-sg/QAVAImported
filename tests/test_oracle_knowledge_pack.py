"""The Core HR knowledge pack is built only from the register, scoped by Oracle's own folder, and marked unreviewed."""
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import build_oracle_knowledge_pack as bp  # noqa: E402


def _db(tmp_path):
    p = tmp_path / "rf.db"
    c = sqlite3.connect(p)
    c.execute(
        "CREATE TABLE release_features (release TEXT, change_id TEXT, oracle_feature_id TEXT, feature_name TEXT, "
        "pillar TEXT, module TEXT, oracle_impact_classification TEXT, oracle_enablement_classification TEXT, "
        "ai_related INTEGER, oracle_reference TEXT, source_files TEXT)"
    )
    rows = [
        ("26D", "26D-1", "1", "In scope", "Human Capital Management", "Employment", "None", "Setup Required", 0, "u1",
         "Human Capital Management/x/Human Resources/Global Human Resources/Employment/a.md"),
        ("26D", "26D-2", "2", "Other area", "Human Capital Management", "Payroll", "None", "On", 0, "u2",
         "Human Capital Management/x/Payroll/Payroll/b.md"),
        ("26D", "26D-3", "3", "Wrong pillar", "Enterprise Resource Planning", "Employment", "None", "On", 0, "u3",
         "Enterprise/Global Human Resources/c.md"),
    ]
    c.executemany("INSERT INTO release_features VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
    c.commit()
    c.close()
    return p


def test_scope_is_the_oracle_folder_and_pillar(tmp_path):
    pack = bp.build_pack("core_hr", _db(tmp_path))
    ids = [c["change_id"] for m in pack["modules"] for c in m["changes"]]
    assert ids == ["26D-1"]


def test_pack_is_marked_unreviewed_with_provenance(tmp_path):
    meta = bp.build_pack("core_hr", _db(tmp_path))["_meta"]
    assert meta["sme_review"] == "pending" and meta["sme_reviewed_by"] is None
    assert meta["extension_policy"] and meta["sources"] and meta["known_limits"]


def test_every_change_keeps_its_oracle_reference(tmp_path):
    pack = bp.build_pack("core_hr", _db(tmp_path))
    assert all(c["oracle_reference"] for m in pack["modules"] for c in m["changes"])
    json.dumps(pack)  # serialisable


def test_committed_pack_is_unreviewed_and_traceable():
    p = Path(__file__).resolve().parent.parent / "data" / "oracle_knowledge" / "core_hr.json"
    d = json.loads(p.read_text())
    assert d["_meta"]["sme_review"] == "pending"
    assert d["counts"]["changes"] == sum(len(m["changes"]) for m in d["modules"])
    assert all(c["oracle_reference"].startswith("https://docs.oracle.com/") for m in d["modules"] for c in m["changes"])
