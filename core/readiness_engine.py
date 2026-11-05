"""
Release Readiness Score Engine

Aggregates 5 dimensions into a 0–100 score that tells a project team
how ready they are to receive an Oracle Cloud release upgrade.

Dimension weights:
  1. Module Coverage       20% — what % of impacted modules have test cases in the KG
  2. Severity Exposure     25% — inverse of the high/critical module ratio
  3. Opt-In Completion     20% — opt-ins recorded as enabled vs total (needs a recorded status)
  4. Test Coverage Depth   20% — avg TC count per impacted module (from KG)
  5. AI Agent Readiness    15% — % of new AI agents with a recorded governance status

Uses: KnowledgeGraph (for dimensions 1 and 4)
No LLM calls — fully deterministic.

A dimension that cannot be measured from the data given is reported as NOT ASSESSED
and left out of the composite (the remaining weights are re-normalised), with the
share of the model that was actually assessed stated. It used to substitute a
made-up score (50, 70 or 80) for missing data, and to score opt-in completion and AI
governance from fields the impact analysis never writes (an opt-in item has no
``status``; an agent's ``description`` is not a governance note), so those two always
read 100%. An empty request therefore scored "66/100, Grade C, Medium risk".
"""
import logging
from dataclasses import dataclass, field
from typing import List, Optional, Dict

logger = logging.getLogger(__name__)

_DONE_STATUSES = ("complete", "completed", "enabled", "done", "adopted")


@dataclass
class ReadinessDimension:
    name:        str
    score:       float       # 0–100 (meaningful only when assessed)
    weight:      float       # 0.0–1.0
    detail:      str         # human-readable explanation
    action:      Optional[str] = None   # what to do to improve this dimension
    assessed:    bool = True            # False: could not be measured from the data given


@dataclass
class ReadinessReport:
    overall:     Optional[int]                  # 0–100 composite; None when nothing could be assessed
    grade:       str                            # A/B/C/D/F, or N/A
    dimensions:  List[ReadinessDimension]       = field(default_factory=list)
    risk_level:  str                            = "Unknown"   # Low / Medium / High / Critical / Unknown
    summary:     str                            = ""
    top_gaps:    List[str]                      = field(default_factory=list)
    release:     str                            = ""
    assessed_weight: float                      = 0.0         # share of the model's weight that was measured

    def to_dict(self) -> dict:
        return {
            "overall":    self.overall,
            "grade":      self.grade,
            "risk_level": self.risk_level,
            "summary":    self.summary,
            "release":    self.release,
            "top_gaps":   self.top_gaps,
            "assessed_weight": round(self.assessed_weight, 2),
            "dimensions": [
                {
                    "name":   d.name,
                    "score":  round(d.score, 1) if d.assessed else None,
                    "weight": d.weight,
                    "detail": d.detail,
                    "action": d.action,
                    "assessed": d.assessed,
                }
                for d in self.dimensions
            ],
        }


def _not_assessed(name: str, weight: float, why: str, action: Optional[str] = None) -> ReadinessDimension:
    return ReadinessDimension(name, 0.0, weight, f"Not assessed: {why}", action, assessed=False)


def _module_name(item) -> str:
    """The impact analysis names a module ``module_name``; older callers used ``module``."""
    if not isinstance(item, dict):
        return ""
    return str(item.get("module_name") or item.get("module") or "").strip()


def compute_readiness_score(
    impact_result: dict,
    project_id: str = "",
    release: str = "",
    kg=None,
) -> ReadinessReport:
    """
    Main entry point. Pass the parsed impact analysis output dict.
    Returns a ReadinessReport with overall score and per-dimension breakdown.

    ``kg`` is the knowledge graph to read test coverage from. A request-scoped caller passes
    a graph limited to the projects the user may see (app.py's ``_kg_for_user``); the default
    is the full graph, which only trusted internal callers should use.
    """
    impact_result = impact_result if isinstance(impact_result, dict) else {}
    if kg is None:
        try:
            from core.knowledge_graph import KnowledgeGraph
            kg = KnowledgeGraph()
        except Exception as e:
            logger.warning("KG unavailable for readiness: %s", e)
            kg = None

    release = release or impact_result.get("release_version", "")
    impacted  = [m for m in (impact_result.get("impacted_modules") or []) if isinstance(m, dict)]
    opt_ins   = [o for o in (impact_result.get("opt_in_tracker") or []) if isinstance(o, dict)]
    ai_caps   = impact_result.get("ai_capabilities") or []

    coverage_data: Dict[str, int] = {}
    if kg is not None and impacted:
        try:
            coverage_data = {str(m["name"]).lower(): m["tc_count"] for m in kg.get_module_coverage(project_id)}
        except Exception as e:
            logger.warning("KG module coverage unavailable for readiness: %s", e)
            kg = None

    dims: List[ReadinessDimension] = []

    # ── Dimension 1: Module Coverage (20%) ────────────────────────────────────
    if not impacted:
        d1 = _not_assessed("Module Coverage", 0.20, "no impacted modules — run an impact analysis first.",
                           "Upload and analyze the Oracle release PDF")
    elif kg is None:
        d1 = _not_assessed("Module Coverage", 0.20, "the knowledge graph is unavailable.")
    else:
        names = [_module_name(m) for m in impacted]
        covered = sum(1 for n in names if coverage_data.get(n.lower(), 0) > 0)
        coverage_pct = (covered / len(impacted)) * 100
        missing = [n or "?" for n in names if coverage_data.get(n.lower(), 0) <= 0][:3]
        d1 = ReadinessDimension(
            "Module Coverage", coverage_pct, 0.20,
            f"{covered}/{len(impacted)} impacted modules have test cases in the KB.",
            None if coverage_pct >= 80 else f"Add test cases for: {', '.join(missing)}"
        )
    dims.append(d1)

    # ── Dimension 2: Severity Exposure (25%) ─────────────────────────────────
    if not impacted:
        d2 = _not_assessed("Severity Exposure", 0.25, "no impact data.")
    else:
        high    = sum(1 for m in impacted if m.get("severity") == "High")
        medium  = sum(1 for m in impacted if m.get("severity") == "Medium")
        total   = len(impacted)
        weighted_exposure = (high * 3 + medium * 1) / (total * 3) if total else 0
        # Score = inverse of exposure (low exposure = high readiness)
        score = max(0, 100 - weighted_exposure * 100)
        d2 = ReadinessDimension(
            "Severity Exposure", score, 0.25,
            f"{high} High, {medium} Medium severity module(s) out of {total} total.",
            f"Prioritize test coverage for {high} High-severity module(s)" if high > 0 else None,
        )
    dims.append(d2)

    # ── Dimension 3: Opt-In Completion (20%) ──────────────────────────────────
    # The impact analysis lists the opt-ins a release requires; it does not record whether
    # anyone has enabled them. Completion is scored only from an explicit status.
    with_status = [o for o in opt_ins if str(o.get("status") or "").strip()]
    if not opt_ins:
        d3 = _not_assessed("Opt-In Completion", 0.20, "no opt-in items were detected in this analysis.")
    elif not with_status:
        d3 = _not_assessed(
            "Opt-In Completion", 0.20,
            f"{len(opt_ins)} opt-in item(s) need enabling, but their enablement status is not recorded.",
            "Record whether each opt-in has been enabled",
        )
    else:
        completed = sum(1 for o in opt_ins if str(o.get("status")).strip().lower() in _DONE_STATUSES)
        pending = [o.get("feature", o.get("name", "?")) for o in opt_ins
                   if str(o.get("status") or "").strip().lower() not in _DONE_STATUSES][:3]
        d3 = ReadinessDimension(
            "Opt-In Completion", (completed / len(opt_ins)) * 100, 0.20,
            f"{completed}/{len(opt_ins)} opt-in items recorded as enabled"
            + (f" ({len(opt_ins) - len(with_status)} with no status recorded)" if len(with_status) < len(opt_ins) else "") + ".",
            f"Complete opt-ins: {', '.join(str(p) for p in pending)}" if pending else None,
        )
    dims.append(d3)

    # ── Dimension 4: Test Coverage Depth (20%) ────────────────────────────────
    if not impacted:
        d4 = _not_assessed("Test Coverage Depth", 0.20, "no impacted modules.")
    elif kg is None:
        d4 = _not_assessed("Test Coverage Depth", 0.20, "the knowledge graph is unavailable.")
    else:
        impacted_mod_names = [_module_name(m).lower() for m in impacted]
        counts = [coverage_data.get(n, 0) for n in impacted_mod_names]
        avg_tcs = sum(counts) / len(counts) if counts else 0
        # Target: ≥10 TCs per impacted module = 100%
        score = min(100, (avg_tcs / 10) * 100)
        thin_coverage = [(_module_name(m) or "?") for m, cnt in zip(impacted, counts) if cnt < 3]
        d4 = ReadinessDimension(
            "Test Coverage Depth", score, 0.20,
            f"Average {avg_tcs:.1f} test cases per impacted module (target: ≥10).",
            f"Increase coverage for: {', '.join(thin_coverage[:3])}" if thin_coverage else None,
        )
    dims.append(d4)

    # ── Dimension 5: AI Agent Readiness (15%) ────────────────────────────────
    # Only an explicit governance_status counts. An agent's description is the release
    # note's text about the agent, not evidence that anyone has governed it.
    agents = [a for a in ai_caps if isinstance(a, dict)]
    governed = [a for a in agents if str(a.get("governance_status") or "").strip()]
    if not ai_caps:
        d5 = _not_assessed("AI Agent Readiness", 0.15, "no new AI agents were detected in this analysis.")
    elif not governed:
        d5 = _not_assessed(
            "AI Agent Readiness", 0.15,
            f"{len(ai_caps)} AI agent(s) detected, but no governance status is recorded for any of them.",
            "Record a governance status for each new AI agent",
        )
    else:
        pct = (len(governed) / len(ai_caps)) * 100
        ungoverned = [a.get("agent_name", "?") for a in agents
                      if not str(a.get("governance_status") or "").strip()][:3]
        d5 = ReadinessDimension(
            "AI Agent Readiness", pct, 0.15,
            f"{len(governed)}/{len(ai_caps)} new AI agents have a governance status.",
            f"Document governance for: {', '.join(str(x) for x in ungoverned)}" if ungoverned else None,
        )
    dims.append(d5)

    # ── Composite score ────────────────────────────────────────────────────────
    assessed = [d for d in dims if d.assessed]
    assessed_weight = sum(d.weight for d in assessed)
    not_assessed_names = [d.name for d in dims if not d.assessed]
    top_gaps = [d.action for d in sorted(assessed, key=lambda d: d.score) if d.action][:3]
    top_gaps += [d.action for d in dims if not d.assessed and d.action][: max(0, 3 - len(top_gaps))]

    if not assessed:
        return ReadinessReport(
            overall=None, grade="N/A", risk_level="Unknown", dimensions=dims,
            summary="Release readiness is not assessed: there is no impact analysis data to score. "
                    "Run an impact analysis first.",
            top_gaps=top_gaps, release=release, assessed_weight=0.0,
        )

    overall = sum(d.score * d.weight for d in assessed) / assessed_weight
    overall = round(min(100, max(0, overall)))

    grade = "A" if overall >= 85 else "B" if overall >= 70 else "C" if overall >= 55 else "D" if overall >= 40 else "F"
    risk  = "Low" if overall >= 70 else "Medium" if overall >= 50 else "High" if overall >= 30 else "Critical"

    summary = (
        f"Release readiness score: {overall}/100 (Grade {grade}, {risk} risk), based on "
        f"{len(assessed)} of {len(dims)} dimensions ({round(assessed_weight * 100)}% of the model's weight). "
        + (f"Top gap: {top_gaps[0]}" if top_gaps else "No critical gaps identified.")
        + (f" Not assessed: {', '.join(not_assessed_names)}." if not_assessed_names else "")
    )

    return ReadinessReport(
        overall=overall,
        grade=grade,
        risk_level=risk,
        dimensions=dims,
        summary=summary,
        top_gaps=top_gaps,
        release=release,
        assessed_weight=assessed_weight,
    )
