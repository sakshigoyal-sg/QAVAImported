"""
Config Diff Engine — compares two versions of Oracle Fusion config workbooks
and maps config changes to the test scripts that need updating.
"""

from __future__ import annotations

import logging
import time

logger = logging.getLogger(__name__)

# Test areas affected by common config parameter keywords
_AREA_MAP: dict[str, list[str]] = {
    "approval":     ["Approval Workflow", "Transaction Submission", "BPM Worklist"],
    "payment":      ["AP Payments", "Cash Management", "Bank Reconciliation"],
    "matching":     ["3-Way Match", "Invoice Validation", "PO Receipt"],
    "ledger":       ["Journal Entry", "Period Close", "Financial Reporting"],
    "payroll":      ["Payroll Run", "Payslip Generation", "Payroll Costing"],
    "inventory":    ["Item Management", "On-Hand Quantities", "Cycle Count"],
    "integration":  ["OIC Flows", "FBDI Upload", "REST API", "Outbound Messages"],
    "security":     ["Role Assignment", "SoD Validation", "Data Access"],
    "tax":          ["Tax Calculation", "Invoice Tax Lines", "Tax Reporting"],
    "workflow":     ["BPM Worklist", "Email Notifications", "Escalations"],
    "tolerance":    ["Invoice Matching", "PO Tolerances", "3-Way Match"],
    "sod":          ["SoD Conflict Check", "Role Assignment", "Privilege Review"],
}


class ConfigDiffEngine:
    """Compare two Oracle Fusion config workbook versions and identify test script impact."""

    # ── 1. Diff Workbook Versions ──────────────────────────────────────────────

    def diff_workbook_versions(self, old_data: dict, new_data: dict) -> dict:
        """
        Compare two parsed config workbooks (output of ConfigWorkbookReviewer.parse_workbook).
        Returns: added, removed, modified, total_changes, overall_risk, high_risk_change_count.
        Each change: {parameter, sheet, old_value/new_value, risk_level, is_high_risk}
        """
        old_items = {self._key(i): i for i in old_data.get("config_items", [])}
        new_items = {self._key(i): i for i in new_data.get("config_items", [])}

        old_keys = set(old_items)
        new_keys = set(new_items)

        added: list[dict] = []
        for k in new_keys - old_keys:
            item = new_items[k]
            added.append({
                "parameter":  item["parameter"],
                "sheet":      item["sheet"],
                "new_value":  item.get("value", ""),
                "risk_level": "LOW",
                "is_high_risk": item.get("is_high_risk", False),
            })

        removed: list[dict] = []
        for k in old_keys - new_keys:
            item = old_items[k]
            removed.append({
                "parameter":  item["parameter"],
                "sheet":      item["sheet"],
                "old_value":  item.get("value", ""),
                "risk_level": "HIGH",
                "is_high_risk": item.get("is_high_risk", False),
            })

        modified: list[dict] = []
        for k in old_keys & new_keys:
            old, new = old_items[k], new_items[k]
            old_val = old.get("value", "").strip()
            new_val = new.get("value", "").strip()
            if old_val != new_val:
                is_hr = new.get("is_high_risk", False) or old.get("is_high_risk", False)
                modified.append({
                    "parameter":  new["parameter"],
                    "sheet":      new["sheet"],
                    "old_value":  old_val,
                    "new_value":  new_val,
                    "risk_level": "HIGH" if is_hr else "MEDIUM",
                    "is_high_risk": is_hr,
                })

        # Sort high-risk items first within each list
        _sort_key = lambda x: (0 if x.get("is_high_risk") else 1, x.get("risk_level", "LOW"))
        for lst in (added, removed, modified):
            lst.sort(key=_sort_key)

        high_risk_count = sum(
            1 for lst in (added, removed, modified) for i in lst if i.get("is_high_risk")
        )
        total = len(added) + len(removed) + len(modified)
        overall_risk = (
            "HIGH"   if high_risk_count >= 2 or len(removed) >= 2 else
            "MEDIUM" if total > 0 else
            "LOW"
        )

        return {
            "old_filename":          old_data.get("filename", "old"),
            "new_filename":          new_data.get("filename", "new"),
            "module":                new_data.get("module_detected", old_data.get("module_detected", "General")),
            "added":                 added,
            "removed":               removed,
            "modified":              modified,
            "added_count":           len(added),
            "removed_count":         len(removed),
            "modified_count":        len(modified),
            "total_changes":         total,
            "high_risk_change_count": high_risk_count,
            "overall_risk":          overall_risk,
            "diff_at":               time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }

    def _key(self, item: dict) -> str:
        """Unique key: normalised sheet + parameter."""
        return f"{item.get('sheet','').strip().lower()}::{item.get('parameter','').strip().lower()}"

    # ── 2. Identify Test Script Impact ────────────────────────────────────────

    def identify_test_script_impact(self, diff_result: dict) -> dict:
        """
        Analyse a diff and classify every change into must_retest / should_review / low_impact.
        Returns actionable items + regression plan.
        """
        must_retest:   list[dict] = []
        should_review: list[dict] = []
        low_impact:    list[dict] = []

        all_changes = (
            [("removed",  i) for i in diff_result.get("removed",  [])] +
            [("modified", i) for i in diff_result.get("modified", [])] +
            [("added",    i) for i in diff_result.get("added",    [])]
        )

        for change_type, change in all_changes:
            param = change.get("parameter", "")
            sheet = change.get("sheet", "")
            is_hr = change.get("is_high_risk", False)
            risk  = change.get("risk_level", "LOW")

            entry = {
                "config_parameter":    param,
                "sheet":               sheet,
                "change_type":         change_type,
                "risk_level":          risk,
                "test_action":         "",
                "affected_test_areas": self._affected_areas(param, sheet),
            }

            if change_type == "removed" or is_hr:
                entry["test_action"] = "Full retest required — config removed or high-risk change"
                must_retest.append(entry)
            elif risk == "MEDIUM":
                entry["test_action"] = "Review and re-run related test cases"
                should_review.append(entry)
            else:
                entry["test_action"] = "Smoke test to verify new config is active"
                low_impact.append(entry)

        regression_areas  = list({c.get("sheet", "") for _, c in all_changes})
        high_risk_params  = [c.get("parameter", "") for _, c in all_changes if c.get("is_high_risk")]

        recommendations: list[str] = []
        if must_retest:
            recommendations.append(
                f"IMMEDIATE: Re-run {len(must_retest)} test script(s) for high-risk / removed configs"
            )
        if diff_result.get("removed"):
            recommendations.append(
                "CRITICAL: Removed config items may break existing test scripts — review and update test data"
            )
        if should_review:
            recommendations.append(f"Re-run {len(should_review)} test script(s) for modified config values")
        if not recommendations:
            recommendations.append("Low-risk changes — smoke test recommended before UAT release")

        return {
            "module":               diff_result.get("module", "General"),
            "must_retest":          must_retest,
            "should_review":        should_review,
            "low_impact":           low_impact,
            "must_retest_count":    len(must_retest),
            "should_review_count":  len(should_review),
            "low_impact_count":     len(low_impact),
            "regression_areas":     regression_areas,
            "regression_plan":      self._regression_plan(diff_result, regression_areas, high_risk_params, len(must_retest)),
            "recommendations":      recommendations,
        }

    def _affected_areas(self, param: str, sheet: str) -> list[str]:
        """Map a config parameter to Oracle test areas it affects."""
        areas = [sheet]
        p = param.lower()
        for kw, test_areas in _AREA_MAP.items():
            if kw in p:
                areas.extend(test_areas)
        return list(dict.fromkeys(areas))  # deduplicate, preserve order

    def _regression_plan(
        self,
        diff: dict,
        regression_areas: list[str],
        high_risk_params: list[str],
        must_retest_count: int,
    ) -> dict:
        """Build a structured, phased regression test plan from the diff."""
        phases: list[dict] = []

        if diff.get("removed"):
            phases.append({
                "phase": 1,
                "name": "Critical Validation",
                "priority": "IMMEDIATE",
                "description": f"Verify {len(diff['removed'])} removed config item(s) don't break existing transactions",
                "test_types": ["Negative", "Boundary"],
                "estimated_effort": f"{len(diff['removed']) * 2}h",
            })

        if high_risk_params:
            phases.append({
                "phase": len(phases) + 1,
                "name": "High-Risk Config Regression",
                "priority": "HIGH",
                "description": (
                    f"Full retest of {len(high_risk_params)} high-risk parameter(s): "
                    + ", ".join(high_risk_params[:3])
                ),
                "test_types": ["Positive", "Negative", "Boundary"],
                "estimated_effort": f"{len(high_risk_params) * 3}h",
            })

        if diff.get("modified"):
            phases.append({
                "phase": len(phases) + 1,
                "name": "Modified Config Validation",
                "priority": "MEDIUM",
                "description": f"Verify {len(diff['modified'])} modified config value(s) are correctly applied",
                "test_types": ["Positive"],
                "estimated_effort": f"{len(diff['modified'])}h",
            })

        if diff.get("added"):
            phases.append({
                "phase": len(phases) + 1,
                "name": "New Config Smoke Test",
                "priority": "LOW",
                "description": f"Smoke test {len(diff['added'])} newly added config item(s)",
                "test_types": ["Positive"],
                "estimated_effort": f"{max(1, len(diff['added']) // 2)}h",
            })

        total_h = sum(
            int(p["estimated_effort"].replace("h", ""))
            for p in phases if p.get("estimated_effort")
        )

        return {
            "module":                diff.get("module", "General"),
            "total_changes":         diff.get("total_changes", 0),
            "phases":                phases,
            "affected_areas":        regression_areas,
            "total_estimated_effort": f"{total_h}h",
            "recommended_cycle":     "Full regression" if diff.get("overall_risk") == "HIGH" else "Targeted regression",
        }
