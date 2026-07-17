"""
Bulk L3 taxonomy gap closer — generates baseline test cases for every
uncovered L3 leaf across all pillars and saves them DIRECTLY to the live KB
(bypassing the SME review queue), per explicit user instruction for this run.

Usage:
    .venv/bin/python3 scripts/bulk_close_l3_gaps.py [--target-pct 90] [--provider gemini]

Progress is logged to stdout and to data/bulk_l3_gap_state.json (resumable —
already-covered L3s are skipped on every run, so killing and re-running is safe).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env")

import os
import logging
logging.basicConfig(level=logging.WARNING, format="%(asctime)s [%(levelname)s] %(name)s — %(message)s")
logger = logging.getLogger("bulk_l3_gap_closer")

from core.taxonomy_coverage import compute_coverage, uncovered_l3_for_pillar, _load_taxonomy
from core.l3_gap_closer import close_l3_gaps
from core.knowledge_base import KnowledgeBase

STATE_PATH = ROOT / "data" / "bulk_l3_gap_state.json"
BATCH_SIZE = 15  # gaps closed per close_l3_gaps() call, per pillar pass


def _load_state() -> dict:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text())
        except Exception:
            pass
    return {"total_generated": 0, "total_failed": 0, "pillars_done": []}


def _save_state(state: dict) -> None:
    STATE_PATH.write_text(json.dumps(state, indent=2))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target-pct", type=float, default=90.0)
    ap.add_argument("--provider", default="gemini")
    ap.add_argument("--model", default="gemini-2.5-flash")
    ap.add_argument("--max-cases", type=int, default=10000)
    args = ap.parse_args()

    api_key_env = {"gemini": "GOOGLE_API_KEY", "groq": "GROQ_API_KEY",
                   "anthropic": "ANTHROPIC_API_KEY", "openrouter": "OPENROUTER_API_KEY",
                   "togetherai": "TOGETHER_API_KEY", "cerebras": "CEREBRAS_API_KEY"}.get(args.provider, "")
    api_key = os.getenv(api_key_env, "").strip()
    if not api_key:
        print(f"No API key found for provider {args.provider} (env {api_key_env})")
        sys.exit(1)

    kb = KnowledgeBase()
    state = _load_state()
    taxonomy = _load_taxonomy()
    pillars = list(taxonomy.keys())

    generated_total = state["total_generated"]
    start = time.time()

    cov = compute_coverage()
    print(f"[start] L3 coverage: {cov['covered_l3']}/{cov['total_l3']} ({cov['coverage_pct']}%) — target {args.target_pct}%")

    consecutive_empty_batches = 0
    MAX_CONSECUTIVE_EMPTY = 5

    while True:
        cov = compute_coverage()
        if cov["coverage_pct"] >= args.target_pct:
            print(f"[done] Reached {cov['coverage_pct']}% >= target {args.target_pct}%")
            break
        if generated_total >= args.max_cases:
            print(f"[stop] Hit --max-cases cap ({args.max_cases})")
            break

        # Find the pillar with the most remaining gaps (biggest lever first)
        gap_counts = [(p, len(uncovered_l3_for_pillar(p))) for p in pillars]
        gap_counts = [(p, n) for p, n in gap_counts if n > 0]
        if not gap_counts:
            print("[done] No uncovered L3 leaves remain anywhere.")
            break
        gap_counts.sort(key=lambda x: -x[1])
        l0, remaining = gap_counts[0]

        batch_n = min(BATCH_SIZE, remaining)
        t0 = time.time()
        try:
            requirements, test_data = close_l3_gaps(l0, batch_n, args.provider, api_key, args.model)
        except Exception as e:
            logger.warning("close_l3_gaps failed for %s: %s", l0, e)
            state["total_failed"] += batch_n
            _save_state(state)
            consecutive_empty_batches += 1
            if consecutive_empty_batches >= MAX_CONSECUTIVE_EMPTY:
                print(f"[abort] {consecutive_empty_batches} consecutive fully-failed batches "
                      f"(likely provider outage/quota) — stopping instead of burning quota.")
                break
            time.sleep(15)
            continue

        tcs = test_data.get("test_cases", [])
        n_ok = len(tcs)
        n_fail = batch_n - n_ok
        elapsed = time.time() - t0

        if n_ok == 0:
            consecutive_empty_batches += 1
            if consecutive_empty_batches >= MAX_CONSECUTIVE_EMPTY:
                print(f"[abort] {consecutive_empty_batches} consecutive fully-failed batches "
                      f"(likely provider outage/quota) — stopping instead of burning quota.")
                state["total_failed"] += n_fail
                _save_state(state)
                break
        else:
            consecutive_empty_batches = 0

        if n_ok:
            params = {"module": l0, "oracle_release": "AUTO", "doc_type": "l3_gap_closure",
                       "filename": f"{l0} — Bulk Coverage Gap Closure"}
            kb_id = kb.save_test_generation(requirements, test_data, params,
                                             test_data.get("generation_stats", {}), auto_verified=True)
            generated_total += n_ok
            state["total_generated"] = generated_total
        state["total_failed"] += n_fail
        _save_state(state)

        cov = compute_coverage()
        print(f"[{l0}] +{n_ok}/{batch_n} in {elapsed:.1f}s (total generated={generated_total}) "
              f"— L3 coverage now {cov['covered_l3']}/{cov['total_l3']} ({cov['coverage_pct']}%)")

    elapsed_total = time.time() - start
    cov = compute_coverage()
    print(f"\n[summary] Generated {generated_total} test cases in {elapsed_total/60:.1f} min. "
          f"Final coverage: L0 {cov['covered_l0']}/{cov['total_l0']}, L1 {cov['covered_l1']}/{cov['total_l1']}, "
          f"L2 {cov['covered_l2']}/{cov['total_l2']}, L3 {cov['covered_l3']}/{cov['total_l3']} ({cov['coverage_pct']}%)")


if __name__ == "__main__":
    main()
