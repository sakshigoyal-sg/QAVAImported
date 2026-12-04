#!/usr/bin/env python3
"""Core HR completeness rubric (A2 step 2): coverage of the rubric, not correctness.

Denominator: the 30 topics of the Core HR functional pack, defined from the chapter structure of Oracle's guides (fawhr, faigh), crossed
with the 13 process-knowledge dimensions the pack records. A cell is covered when at least one machine-verified quote supports that
dimension for that topic. Not every dimension applies to every topic; applicability is SME-pending, so the raw percentage is a floor of
what is evidenced, never a statement about implementation completeness or answer accuracy.
Writes core_hr_rubric.json under the external bundle (QAVA_KNOWLEDGE_DIR) or the checkout. Controlled: derived from the restricted pack, never committed.
Usage: measure_core_hr_rubric.py [--root DIR] [--check]
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core import knowledge_assets as ka  # noqa: E402
OUT = (ka.external_root() or ROOT) / "data" / "oracle_knowledge" / "core_hr_rubric.json"
DIMS = ["business_purpose", "prerequisites", "configuration", "process_sequence", "required_data", "business_rules", "responsible_roles",
        "security_restrictions", "supported_interfaces", "cross_module_dependencies", "exceptions", "negative_scenarios", "expected_outcomes"]


def measure(pack: dict) -> dict:
    topics = []
    for tid, t in pack["topics"].items():
        pk = t.get("process_knowledge") or {}
        covered = [d for d in DIMS if pk.get(d)]
        strong = [d for d in covered if len({i.get("source_url") for i in pk[d]}) >= 2]  # 2+ distinct chapters; one chapter is a thin cell
        topics.append({"topic": tid, "chapters_matched": t.get("matched_total", len(t.get("chapters", []))), "dimensions_covered": covered, "dimensions_strong": strong,
                       "dimensions_missing": [d for d in DIMS if d not in covered],
                       "status": "source_gap" if not t.get("chapters") else ("evidenced" if covered else "chapters_only")})
    cells = len(topics) * len(DIMS)
    done = sum(len(t["dimensions_covered"]) for t in topics)
    done_strong = sum(len(t["dimensions_strong"]) for t in topics)
    per_dim = {d: sum(1 for t in topics if d in t["dimensions_covered"]) for d in DIMS}
    return {"_meta": {"purpose": "coverage of the Core HR rubric (topics x dimensions); not correctness, not answer accuracy", "generated_by": "scripts/measure_core_hr_rubric.py",
                      "rubric_basis": "chapter structure of Oracle guides fawhr and faigh via the Core HR functional pack topics",
                      "contains": "counts and topic ids only, no Oracle text", "sme_review": "pending",
                      "limits": ["dimension applicability per topic is SME-pending, so the percentage understates coverage of applicable cells where a dimension does not apply",
                                 "chapter text in the local cache is capped, so a missing dimension may be a read limit, not an Oracle gap"]},
            "summary": {"topics": len(topics), "dimensions": len(DIMS), "cells": cells, "covered": done, "coverage_pct": round(100 * done / cells, 1),
                        "strong_covered": done_strong, "strong_coverage_pct": round(100 * done_strong / cells, 1),
                        "topics_with_all_chapters_missing": [t["topic"] for t in topics if t["status"] == "source_gap"],
                        "topics_evidenced": sum(1 for t in topics if t["status"] == "evidenced"), "per_dimension_topics_covered": per_dim},
            "topics": topics}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ka.external_root() or ROOT))
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    res = measure(json.loads((Path(a.root) / "data/oracle_knowledge/core_hr_functional.json").read_text(encoding="utf-8")))
    text = json.dumps(res, indent=1) + "\n"
    if a.check:
        return 0 if OUT.exists() and OUT.read_text(encoding="utf-8") == text else 1
    OUT.write_text(text, encoding="utf-8")
    s = res["summary"]
    print(f"topics={s['topics']} cells={s['cells']} covered={s['covered']} ({s['coverage_pct']}%) strong={s['strong_covered']} ({s['strong_coverage_pct']}%) evidenced_topics={s['topics_evidenced']} source_gap={s['topics_with_all_chapters_missing']}")
    print("per dimension:", s["per_dimension_topics_covered"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
