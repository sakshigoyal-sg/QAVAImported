"""
Report Builder — generates structured markdown insight reports for the Oracle Autonomous Agent.
"""

from __future__ import annotations

import time


def build_insights_report(
    kb_stats: dict,
    recent_scores: list[dict],
    avg_quality: dict,
    agent_stats: dict,
    knowledge_summary: dict,
    improvements: list[dict],
    include_recommendations: bool = True,
) -> str:
    """Build a markdown insights report."""
    ts = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    lines = [
        f"# Oracle Fusion AI Portal — Agent Insights Report",
        f"_Generated: {ts}_",
        "",
        "---",
        "",
        "## 1. Portal Knowledge Base Health",
        "",
    ]

    # KB Stats
    if kb_stats:
        lines += [
            f"- **Total Entries:** {kb_stats.get('total_entries', 0)}",
            f"- **Test Generation Entries:** {kb_stats.get('test_generation_count', 0)}",
            f"- **Impact Analysis Entries:** {kb_stats.get('impact_analysis_count', 0)}",
            f"- **Training Entries:** {kb_stats.get('training_count', 0)}",
            f"- **Storage Used:** {kb_stats.get('total_size_kb', 0):.1f} KB",
            "",
        ]
    else:
        lines.append("_No KB stats available._\n")

    # Quality Scores
    lines += [
        "## 2. Test Case Quality Trends",
        "",
    ]
    if avg_quality:
        overall = avg_quality.get("overall", 0)
        quality_label = _quality_label(overall)
        lines += [
            f"**Average Overall Quality: {overall}/100 ({quality_label})**",
            "",
            "| Dimension | Score | Status |",
            "|-----------|-------|--------|",
            f"| Granularity (avg steps/TC) | {avg_quality.get('granularity', 0)}/100 | {_status_icon(avg_quality.get('granularity', 0))} |",
            f"| Test Data Completeness | {avg_quality.get('test_data_completeness', 0)}/100 | {_status_icon(avg_quality.get('test_data_completeness', 0))} |",
            f"| Coverage Balance (Pos/Neg/Bnd/Sec) | {avg_quality.get('coverage_balance', 0)}/100 | {_status_icon(avg_quality.get('coverage_balance', 0))} |",
            f"| Oracle UI Specificity | {avg_quality.get('oracle_ui_specificity', 0)}/100 | {_status_icon(avg_quality.get('oracle_ui_specificity', 0))} |",
            "",
        ]
    else:
        lines.append("_No quality scores recorded yet. Run analyze_job_quality on recent jobs._\n")

    if recent_scores:
        lines += ["**Recent Job Scores:**", ""]
        for s in recent_scores[:5]:
            lines.append(
                f"- Job `{s['job_id'][:8]}` — Overall: **{s.get('overall', 0)}/100** "
                f"(G:{s.get('granularity', 0)} / TD:{s.get('test_data_completeness', 0)} "
                f"/ CB:{s.get('coverage_balance', 0)} / UI:{s.get('oracle_ui_specificity', 0)})"
            )
        lines.append("")

    lines += ["", "**Quality Trend:**"]
    if len(recent_scores) >= 4:
        half = len(recent_scores) // 2
        older = sum(s.get("overall", 0) for s in recent_scores[half:]) / half
        newer = sum(s.get("overall", 0) for s in recent_scores[:half]) / half
        delta = round(newer - older, 1)
        arrow = "📈" if delta > 2 else "📉" if delta < -2 else "➡️"
        lines.append(f"{arrow} Trend: {'+' if delta >= 0 else ''}{delta} points "
                     f"({'improving' if delta > 2 else 'declining' if delta < -2 else 'stable'})")
    else:
        lines.append("_Not enough data yet — need 4+ scored jobs for trend analysis._")
    lines.append("")

    # Oracle Knowledge Summary
    lines += [
        "## 3. Oracle Knowledge Base (Agent Memory)",
        "",
        f"- **Facts stored:** {knowledge_summary.get('facts_count', 0)}",
        f"- **Best practices:** {knowledge_summary.get('best_practices_count', 0)}",
        f"- **OIC patterns catalogued:** {knowledge_summary.get('oic_patterns_count', 0)}",
        f"- **Fusion modules with knowledge:** {', '.join(knowledge_summary.get('fusion_modules', []))}",
        f"- **Custom module info:** {', '.join(knowledge_summary.get('module_info_modules', [])) or 'None yet'}",
        "",
    ]

    # Agent Activity
    lines += [
        "## 4. Agent Activity",
        "",
        f"- **Total runs:** {agent_stats.get('runs_total', 0)}",
        f"- **Jobs analysed:** {agent_stats.get('jobs_analysed', 0)}",
        f"- **KB entries added by agent:** {agent_stats.get('kb_entries_added', 0)}",
        f"- **URLs ingested:** {agent_stats.get('urls_ingested', 0)}",
        f"- **Auto-improvements triggered:** {agent_stats.get('improvements_triggered', 0)}",
        f"- **Last run:** {agent_stats.get('last_run_at', 'Never')}",
        "",
    ]

    if improvements:
        lines += ["**Recent Improvements:**", ""]
        for imp in improvements:
            lines.append(f"- `{imp.get('timestamp', '')}` — {imp.get('action', '')} _(trigger: {imp.get('trigger', '')})_")
        lines.append("")

    # HCM H2R coverage section
    lines += [
        "## 5. HCM — Hire-to-Retire E2E Coverage",
        "",
        "Active E2E Scenarios: H2R-02 through H2R-06",
        "Remaining to complete: H2R-01, H2R-07 through H2R-10",
        "",
    ]

    # Recommendations
    if include_recommendations:
        lines += [
            "## 6. Recommendations",
            "",
        ]
        recs = _build_recommendations(avg_quality, knowledge_summary, kb_stats)
        for i, rec in enumerate(recs, 1):
            lines.append(f"{i}. {rec}")
        lines.append("")

    lines += ["---", "_Oracle Autonomous Agent — Oracle Fusion & OIC Specialist_"]
    return "\n".join(lines)


def _quality_label(score: float) -> str:
    if score >= 80:
        return "Excellent"
    if score >= 65:
        return "Good"
    if score >= 50:
        return "Needs Improvement"
    return "Poor — Auto-improvement triggered"


def _status_icon(score: float) -> str:
    if score >= 80:
        return "✅ Good"
    if score >= 60:
        return "⚠️ Moderate"
    return "❌ Poor"


def _build_recommendations(avg_quality: dict, knowledge_summary: dict, kb_stats: dict) -> list[str]:
    recs = []

    if not avg_quality:
        recs.append("Run **analyze_job_quality** on recent test generation jobs to establish quality baseline.")
        return recs

    g = avg_quality.get("granularity", 100)
    td = avg_quality.get("test_data_completeness", 100)
    cb = avg_quality.get("coverage_balance", 100)
    ui = avg_quality.get("oracle_ui_specificity", 100)

    if g < 65:
        recs.append(
            "**Improve step granularity**: Upload example test cases with ≥6 detailed steps using "
            "Oracle Navigator paths (e.g., Procurement > Purchase Orders > Manage Orders)."
        )
    if td < 65:
        recs.append(
            "**Enrich test data**: Add KB examples with real Oracle Fusion values "
            "(PO numbers like PO-2024-NNNNN, supplier ACME Corp, item AS54888, etc.) "
            "instead of generic placeholders."
        )
    if cb < 65:
        recs.append(
            "**Balance test coverage**: Aim for 40% Positive / 30% Negative / 20% Boundary / 10% Security. "
            "Add more Negative tests (invalid data, missing required fields, insufficient budget) "
            "and Boundary tests (max characters, zero quantities, date boundaries)."
        )
    if ui < 65:
        recs.append(
            "**Add Oracle UI specificity**: Include Navigator menu paths, Oracle Springboard navigation, "
            "login step as Step 1, and specific UI element names (Order Number field, Approval Status dropdown)."
        )

    oic_count = kb_stats.get("oic_entries", 0)
    if oic_count == 0:
        recs.append(
            "**OIC Coverage Gap**: No OIC integration test cases in KB. "
            "Add test cases covering: REST/SOAP triggers, fault handling, retry logic, "
            "monitoring dashboard checks, and resubmission of failed instances."
        )

    if knowledge_summary.get("facts_count", 0) < 20:
        recs.append(
            "**Expand Oracle Knowledge**: Use **fetch_and_ingest_url** to import Oracle documentation "
            "from docs.oracle.com to build richer test generation context."
        )

    if not recs:
        recs.append("Quality looks good! Continue monitoring and ingesting new Oracle Fusion / OIC documentation.")

    return recs
