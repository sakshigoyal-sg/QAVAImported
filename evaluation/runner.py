"""
Evaluation Runner — batch evaluates AI outputs against reference examples.

Loads test cases from evaluation/fixtures/*.json, runs each metric,
writes results to evaluation/results/<timestamp>.json.

CLI: python3 scripts/run_benchmark.py  (see that file for options)

Metrics run per sample:
  - BERTScore (or token F1 fallback)
  - Hallucination score
  - Token cost estimate

Aggregates: mean F1, mean hallucination score, total estimated cost.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .metrics.correctness import bertscore, hallucination_score, token_cost

logger = logging.getLogger(__name__)

FIXTURES_DIR = Path(__file__).parent / "fixtures"
RESULTS_DIR  = Path(__file__).parent / "results"


# ── Sample schema ──────────────────────────────────────────────────────────────
# Each fixture JSON file:
# {
#   "id":        "tc_001",
#   "type":      "test_generation" | "impact_analysis",
#   "provider":  "anthropic",
#   "model":     "claude-opus-4-6",
#   "tokens":    3800,
#   "reference": "<gold standard output text>",
#   "hypothesis": "<actual AI output text>",
#   "output_dict": {<structured AI output for hallucination check>}
# }


class EvaluationRunner:

    def __init__(self, fixtures_dir: Path = FIXTURES_DIR) -> None:
        self.fixtures_dir = fixtures_dir
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    def load_fixtures(self) -> list[dict]:
        """Load all fixture JSON files from fixtures_dir."""
        if not self.fixtures_dir.exists():
            logger.warning("[Runner] No fixtures dir at %s — nothing to evaluate", self.fixtures_dir)
            return []
        fixtures = []
        for f in sorted(self.fixtures_dir.glob("*.json")):
            try:
                fixtures.append(json.loads(f.read_text()))
            except Exception as exc:
                logger.warning("[Runner] Skip %s: %s", f.name, exc)
        return fixtures

    def evaluate_sample(self, sample: dict) -> dict:
        """Run all metrics on a single sample."""
        reference  = sample.get("reference", "")
        hypothesis = sample.get("hypothesis", "")
        provider   = sample.get("provider", "anthropic")
        tokens     = sample.get("tokens", 0)
        out_dict   = sample.get("output_dict", {})
        ctx        = sample.get("type", "")

        bs   = bertscore(reference, hypothesis)
        hall = hallucination_score(out_dict or hypothesis, context=ctx)
        cost = token_cost(provider, tokens)

        return {
            "id":               sample.get("id", "?"),
            "type":             ctx,
            "bertscore":        bs,
            "hallucination":    hall,
            "cost":             cost,
        }

    def run(self, fixture_ids: "list[str] | None" = None) -> dict:
        """
        Run evaluation on all (or selected) fixtures.

        Args:
            fixture_ids: If provided, only evaluate these IDs

        Returns:
            Full results dict with per-sample + aggregate metrics
        """
        fixtures = self.load_fixtures()
        if fixture_ids:
            fixtures = [f for f in fixtures if f.get("id") in fixture_ids]

        if not fixtures:
            return {"samples": [], "aggregate": {}, "warning": "No fixtures found"}

        t0 = time.time()
        samples: list[dict] = []
        for sample in fixtures:
            try:
                result = self.evaluate_sample(sample)
                samples.append(result)
                logger.info("[Runner] %s — F1=%.3f hall=%.3f cost=$%.5f",
                            result["id"],
                            result["bertscore"]["f1"],
                            result["hallucination"]["score"],
                            result["cost"]["cost_usd"])
            except Exception as exc:
                logger.error("[Runner] Sample %s failed: %s", sample.get("id"), exc)
                samples.append({"id": sample.get("id"), "error": str(exc)})

        good = [s for s in samples if "bertscore" in s]
        aggregate: dict[str, Any] = {}
        if good:
            aggregate["mean_bertscore_f1"]    = round(sum(s["bertscore"]["f1"] for s in good) / len(good), 4)
            aggregate["mean_hallucination"]   = round(sum(s["hallucination"]["score"] for s in good) / len(good), 4)
            aggregate["total_cost_usd"]       = round(sum(s["cost"]["cost_usd"] for s in good), 6)
            aggregate["samples_evaluated"]    = len(good)
            aggregate["samples_errored"]      = len(samples) - len(good)
            aggregate["elapsed_s"]            = round(time.time() - t0, 2)

        result_doc = {
            "run_at":    datetime.now(timezone.utc).isoformat(),
            "aggregate": aggregate,
            "samples":   samples,
        }

        # Persist results
        ts   = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        fout = RESULTS_DIR / f"eval_{ts}.json"
        fout.write_text(json.dumps(result_doc, indent=2, default=str))
        logger.info("[Runner] Results saved to %s", fout)

        return result_doc
