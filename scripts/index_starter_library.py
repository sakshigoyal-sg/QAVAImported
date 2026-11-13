"""
Production Readiness plan, Step 3 — one-time indexer for the static
knowledge_base/test_steps/{module}.json starter library.

Historically these files were only ever read by app.py's separate "KB-first"
bulk-load block, which wholesale-merged every entry into a job's output with
no per-FR relevance or context-compatibility check (fixed partially by a
keyword filter in Step 1, but still architecturally a second, parallel
pipeline). Indexing them into kb_tc_index instead makes them discoverable
through the SAME embedding-based, context-aware match engine
(core/knowledge_base.py::find_matches_for_requirements) every real generated/
approved KB entry already goes through — per-FR semantic matching, with
REUSE_AS_IS/ADAPT_TO_IMPLEMENTATION/OPTIONAL_STANDARD_FUSION/NO_KB_MATCH
decided per match, not a blanket per-module dump.

These entries carry no business_context_value (never validated against a
real customer document) — the match engine already treats missing context
as context-unknown and never blindly REUSE_AS_IS in that case, which is
exactly the honest behavior this content needs.

Idempotent: re-running clears prior starter-library rows first (identified
by source_filename prefix "starter_library:") before re-inserting.

Usage: python3 scripts/index_starter_library.py
"""
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from core.database import index_test_cases_sync, _kb_sync_conn  # noqa: E402

STEPS_DIR = BASE / "knowledge_base" / "test_steps"

_TYPE_MAP = {
    "positive": "Positive", "negative": "Negative", "boundary": "Boundary",
    "security": "Security", "integration": "Integration",
    "reconciliation": "Reconciliation", "resilience": "Resilience",
}


def _normalize_test_type(scenario_type: str) -> str:
    return _TYPE_MAP.get((scenario_type or "").lower(), "Positive")


def _build_test_cases(data: dict) -> list:
    test_cases = []
    for tc_name, info in data.items():
        if not isinstance(info, dict):
            continue
        steps_raw = info.get("steps", [])
        if isinstance(steps_raw, list):
            steps_out = [
                {"step_no": s.get("step_no", i + 1), "action": s.get("action", ""),
                 "expected_result": s.get("expected_result", "")}
                if isinstance(s, dict) else {"step_no": i + 1, "action": str(s), "expected_result": ""}
                for i, s in enumerate(steps_raw)
            ]
        else:
            steps_out = [{"step_no": 1, "action": str(steps_raw), "expected_result": ""}]

        preconds = info.get("preconditions", [])
        precond_str = "; ".join(preconds) if isinstance(preconds, list) else str(preconds)

        test_data_raw = info.get("test_data", {})
        test_data_str = (
            "\n".join(f"{k}: {v}" for k, v in test_data_raw.items() if v)
            if isinstance(test_data_raw, dict) else str(test_data_raw)
        )

        test_cases.append({
            "tc_name": tc_name,
            "steps": steps_out,
            "preconditions": precond_str,
            "expected_result": info.get("expected_final_outcome", ""),
            "test_data_raw": test_data_str,
            "test_type": _normalize_test_type(info.get("scenario_type", "")),
            "priority": "Medium",
        })
    return test_cases


def main():
    conn = _kb_sync_conn()
    conn.execute("DELETE FROM kb_tc_index WHERE source_filename LIKE 'starter_library:%'")
    conn.commit()
    conn.close()

    total_indexed = 0
    total_entries = 0
    for f in sorted(STEPS_DIR.glob("*.json")):
        module = f.stem.replace("_", " ")
        try:
            data = json.loads(f.read_text())
        except Exception as e:
            print(f"SKIP {f.name}: {e}")
            continue
        if not data:
            continue

        test_cases = _build_test_cases(data)
        release = ""
        first_entry = next(iter(data.values()), {})
        if isinstance(first_entry, dict):
            release = first_entry.get("release", "")

        # G1-1 Step 1: this is InfoBeans' own curated starter-library content
        # (not derived from any customer document — see module docstring),
        # so it is explicitly stamped infobeans/resolved rather than left to
        # index_test_cases_sync's fail-closed "quarantined" default, which
        # exists to protect CUSTOMER-derived legacy content with unknown
        # provenance, not known-safe seeded reference material.
        count = index_test_cases_sync(
            kb_entry_id=f"starter_library_{f.stem}",
            module=module,
            release=release,
            process_name=module,
            test_cases=test_cases,
            source_filename=f"starter_library:{f.name}",
            scope_level="infobeans",
            provenance_status="resolved",
        )
        total_indexed += count
        total_entries += len(test_cases)
        print(f"{f.name}: indexed {count}/{len(test_cases)}")

    print(f"\nTotal indexed: {total_indexed}/{total_entries}")


if __name__ == "__main__":
    main()
