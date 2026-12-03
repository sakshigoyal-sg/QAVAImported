#!/usr/bin/env python3
"""Freshness status of the knowledge stores against a target release. Read-only; no network.

    python3 scripts/knowledge_freshness_report.py [--target 26D]

Writes data/oracle_knowledge/freshness_report.json. Records without a verification date are `unverified` however recent their ingestion.
"""
import argparse
import collections
import glob
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.knowledge_freshness import freshness, load_policy  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", default="26D")
    a = ap.parse_args()
    pol = load_policy()
    c, ex, rel = collections.Counter(), {}, collections.Counter()
    for f in glob.glob(str(ROOT / "knowledge_base/oracle_docs/*.json")):
        d = json.loads(Path(f).read_text(encoding="utf-8"))
        rec = {"knowledge_class": "release_documentation", "release": d.get("oracle_version"), "last_verified": (d.get("meta") or {}).get("last_verified"),
               "evidence_class": "inspected_oracle_artifact", "superseded_by": (d.get("meta") or {}).get("superseded_by")}
        s = freshness(rec, a.target, policy=pol)["status"]
        c[s] += 1
        rel[d.get("oracle_version")] += 1
        ex.setdefault(s, Path(f).name)
    pack = json.loads((ROOT / "data/oracle_knowledge/core_hr_functional.json").read_text())
    pc = collections.Counter()
    for t in pack["topics"].values():
        rec = {"knowledge_class": "foundational_functional", "release": None, "last_verified": t.get("last_verified"), "evidence_class": "inspected_oracle_artifact"}
        pc[freshness(rec, a.target, policy=pol)["status"]] += 1
    rep = {"_meta": {"generated_on": date.today().isoformat(), "target_release": a.target.upper(), "policy": "data/oracle_knowledge/knowledge_classes.json",
                     "note": "ingestion date not used; no record carries last_verified yet, so nothing can be `current`", "sme_review": "pending"},
           "oracle_docs_chapters_and_guides": dict(c), "oracle_docs_by_release_edition": dict(rel), "core_hr_functional_topics": dict(pc)}
    (ROOT / "data/oracle_knowledge/freshness_report.json").write_text(json.dumps(rep, indent=1) + "\n")
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
