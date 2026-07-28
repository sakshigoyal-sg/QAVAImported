"""
Hallucination detector — lightweight, zero-LLM, rule-based.

Flags outputs that contain signals strongly correlated with hallucinated Oracle content:
- Invented module names not in the canonical list
- Release versions outside known Oracle release format
- Navigation paths with nonsensical structure
- Suspiciously short test case step lists

Returns a list of (field, reason) tuples. Empty list = no issues detected.
"""
from __future__ import annotations

import re
from typing import Any

# Canonical Oracle Fusion module name fragments (partial match is enough)
_KNOWN_MODULE_FRAGMENTS = {
    "procurement", "purchasing", "payables", "receivables", "general ledger",
    "fixed assets", "cash management", "financial", "hcm", "workforce", "payroll",
    "talent", "learning", "absence", "recruiting", "compensation", "benefits",
    "inventory", "order management", "supply chain", "manufacturing", "logistics",
    "transportation", "freight", "carrier", "fleet", "shipment", "tender",
    "project", "grants", "budgetary", "revenue", "expenses", "tax", "intercompany",
    "treasury", "joint venture", "planning", "consolidation", "reconciliation",
    "sales", "service", "marketing", "oic", "integration", "analytics", "reporting",
    "security", "audit", "access", "governance", "redwood",
}

_RELEASE_PATTERN = re.compile(r"^\d{2}[A-D]$")  # e.g. 26A, 25D


def detect_hallucinations(data: dict, context: str = "") -> list[tuple[str, str]]:
    """
    Scan *data* for hallucination signals.
    Returns list of (field_path, reason). Empty → clean.
    """
    issues: list[tuple[str, str]] = []
    ctx = context.lower()

    # ── 1. Release version sanity ──────────────────────────────────────────
    release = (
        data.get("release_version")
        or data.get("oracle_release")
        or data.get("meta", {}).get("oracle_release", "")
    )
    if release and not _RELEASE_PATTERN.match(str(release).strip()):
        if not any(c.isdigit() for c in str(release)):
            issues.append(("release_version", f"Unrecognised release format: {release!r}"))

    # ── 2. Module name sanity ──────────────────────────────────────────────
    modules = data.get("impacted_modules") or []
    for i, mod in enumerate(modules[:20]):
        name = (mod.get("module_name") or "").lower()
        if name and len(name) > 3:
            if not any(frag in name for frag in _KNOWN_MODULE_FRAGMENTS):
                issues.append((f"impacted_modules[{i}].module_name", f"Unknown module: {name!r}"))

    # ── 3. Test case step depth ────────────────────────────────────────────
    test_cases = data.get("test_cases") or []
    shallow = [
        i for i, tc in enumerate(test_cases[:50])
        if len(tc.get("steps") or []) < 2
    ]
    if len(shallow) > max(3, len(test_cases) // 2):
        issues.append(("test_cases.steps", f"{len(shallow)}/{len(test_cases)} TCs have <2 steps"))

    # ── 4. Navigation path sanity ──────────────────────────────────────────
    for i, mod in enumerate(modules[:20]):
        for path in (mod.get("navigator_paths") or []):
            if path and ">" not in path:
                issues.append((f"impacted_modules[{i}].navigator_paths", f"Missing '>' in nav path: {path!r}"))

    return issues
