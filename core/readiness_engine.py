"""
Release Readiness Score Engine

Aggregates 5 dimensions into a 0–100 score that tells a project team
how ready they are to receive an Oracle Cloud release upgrade.

Dimension weights:
  1. Module Coverage       20% — what % of impacted modules have test cases in the KG
  2. Severity Exposure     25% — inverse of the high/critical module ratio
  3. Opt-In Completion     20% — pending opt-ins vs total (from impact analysis output)
  4. Test Coverage Depth   20% — avg TC count per impacted module (from KG)
  5. AI Agent Readiness    15% — % of new AI agents with governance notes in KB

Uses: KnowledgeGraph, EvaluationEngine (for dimension 1+4 data)
No LLM calls — fully deterministic.
"""
import logging
from dataclasses import dataclass, field
from typing import List, Optional, Dict

logger = logging.getLogger(__name__)


@dataclass
class ReadinessDimension:
    name:        str
    score:       float       # 0–100
    weight:      float       # 0.0–1.0
    detail:      str         # human-readable explanation
    action:      Optional[str] = None   # what to do to improve this dimension


@dataclass
class ReadinessReport:
    overall:     int                            # 0–100 composite
    grade:       str                            # A/B/C/D/F
    dimensions:  List[ReadinessDimension]       = field(default_factory=list)
    risk_level:  str                            = "Medium"   # Low / Medium / High / Critical
    summary:     str                            = ""
    top_gaps:    List[str]                      = field(default_factory=list)
    release:     str                            = ""

    def to_dict(self) -> dict:
        return {
            "overall":    self.overall,
            "grade":      self.grade,
            "risk_level": self.risk_level,
            "summary":    self.summary,
            "release":    self.release,
            "top_gaps":   self.top_gaps,
            "dimensions": [
                {
                    "name":   d.name,
                    "score":  round(d.score, 1),
                    "weight": d.weight,
                    "detail": d.detail,
                    "action": d.action,
                }
                for d in self.dimensions
            ],
        }


def compute_readiness_score(
    impact_result: dict,
    project_id: str = "",
    release: str = "",
) -> ReadinessReport:
    """
    Main entry point. Pass the parsed impact analysis output dict.
    Returns a ReadinessReport with overall score and per-dimension breakdown.
    """
    try:
        from core.knowledge_graph import KnowledgeGraph, EntityType
        kg = KnowledgeGraph()
    except Exception as e:
        logger.warning("KG unavailable for readiness: %s", e)
        kg = None

    release = release or impact_result.get("release_version", "")
    impacted  = impact_result.get("impacted_modules", [])
    opt_ins   = impact_result.get("opt_in_tracker", [])
    ai_caps   = impact_result.get("ai_capabilities", [])

    dims: List[ReadinessDimension] = []

    # ── Dimension 1: Module Coverage (20%) ────────────────────────────────────
    if not impacted:
        d1 = ReadinessDimension("Module Coverage", 50.0, 0.20,
                                "No impacted modules found — run impact analysis first.",
                                "Upload and analyze the Oracle release PDF")
    else:
        covered = 0
        if kg:
            coverage_data = {m["name"].lower(): m["tc_count"]
                             for m in kg.get_module_coverage(project_id)}
            for m in impacted:
                mod_name = (m.get("module") or "").lower()
                if coverage_data.get(mod_name, 0) > 0:
                    covered += 1
        coverage_pct = (covered / len(impacted)) * 100 if impacted else 0
        missing = [m.get("module_name") or m.get("module", "?")
                   for m in impacted[:3]
                   if (m.get("module_name") or m.get("module", "")).lower() not in (coverage_data or {})]
        d1 = ReadinessDimension(
            "Module Coverage", coverage_pct, 0.20,
            f"{covered}/{len(impacted)} impacted modules have test cases in the KB.",
            None if coverage_pct >= 80 else f"Add test cases for: {', '.join(missing)}"
        )
    dims.append(d1)

    # ── Dimension 2: Severity Exposure (25%) ─────────────────────────────────
    severity_map = {"High": 3, "Medium": 2, "Low": 1, "Minimal": 0}
    if not impacted:
        d2 = ReadinessDimension("Severity Exposure", 70.0, 0.25, "No impact data.")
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
    if not opt_ins:
        d3 = ReadinessDimension("Opt-In Completion", 80.0, 0.20,
                                "No opt-in items detected in this release.")
    else:
        pending    = sum(1 for o in opt_ins if o.get("status") in ("Pending", "Not Started", ""))
        completed  = len(opt_ins) - pending
        pct = (completed / len(opt_ins)) * 100 if opt_ins else 100
        pending_list = [o.get("feature", o.get("name", "?")) for o in opt_ins if o.get("status") in ("Pending", "Not Started", "")][:3]
        d3 = ReadinessDimension(
            "Opt-In Completion", pct, 0.20,
            f"{completed}/{len(opt_ins)} opt-in items completed.",
            f"Complete opt-ins: {', '.join(pending_list)}" if pending_list else None,
        )
    dims.append(d3)

    # ── Dimension 4: Test Coverage Depth (20%) ────────────────────────────────
    if not impacted or not kg:
        d4 = ReadinessDimension("Test Coverage Depth", 50.0, 0.20,
                                "Unable to assess test coverage depth.")
    else:
        coverage_data = {m["name"].lower(): m["tc_count"]
                         for m in kg.get_module_coverage(project_id)}
        impacted_mod_names = [(m.get("module_name") or m.get("module") or "").lower() for m in impacted]
        counts = [coverage_data.get(n, 0) for n in impacted_mod_names]
        avg_tcs = sum(counts) / len(counts) if counts else 0
        # Target: ≥10 TCs per impacted module = 100%
        score = min(100, (avg_tcs / 10) * 100)
        thin_coverage = [(m.get("module_name") or m.get("module") or "?")
                         for m, cnt in zip(impacted, counts) if cnt < 3]
        d4 = ReadinessDimension(
            "Test Coverage Depth", score, 0.20,
            f"Average {avg_tcs:.1f} test cases per impacted module (target: ≥10).",
            f"Increase coverage for: {', '.join(thin_coverage[:3])}" if thin_coverage else None,
        )
    dims.append(d4)

    # ── Dimension 5: AI Agent Readiness (15%) ────────────────────────────────
    if not ai_caps:
        d5 = ReadinessDimension("AI Agent Readiness", 80.0, 0.15,
                                "No new AI agents detected in this release.")
    else:
        agents_with_notes = sum(
            1 for a in ai_caps
            if isinstance(a, dict) and (a.get("governance_status") or a.get("description") or a.get("impact"))
        )
        total_ai = len(ai_caps)
        pct = (agents_with_notes / total_ai) * 100 if total_ai else 100
        ungoverned = [
            (a.get("agent_name") or a) if isinstance(a, dict) else str(a)
            for a in ai_caps
            if not (isinstance(a, dict) and (a.get("governance_status") or a.get("description")))
        ][:3]
        d5 = ReadinessDimension(
            "AI Agent Readiness", pct, 0.15,
            f"{agents_with_notes}/{total_ai} new AI agents have governance notes.",
            f"Document governance for: {', '.join(str(x) for x in ungoverned)}" if ungoverned else None,
        )
    dims.append(d5)

    # ── Composite score ────────────────────────────────────────────────────────
    overall = sum(d.score * d.weight for d in dims)
    overall = round(min(100, max(0, overall)))

    grade = "A" if overall >= 85 else "B" if overall >= 70 else "C" if overall >= 55 else "D" if overall >= 40 else "F"
    risk  = "Low" if overall >= 70 else "Medium" if overall >= 50 else "High" if overall >= 30 else "Critical"

    top_gaps = [d.action for d in sorted(dims, key=lambda d: d.score) if d.action][:3]

    summary = (
        f"Release readiness score: {overall}/100 (Grade {grade}, {risk} risk). "
        + (f"Top gap: {top_gaps[0]}" if top_gaps else "No critical gaps identified.")
    )

    return ReadinessReport(
        overall=overall,
        grade=grade,
        risk_level=risk,
        dimensions=dims,
        summary=summary,
        top_gaps=top_gaps,
        release=release,
    )
