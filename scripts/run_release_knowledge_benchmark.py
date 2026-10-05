#!/usr/bin/env python3
"""
Release-knowledge grounding benchmark — step 9 of the knowledge-layer
implementation (analysis/portal_evaluation_framework.md's "Feature
understanding" and "Evidence" categories, narrowed to what's actually
measurable without a live LLM eval run).

SCOPE, STATED HONESTLY: this measures whether core/knowledge_service.py's
get_context() now surfaces the correct, exact Oracle feature record for a
real query — i.e. whether the Must-Have-Now ingestion/wiring work (steps
1-8) actually closed the grounding gap it was built to close. It does NOT
run or score LLM-generated test cases, impact narratives, or navigation
paths — that would need a live model call per sample, and this session's
own plan file (toasty-kindling-tower.md) already documents the configured
ANTHROPIC_API_KEY was over its usage cap as of this environment's last
check. Running a real generation-quality benchmark is future work, not
faked here with mocked model output.

This script is therefore a genuine, narrower benchmark — not the full
portal_evaluation_framework.md suite — and its result must not be read as
evidence toward or against the >80% claim that framework explicitly
reserves for a real, full run.

Usage:
    .venv/bin/python3 scripts/run_release_knowledge_benchmark.py
"""
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from dotenv import load_dotenv  # noqa: E402
load_dotenv(REPO_ROOT / ".env")

_EXTERNAL_REGISTER = Path(
    "/Users/shailesh.goyal/Downloads/New Oracle Prospects/Oracle 26C Automation/analysis/change_register.json"
)


def _stratified_sample(rows: list, per_bucket: int = 5) -> list:
    """Stratify by (ai_related, redwood, oracle_impact_classification) so the
    sample spans the register's real variety rather than whatever happens to
    sort first — same rationale as portal_evaluation_framework.md's golden-
    dataset recommendation. Deterministic (no randomness), so re-running
    this script gives the same sample and therefore a comparable score."""
    buckets: dict = {}
    for row in rows:
        key = (bool(row.get("ai_related")), bool(row.get("redwood")),
               row.get("oracle_impact_classification", ""))
        buckets.setdefault(key, []).append(row)
    sample = []
    for key in sorted(buckets.keys(), key=str):
        sample.extend(buckets[key][:per_bucket])
    return sample


def main() -> None:
    rows = json.loads(_EXTERNAL_REGISTER.read_text())
    sample = _stratified_sample(rows, per_bucket=5)
    print(f"Benchmark sample: {len(sample)} of {len(rows)} register rows "
          f"(stratified by ai_related x redwood x oracle_impact_classification)")

    from core.knowledge_service import get_context

    grounded_hits = 0
    kg_hits = 0
    results = []
    for row in sample:
        change_id = row["change_id"]
        ctx = get_context(
            feature="benchmark", module=row.get("module", ""),
            query=row.get("feature_name", ""), release="26D",
        )
        found_in_structured = any(f.get("change_id") == change_id for f in ctx.release_features)
        found_in_kg = any(change_id in str(e) for e in ctx.kg_related) if ctx.kg_related else False
        if found_in_structured:
            grounded_hits += 1
        if found_in_kg:
            kg_hits += 1
        results.append({
            "change_id": change_id, "feature_name": row.get("feature_name", ""),
            "module": row.get("module", ""), "found_in_structured_lookup": found_in_structured,
            "found_in_kg_traversal": found_in_kg,
        })

    n = len(sample)
    structured_rate = grounded_hits / n if n else 0.0
    kg_rate = kg_hits / n if n else 0.0

    print(f"\nStructured grounding rate (exact feature found via release_features): "
          f"{grounded_hits}/{n} = {structured_rate:.1%}")
    print(f"KG traversal rate (feature reachable via knowledge-graph module edge): "
          f"{kg_hits}/{n} = {kg_rate:.1%}")

    misses = [r for r in results if not r["found_in_structured_lookup"]]
    if misses:
        print(f"\n{len(misses)} structured-lookup misses (module-name mismatch cases):")
        for m in misses[:10]:
            print(f"  - {m['change_id']} ({m['module']}): {m['feature_name'][:70]}")

    out_path = REPO_ROOT / "evaluation" / "results" / "release_knowledge_grounding_benchmark.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({
        "scope": "structured-grounding only — see this script's own docstring for what is NOT measured",
        "sample_size": n, "structured_grounding_rate": structured_rate,
        "kg_traversal_rate": kg_rate, "results": results,
    }, indent=2))
    print(f"\nWritten to {out_path}")
    print("\nDO NOT read this as a >80% Oracle Fusion benchmark claim — "
          "see analysis/portal_evaluation_framework.md for what that would require.")


if __name__ == "__main__":
    main()
