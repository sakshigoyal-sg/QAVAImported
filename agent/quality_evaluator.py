"""
Quality Evaluator — scores test generation results across 4 dimensions
specific to Oracle Fusion / OIC test cases.
"""

from __future__ import annotations

import re
from typing import Any


# ── Oracle-specific UI markers ─────────────────────────────────────────────────

_NAVIGATOR_PATTERNS = [
    r"navigator", r"nav >", r"nav>", r"home page", r"springboard",
    r"oracle fusion", r"cloud portal", r"oic console",
]

_LOGIN_PATTERNS = [
    r"log in", r"login", r"sign in", r"username.*password", r"credentials",
]

_ORACLE_UI_TERMS = [
    "Navigator", "Springboard", "Manage Orders", "Manage Invoices",
    "Manage Payments", "Worklist", "Approval", "Business Unit",
    "Ledger", "Period", "Payables", "Receivables", "Procurement",
    "OIC Console", "Integration", "Connection", "Mapping", "Orchestration",
    "FBDI", "ADFdi", "BIP Report", "OTBI", "Smart View",
]

_GENERIC_TEST_DATA_PATTERNS = [
    r"\btest\s*\d+\b", r"\bsample\b", r"\bexample\b", r"\bxxx\b", r"\btbd\b",
    r"\bfoo\b", r"\bbar\b", r"\btemplate\b", r"\bplaceholder\b",
    r"\[.*?\]",  # [Enter value here]
    r"<.*?>",    # <your value>
]


class QualityEvaluator:
    """
    Scores a test generation KB entry on 4 dimensions (0–100 each).
    Returns overall = weighted average.
    """

    WEIGHTS = {
        "granularity": 0.30,
        "test_data_completeness": 0.25,
        "coverage_balance": 0.25,
        "oracle_ui_specificity": 0.20,
    }

    # Target ratios for coverage balance
    TARGET_RATIOS = {
        "Positive": 0.20,
        "Negative": 0.40,
        "Boundary": 0.20,
        "Security": 0.20,
    }

    def evaluate(self, entry: dict) -> dict:
        """
        entry: a KB list_entries item (test_generation type).
        Returns dict: {overall, granularity, test_data_completeness, coverage_balance, oracle_ui_specificity}
        """
        if entry.get("type") != "test_generation":
            return {}

        test_cases = self._extract_test_cases(entry)
        if not test_cases:
            return {
                "overall": 0,
                "granularity": 0,
                "test_data_completeness": 0,
                "coverage_balance": 0,
                "oracle_ui_specificity": 0,
                "test_cases_evaluated": 0,
                "notes": ["No test cases found in entry"],
            }

        g_score = self._score_granularity(test_cases)
        td_score = self._score_test_data(test_cases)
        cb_score = self._score_coverage_balance(entry, test_cases)
        ui_score = self._score_oracle_ui_specificity(test_cases)

        overall = round(
            g_score * self.WEIGHTS["granularity"]
            + td_score * self.WEIGHTS["test_data_completeness"]
            + cb_score * self.WEIGHTS["coverage_balance"]
            + ui_score * self.WEIGHTS["oracle_ui_specificity"],
            1,
        )

        notes = self._build_notes(g_score, td_score, cb_score, ui_score, test_cases)

        return {
            "overall": overall,
            "granularity": g_score,
            "test_data_completeness": td_score,
            "coverage_balance": cb_score,
            "oracle_ui_specificity": ui_score,
            "test_cases_evaluated": len(test_cases),
            "notes": notes,
        }

    def evaluate_job_output(self, job_output: dict) -> dict:
        """Evaluate quality directly from a test generation job output dict."""
        test_cases = job_output.get("test_cases", [])
        if not test_cases:
            return {"overall": 0, "notes": ["No test cases in job output"]}
        synthetic_entry = {
            "type": "test_generation",
            "data": {"test_cases": test_cases},
            "summary": job_output.get("generation_stats", {}),
        }
        return self.evaluate(synthetic_entry)

    # ── Dimension scorers ──────────────────────────────────────────────────────

    def _score_granularity(self, test_cases: list[dict]) -> float:
        """Average steps per test case. Target: ≥6 steps = 100."""
        if not test_cases:
            return 0
        total_steps = sum(len(tc.get("steps", [])) for tc in test_cases)
        avg = total_steps / len(test_cases)
        # Score: 0 steps=0, 3 steps=50, 6 steps=100, >6 = capped at 100
        score = min(100, (avg / 6.0) * 100)
        return round(score, 1)

    def _score_test_data(self, test_cases: list[dict]) -> float:
        """Measures how populated and realistic test data fields are."""
        if not test_cases:
            return 0
        total_score = 0
        for tc in test_cases:
            tc_score = 0
            # Penalise generic values in test data fields
            for key in ("test_data", "expected_result", "preconditions"):
                val = str(tc.get(key, "")).strip()
                if not val or val in ("-", "N/A", "None"):
                    continue  # empty field: neither reward nor penalise
                # Check for generic placeholders
                is_generic = any(re.search(p, val, re.I) for p in _GENERIC_TEST_DATA_PATTERNS)
                if is_generic:
                    tc_score += 0  # no credit
                else:
                    tc_score += 33  # credit for realistic value
            # Also score per step test data
            steps = tc.get("steps", [])
            for step in steps:
                td = str(step.get("test_data", "")).strip()
                if td and td not in ("-", "N/A", "None"):
                    is_generic = any(re.search(p, td, re.I) for p in _GENERIC_TEST_DATA_PATTERNS)
                    if not is_generic:
                        tc_score += 5
            total_score += min(100, tc_score)
        return round(total_score / len(test_cases), 1)

    def _score_coverage_balance(self, entry: dict, test_cases: list[dict]) -> float:
        """Checks test type distribution vs targets."""
        summary = entry.get("summary", {})
        total = summary.get("test_cases_count", len(test_cases))
        if not total:
            return 0

        counts = {}
        for tt, target in self.TARGET_RATIOS.items():
            key = f"{tt.lower()}_count"
            counts[tt] = summary.get(key, 0)

        # Fallback: count from test_cases list
        if not any(counts.values()):
            from collections import Counter
            STANDARD_TYPES = {"Positive", "Negative", "Boundary", "Security"}
            c = Counter(
                tc.get("test_type", "Positive")
                for tc in test_cases
                if tc.get("test_type") in STANDARD_TYPES
            )
            counts = {tt: c.get(tt, 0) for tt in self.TARGET_RATIOS}

        total_counted = sum(counts.values()) or total
        score = 0
        for tt, target_ratio in self.TARGET_RATIOS.items():
            actual_ratio = counts.get(tt, 0) / total_counted
            deviation = abs(actual_ratio - target_ratio)
            # Full score if within 5% of target, 0 if 20%+ away
            dim_score = max(0, 1 - (deviation / 0.20)) * 25
            score += dim_score

        return round(score, 1)

    def _score_oracle_ui_specificity(self, test_cases: list[dict]) -> float:
        """Checks for Oracle Fusion / OIC UI-specific language in steps."""
        if not test_cases:
            return 0

        hits = 0
        total_steps = 0
        has_login_step = False
        has_navigator_step = False

        for tc in test_cases:
            steps = tc.get("steps", [])
            for step in steps:
                total_steps += 1
                action = str(step.get("action", "")).lower()
                nav = str(step.get("navigation_path", "")).lower()
                combined = action + " " + nav

                for pattern in _NAVIGATOR_PATTERNS:
                    if re.search(pattern, combined, re.I):
                        has_navigator_step = True
                        hits += 1
                        break
                for pattern in _LOGIN_PATTERNS:
                    if re.search(pattern, combined, re.I):
                        has_login_step = True
                        break
                # Count Oracle UI term mentions
                for term in _ORACLE_UI_TERMS:
                    if term.lower() in combined:
                        hits += 1
                        break

        if not total_steps:
            return 0

        # Base: ratio of steps with Oracle-specific content
        ratio_score = min(100, (hits / total_steps) * 150)  # 67% hit rate = 100
        # Bonus / Penalty
        if has_login_step:
            ratio_score = min(100, ratio_score + 10)
        if has_navigator_step:
            ratio_score = min(100, ratio_score + 10)
        if not has_login_step and not has_navigator_step:
            ratio_score = max(0, ratio_score - 20)

        return round(ratio_score, 1)

    # ── Helpers ────────────────────────────────────────────────────────────────

    def _extract_test_cases(self, entry: dict) -> list[dict]:
        """Extract test case list from various KB entry structures."""
        # From file_data (JSON stored in KB)
        data = entry.get("file_data") or entry.get("data", {})
        if isinstance(data, dict):
            # test_generation output format
            scenarios = data.get("test_scenarios", [])
            tcs = []
            for sc in scenarios:
                tcs.extend(sc.get("test_cases", []))
            if tcs:
                return tcs
            # Flat list
            if "test_cases" in data:
                return data["test_cases"]
        return []

    def _build_notes(self, g, td, cb, ui, test_cases) -> list[str]:
        notes = []
        avg_steps = sum(len(tc.get("steps", [])) for tc in test_cases) / max(len(test_cases), 1)
        if g < 50:
            notes.append(f"Low granularity: avg {avg_steps:.1f} steps/TC (target: ≥6). Add more Oracle UI navigation steps.")
        if td < 50:
            notes.append("Poor test data: many fields use generic placeholders. Replace with real Oracle Fusion values.")
        if cb < 60:
            notes.append("Imbalanced coverage: adjust Positive/Negative/Boundary/Security ratio to 40/30/20/10.")
        if ui < 50:
            notes.append("Low Oracle specificity: steps lack Navigator paths, login steps, or Oracle UI element names.")
        if not notes:
            notes.append("Good quality test cases. Continue monitoring for regression.")
        return notes


def evaluate_entries(entries: list[dict]) -> list[dict]:
    """Batch-evaluate a list of KB entries. Returns only test_generation entries."""
    evaluator = QualityEvaluator()
    results = []
    for entry in entries:
        if entry.get("type") == "test_generation":
            score = evaluator.evaluate(entry)
            if score:
                results.append({"entry_id": entry.get("id", "?"), "module": entry.get("module", ""), **score})
    return results
