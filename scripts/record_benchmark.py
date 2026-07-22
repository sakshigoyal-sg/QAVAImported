"""
Production Readiness plan, Step 4 — minimal benchmark tracking.

Right-sized version of the "benchmark document suite" idea: rather than
authoring 7 categories of synthetic FDDs up front (real content-authoring
cost the original proposal didn't price in), this records real metrics from
real jobs against the documents we actually have data for, and grows
opportunistically. Every future pipeline change gets compared against this
history instead of eyeballing one job's numbers in isolation.

Usage:
    python3 scripts/record_benchmark.py <job_id> --category small-thin
                                         [--document "name.docx"] [--notes "..."]

Reads job_history (stats_json, output paths) + telemetry_events (real token
counts, scoped to the job's own run window) directly from data/portal.db,
and appends one record to evaluation/benchmarks/results.jsonl (git-tracked,
NOT gitignored — unlike evaluation/results/, which holds per-run raw output).
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

DB_PATH = BASE / "data" / "portal.db"
BENCHMARKS_PATH = BASE / "evaluation" / "benchmarks" / "results.jsonl"

_CATEGORY_CHOICES = ("small-thin", "rich-large", "sparse-synthetic", "config-heavy", "other")


def _conn():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def build_record(job_id: str, category: str, document: str = "", notes: str = "") -> dict:
    conn = _conn()
    row = conn.execute("SELECT * FROM job_history WHERE job_id = ?", (job_id,)).fetchone()
    if not row:
        raise SystemExit(f"job_id {job_id} not found in job_history")

    stats = json.loads(row["stats_json"] or "{}")
    params = json.loads(row["params_json"] or "{}")
    created_at = row["created_at"]
    completed_at = row["completed_at"] or created_at

    # Real per-call token telemetry, scoped to this job's actual run window
    # (created_at -> completed_at), not a fixed lookback window — accurate
    # regardless of how long ago the job ran.
    tok_rows = conn.execute(
        """SELECT job_type, provider, COUNT(*) as calls,
                  SUM(input_tokens) as in_tok, SUM(output_tokens) as out_tok
           FROM telemetry_events
           WHERE created_at BETWEEN ? AND ?
           GROUP BY job_type, provider""",
        (created_at - 5, completed_at + 5),
    ).fetchall()
    telemetry = [dict(r) for r in tok_rows]
    total_calls = sum(r["calls"] for r in telemetry)
    total_input = sum(r["in_tok"] or 0 for r in telemetry)
    total_output = sum(r["out_tok"] or 0 for r in telemetry)
    conn.close()

    test_cases_total = stats.get("test_cases_count", 0)
    chunks_attempted = stats.get("chunks_attempted", 0)
    chunks_failed = stats.get("chunks_failed", 0)
    kb_sourced = stats.get("kb_sourced_count", 0)

    # optional_standard_coverage isn't in stats_json directly — pull it from
    # the JSON output file if present (added in Step 1).
    optional_count = None
    core_count = None
    if row["output_json_path"]:
        try:
            out = json.loads(Path(row["output_json_path"]).read_text())
            optional_count = len(out.get("optional_standard_coverage", []))
            core_count = len(out.get("test_cases", [])) - optional_count
        except Exception:
            pass

    record = {
        "job_id": job_id,
        "document": document or params.get("original_filename", ""),
        "category": category,
        "module": stats.get("detected_module", params.get("module", "")),
        "created_at": created_at,
        "completed_at": completed_at,
        "elapsed_seconds": round(completed_at - created_at, 1),
        "status": row["status"],
        "degraded": bool(chunks_attempted and chunks_failed == chunks_attempted),
        "chunks_attempted": chunks_attempted,
        "chunks_failed": chunks_failed,
        "requirements_covered": stats.get("requirements_covered", 0),
        "test_cases_total": test_cases_total,
        "core_test_cases": core_count,
        "optional_standard_coverage": optional_count if optional_count is not None else kb_sourced,
        "tokens": {
            "calls": total_calls,
            "input": total_input,
            "output": total_output,
            "by_provider": telemetry,
        },
        "notes": notes,
    }
    return record


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("job_id")
    ap.add_argument("--category", choices=_CATEGORY_CHOICES, required=True)
    ap.add_argument("--document", default="")
    ap.add_argument("--notes", default="")
    args = ap.parse_args()

    record = build_record(args.job_id, args.category, args.document, args.notes)

    BENCHMARKS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(BENCHMARKS_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")

    print(json.dumps(record, indent=2))
    print(f"\nAppended to {BENCHMARKS_PATH}")


if __name__ == "__main__":
    main()
