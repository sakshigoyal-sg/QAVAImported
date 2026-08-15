#!/usr/bin/env python3
"""
Test-Case KB Remediation — Phase 0 baseline snapshot.

Dumps current taxonomy coverage (core/taxonomy_coverage.py) plus per-module
file/test-case counts to docs/tc_remediation/baseline_{date}.json — a
point-in-time reference to compare against after any later remediation phase.
Read-only: touches nothing in knowledge_base/.

Usage:
    python3 scripts/build_tc_baseline.py
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from core.taxonomy_coverage import compute_coverage  # noqa: E402

TC_DIR = ROOT / "knowledge_base" / "test_generation"
OUT_DIR = ROOT / "docs" / "tc_remediation"


def module_counts() -> dict:
    files = Counter()
    test_cases = Counter()
    verified_by_human_files = 0
    total_files = 0
    for f in sorted(TC_DIR.glob("*.json")):
        try:
            data = json.loads(f.read_text())
        except Exception:
            continue
        total_files += 1
        module = (data.get("meta") or {}).get("module", "Unknown")
        files[module] += 1
        test_cases[module] += len(data.get("test_cases", []))
        if data.get("verified_by_human"):
            verified_by_human_files += 1
    return {
        "total_files": total_files,
        "total_test_cases": sum(test_cases.values()),
        "verified_by_human_files": verified_by_human_files,
        "by_module": {
            m: {"files": files[m], "test_cases": test_cases[m]}
            for m in sorted(files, key=lambda x: -test_cases[x])
        },
    }


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    today = date.today().isoformat()

    baseline = {
        "snapshot_date": today,
        "taxonomy_coverage": compute_coverage(),
        "module_counts": module_counts(),
    }

    out_path = OUT_DIR / f"baseline_{today}.json"
    out_path.write_text(json.dumps(baseline, indent=2, default=str))

    tc = baseline["taxonomy_coverage"]
    mc = baseline["module_counts"]
    print(f"Baseline snapshot written to {out_path}")
    print(f"  Total files          : {mc['total_files']}")
    print(f"  Total test cases     : {mc['total_test_cases']}")
    print(f"  verified_by_human=True files: {mc['verified_by_human_files']}")
    print(f"  Taxonomy coverage    : {tc['covered_l3']}/{tc['total_l3']} L3 ({tc['coverage_pct']}%)")
    print(f"  Modules              : {len(mc['by_module'])}")


if __name__ == "__main__":
    main()
