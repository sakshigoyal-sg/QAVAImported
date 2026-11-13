"""
AI Evaluation Engine — platform service for scoring LLM output quality.

Integrates three evaluation approaches:
  1. Rule-based automated metrics (no LLM) — fast, deterministic, zero cost
  2. LLM-as-judge — optional, for high-stakes evaluation batches
  3. Human evaluation queue — SME ratings fed back into KB confidence scores

Every job completion calls evaluate() automatically. Scores flow into:
  - telemetry_events.quality_score
  - KB entry confidence (via update_from_eval)
  - Prompt version eval_score (used by PromptStore for A/B testing)

Usage:
    from core.evaluation import EvaluationEngine

    eng = EvaluationEngine()
    result = eng.evaluate("test_generation", output=test_data)
    print(result.overall)   # 0.0–1.0
    print(result.dimensions) # {"granularity": 0.85, "test_data": 0.72, ...}
    print(result.notes)      # ["Low granularity: avg 3.2 steps/TC (target: ≥6)"]
"""
import logging
import re
import time
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any

logger = logging.getLogger(__name__)


@dataclass
class EvaluationResult:
    # 0.0–1.0 composite score, or None when the output was NOT scored (no evaluator
    # exists for the job type, or the evaluator itself failed). None means
    # "unknown" — it is never stood in for by a made-up neutral number, so nothing
    # downstream (KB confidence, telemetry quality trends) can mistake it for a
    # real measurement.
    overall:    Optional[float]
    dimensions: Dict[str, float]         # per-dimension scores
    notes:      List[str]                # actionable feedback strings
    job_type:   str = ""
    elapsed_ms: int = 0
    method:     str = "rule_based"       # "rule_based" | "llm_judge" | "human" | "not_evaluated" | "failed"

    @property
    def scored(self) -> bool:
        return self.overall is not None


class EvaluationEngine:
    """
    Platform-wide evaluation service. Extensible via _evaluators registry.
    All evaluators must return EvaluationResult. Never raises — a failing
    evaluator, or a job type with no evaluator, returns an UNSCORED result
    (overall=None, method "failed" / "not_evaluated") with an explanatory note.
    """

    def evaluate(self, job_type: str, output: Any,
                 reference: Optional[Any] = None) -> EvaluationResult:
        """
        Main entry point. Dispatches to the appropriate evaluator by job_type.
        Unknown job types come back unscored (overall=None), never with an invented score.
        """
        start = time.time()
        try:
            evaluator = _EVALUATORS.get(job_type, _default_evaluator)
            result = evaluator(output, reference)
            result.job_type = job_type
            result.elapsed_ms = int((time.time() - start) * 1000)
            return result
        except Exception as e:
            logger.warning("EvaluationEngine.evaluate failed for %s: %s", job_type, e)
            # Not scored (None), not a fabricated mid-scale 0.5: a failed evaluation
            # must not be written into KB confidence or telemetry as if it were a result.
            return EvaluationResult(
                overall=None,
                dimensions={},
                notes=["Evaluation failed — see the server log; this output was not scored."],
                job_type=job_type,
                method="failed",
            )

    def update_kb_confidence(self, kb_entry_id: str, eval_result: EvaluationResult) -> None:
        """Update a KB entry's confidence score based on evaluation result.
        Does nothing for an unscored result (no evaluator / evaluator failed)."""
        if eval_result.overall is None:
            logger.debug("Not updating KB confidence for %s: output was not scored", kb_entry_id)
            return
        try:
            from core.knowledge_base import KnowledgeBase
            kb = KnowledgeBase()
            kb.update_confidence(kb_entry_id, round(eval_result.overall, 3))
        except Exception as e:
            logger.debug("Could not update KB confidence: %s", e)

    def record_to_telemetry(self, job_type: str, eval_result: EvaluationResult,
                            user_id: int = 0, project_id: str = "") -> None:
        """Push quality score to telemetry for trend tracking."""
        try:
            from core.telemetry import Telemetry
            Telemetry().record_job_complete(
                job_type=job_type,
                module="", provider="", model="",
                duration_ms=eval_result.elapsed_ms,
                input_tokens=0, output_tokens=0,
                quality_score=eval_result.overall,
                user_id=user_id, project_id=project_id,
            )
        except Exception as e:
            logger.debug("Telemetry record failed: %s", e)


# ── Evaluators ─────────────────────────────────────────────────────────────────

def _evaluate_test_generation(output: dict, reference: Optional[dict]) -> EvaluationResult:
    """
    Rule-based test generation quality evaluator.
    Elevated from agent/quality_evaluator.py — now a platform service.
    Dimensions: granularity (30%), test_data (25%), coverage_balance (25%), oracle_specificity (20%)
    """
    test_cases = []
    if isinstance(output, dict):
        test_cases = (output.get("test_cases") or
                      output.get("test_data", {}).get("test_cases", []))
    if not test_cases:
        return EvaluationResult(
            overall=0.0, dimensions={}, notes=["No test cases found in output"]
        )

    # 1. Granularity (avg steps per TC)
    step_counts = [len(tc.get("steps", [])) for tc in test_cases if isinstance(tc, dict)]
    avg_steps = sum(step_counts) / len(step_counts) if step_counts else 0
    granularity = min(1.0, avg_steps / 6.0)

    # 2. Test Data Completeness
    placeholder_re = re.compile(r'\btest\d+\b|\bsample\b|\[.*?\]|<.*?>', re.IGNORECASE)
    oracle_data_re = re.compile(
        r'PO-\d+|SUPP-\d+|EMP-\d+|INV-\d+|GL-\d+|BU-\d+|\b\d{4,}\b', re.IGNORECASE
    )
    td_scores = []
    for tc in test_cases:
        if not isinstance(tc, dict):
            continue
        td = str(tc.get("test_data", "") or tc.get("test_data_raw", "") or "")
        has_placeholder = bool(placeholder_re.search(td))
        has_oracle_data = bool(oracle_data_re.search(td))
        td_scores.append(0.8 if has_oracle_data else (0.3 if has_placeholder else 0.5))
    test_data = sum(td_scores) / len(td_scores) if td_scores else 0.5

    # 3. Coverage Balance (target: 40% Pos, 30% Neg, 20% Bound, 10% Sec)
    type_counts: Dict[str, int] = {}
    for tc in test_cases:
        tt = str(tc.get("test_type", "")).lower()
        bucket = ("positive" if "positive" in tt or "happy" in tt else
                  "negative" if "negative" in tt or "error" in tt else
                  "boundary" if "boundary" in tt or "edge" in tt else
                  "security" if "security" in tt else "other")
        type_counts[bucket] = type_counts.get(bucket, 0) + 1

    total = len(test_cases) or 1
    targets = {"positive": 0.40, "negative": 0.30, "boundary": 0.20, "security": 0.10}
    balance_score = 0.0
    for bucket, target in targets.items():
        actual = type_counts.get(bucket, 0) / total
        deviation = abs(actual - target)
        balance_score += max(0, 0.25 * (1 - deviation / 0.20))
    coverage_balance = min(1.0, balance_score)

    # 4. Oracle UI Specificity
    oracle_terms = re.compile(
        r'navigator|springboard|worklist|setup and maintenance|otbi|fbdi|oic|'
        r'redwood|fscm|hcm|financials|procurement|manage\s+\w+', re.IGNORECASE
    )
    nav_path_re = re.compile(r'navigator\s*>', re.IGNORECASE)
    steps_all = " ".join(
        str(s.get("action", "")) + " " + str(s.get("navigation_path", ""))
        for tc in test_cases if isinstance(tc, dict)
        for s in tc.get("steps", []) if isinstance(s, dict)
    )
    oracle_hits = len(oracle_terms.findall(steps_all))
    total_steps = sum(len(tc.get("steps", [])) for tc in test_cases if isinstance(tc, dict))
    has_nav = bool(nav_path_re.search(steps_all))
    oracle_specificity = min(1.0, (oracle_hits / max(total_steps, 1)) * 1.5)
    if has_nav:
        oracle_specificity = min(1.0, oracle_specificity + 0.1)

    overall = (
        0.30 * granularity +
        0.25 * test_data +
        0.25 * coverage_balance +
        0.20 * oracle_specificity
    )

    notes = []
    if avg_steps < 4:
        notes.append(f"Low granularity: avg {avg_steps:.1f} steps/TC (target: ≥6)")
    if test_data < 0.5:
        notes.append("Many test cases use placeholder test data (e.g. 'test123') — add realistic Oracle IDs")
    if coverage_balance < 0.6:
        deficit = [b for b, t in targets.items() if type_counts.get(b, 0) / total < t * 0.5]
        if deficit:
            notes.append(f"Missing test types: {', '.join(deficit)}")
    if oracle_specificity < 0.4:
        notes.append("Low Oracle UI specificity — add Navigator paths and Oracle-specific terminology")

    return EvaluationResult(
        overall=round(overall, 3),
        dimensions={
            "granularity":         round(granularity, 3),
            "test_data":           round(test_data, 3),
            "coverage_balance":    round(coverage_balance, 3),
            "oracle_specificity":  round(oracle_specificity, 3),
        },
        notes=notes,
    )


def _evaluate_impact_analysis(output: dict, reference: Optional[dict]) -> EvaluationResult:
    """Rule-based impact analysis quality evaluation."""
    if not isinstance(output, dict):
        return EvaluationResult(overall=0.0, dimensions={}, notes=["Invalid output"])

    impacted = output.get("impacted_modules", [])
    gaps     = output.get("coverage_gaps", [])
    actions  = output.get("recommended_actions", [])
    ai_caps  = output.get("ai_capabilities", [])
    regress  = output.get("regression_test_areas", [])

    # Coverage: how many of 51 modules are addressed (Covered or Not In Scope)
    total_gaps = len([g for g in gaps if g.get("status") == "Not Analyzed"])
    coverage = max(0.0, 1.0 - total_gaps / 51)

    # Severity distribution: not all same
    severities = [m.get("severity", "") for m in impacted]
    severity_variety = len(set(severities)) / 3.0 if severities else 0.5

    # Actions completeness
    high_modules = len([m for m in impacted if m.get("severity") == "High"])
    action_ratio = min(1.0, len(actions) / max(high_modules, 1))

    # Citation quality
    cited = sum(1 for m in impacted if m.get("source_citation", ""))
    citation_score = cited / len(impacted) if impacted else 0.5

    # AI agent detection
    ai_score = min(1.0, len(ai_caps) / 3.0)  # expect ≥3 agents for major release

    overall = (
        0.30 * coverage +
        0.20 * severity_variety +
        0.20 * action_ratio +
        0.15 * citation_score +
        0.15 * ai_score
    )

    notes = []
    if total_gaps > 20:
        notes.append(f"{total_gaps} modules not analyzed — consider running a broader release PDF")
    if len(set(severities)) == 1 and severities:
        notes.append(f"All modules rated '{severities[0]}' — severity calibration may be off")
    if not ai_caps:
        notes.append("No AI agents detected — check if release includes AI capabilities section")
    if len(actions) < high_modules:
        notes.append(f"{high_modules} High severity modules but only {len(actions)} actions — add more recommendations")

    return EvaluationResult(
        overall=round(overall, 3),
        dimensions={
            "module_coverage":      round(coverage, 3),
            "severity_variety":     round(severity_variety, 3),
            "action_completeness":  round(action_ratio, 3),
            "citation_quality":     round(citation_score, 3),
            "ai_agent_detection":   round(ai_score, 3),
        },
        notes=notes,
    )


def _default_evaluator(output: Any, reference: Optional[Any]) -> EvaluationResult:
    """Fallback for job types with no evaluator. Returns NO score: this used to
    return a flat 0.70, which then flowed into KB confidence and the telemetry
    quality averages looking like a measured result."""
    return EvaluationResult(
        overall=None,
        dimensions={},
        notes=["No evaluator exists for this job type — the output was not scored."],
        method="not_evaluated",
    )


_EVALUATORS = {
    "test_generation":  _evaluate_test_generation,
    "impact_analysis":  _evaluate_impact_analysis,
    "video_analysis":   _default_evaluator,
    "fdd":              _default_evaluator,
}
