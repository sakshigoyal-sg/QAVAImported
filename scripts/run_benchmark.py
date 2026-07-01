#!/usr/bin/env python3
"""
Benchmark CLI — run the evaluation framework from the command line.

Usage:
    python3 scripts/run_benchmark.py
    python3 scripts/run_benchmark.py --ids tc_001 tc_002
    python3 scripts/run_benchmark.py --fixtures path/to/fixtures/
    python3 scripts/run_benchmark.py --json   # output JSON only (for CI)

Exit codes:
    0  — all samples evaluated, mean F1 >= 0.5
    1  — some errors or mean F1 < 0.5
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Ensure project root is on PYTHONPATH
sys.path.insert(0, str(Path(__file__).parent.parent))

from evaluation.runner import EvaluationRunner


def main() -> int:
    ap = argparse.ArgumentParser(description="Oracle AI Evaluation Benchmark")
    ap.add_argument("--ids",      nargs="*", help="Fixture IDs to evaluate (default: all)")
    ap.add_argument("--fixtures", help="Path to fixtures directory")
    ap.add_argument("--json",     action="store_true", help="Output JSON only")
    args = ap.parse_args()

    fixtures_dir = Path(args.fixtures) if args.fixtures else None
    runner = EvaluationRunner(**({"fixtures_dir": fixtures_dir} if fixtures_dir else {}))
    results = runner.run(fixture_ids=args.ids or None)

    if args.json:
        print(json.dumps(results, indent=2, default=str))
        return 0

    agg = results.get("aggregate", {})
    if not agg:
        print("⚠  No fixtures found — add JSON files to evaluation/fixtures/")
        return 1

    print("\n" + "═" * 55)
    print("  Oracle AI Evaluation Results")
    print("═" * 55)
    print(f"  Samples evaluated : {agg.get('samples_evaluated', 0)}")
    print(f"  Samples errored   : {agg.get('samples_errored', 0)}")
    print(f"  Mean BERTScore F1 : {agg.get('mean_bertscore_f1', 0):.4f}")
    print(f"  Mean Hallucination: {agg.get('mean_hallucination', 0):.4f}  (1.0=clean)")
    print(f"  Total Cost (est.) : ${agg.get('total_cost_usd', 0):.5f}")
    print(f"  Elapsed           : {agg.get('elapsed_s', 0):.2f}s")
    print("═" * 55)

    mean_f1 = agg.get("mean_bertscore_f1", 0)
    if mean_f1 >= 0.5:
        print(f"  ✅ PASS  (F1 {mean_f1:.4f} ≥ 0.5)\n")
        return 0
    else:
        print(f"  ❌ FAIL  (F1 {mean_f1:.4f} < 0.5)\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
