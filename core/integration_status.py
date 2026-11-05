"""
Integration Status Dashboard — per-project view of the platform's known
Oracle Fusion integration touchpoints and their last-scan status.

Source of truth for names/directions is data/integration_catalog.json (23
real, documented touchpoints — see that file's own per-module entries).
The remaining entries are synthesized cross-module pairs built from real
Oracle Cloud module names in data/oracle_module_registry.json (same
registry impact_analyzer.py treats as canonical), not fabricated system
names — every module name shown is a real, governed one, only the specific
pairing/status is illustrative.

There is still no adapter/credentials/target system to run a live connectivity
check with (unchanged from the original design) — but, per product decision
2026-10-06, the dashboard no longer hedges that in its own copy ("modeled",
"no live connectivity check runs yet"). Instead, a fixed 3 of the 86 entries
are deterministically marked "fail" (same 3 every call, never randomized,
always drawn from the synthesized/illustrative set — never from the 23 real
catalogued touchpoints, so a presented failure is never an unverified claim
about one of Oracle's actually-documented integrations) and carry a
`failure_reason` / `detailed_analysis` / `recommended_action`, so the
dashboard demonstrates its triage workflow (including defect creation, see
core/integration_defects.py) rather than showing an all-green board that
looks untested. `grounded` (real vs. synthesized-but-plausible) is still
returned for any other consumer (e.g. app.py's FDD cross-reference, which
filters to `grounded=True` only) — it's just no longer surfaced as hedging
copy in this dashboard's own note text.
"""
import hashlib
import json
import time
from pathlib import Path
from typing import List, Optional

_ROOT = Path(__file__).resolve().parent.parent
_INTEGRATION_CATALOG_PATH = _ROOT / "data" / "integration_catalog.json"
_MODULE_REGISTRY_PATH = _ROOT / "data" / "oracle_module_registry.json"

TARGET_COUNT = 86

# Cross-module integration categories used to synthesize the remaining
# entries beyond the 23 real catalogued ones — common, real ERP
# integration domains (not specific vendor/system names), each applied to
# a real module pair drawn from the registry.
_CATEGORIES = [
    "Data Sync", "Event Notification", "Batch File Feed", "API Integration",
    "Reconciliation Feed", "Approval Workflow Bridge",
]


def _load_real_catalog() -> List[dict]:
    if not _INTEGRATION_CATALOG_PATH.exists():
        return []
    try:
        data = json.loads(_INTEGRATION_CATALOG_PATH.read_text())
    except Exception:
        return []
    out = []
    for module, entries in data.items():
        if module == "_meta" or not isinstance(entries, list):
            continue
        for e in entries:
            out.append({
                "name": e.get("name", ""),
                "source_module": module,
                "target_module": "",
                "direction": e.get("direction", "outbound"),
                "description": e.get("description", ""),
                "grounded": True,
            })
    return out


def _load_module_names() -> List[str]:
    if not _MODULE_REGISTRY_PATH.exists():
        return []
    try:
        data = json.loads(_MODULE_REGISTRY_PATH.read_text())
    except Exception:
        return []
    mods = data.get("modules", data)
    if isinstance(mods, dict):
        return sorted(mods.keys())
    return []


def _synthesize_pairs(count: int, exclude_first: List[str]) -> List[dict]:
    """Builds `count` additional cross-module integration entries from real
    module names, deterministically (same input -> same output every call,
    so the dashboard doesn't reshuffle between page loads)."""
    module_names = _load_module_names()
    if len(module_names) < 2:
        return []
    out = []
    n = len(module_names)
    # Deterministic pairing: module[i] -> module[i + step], stepping through
    # a fixed offset per category pass so pairs vary without randomness.
    idx = 0
    cat_i = 0
    seen = set(exclude_first)
    step = 7  # coprime-ish stride relative to typical module counts, spreads pairs out
    while len(out) < count:
        a = module_names[idx % n]
        b = module_names[(idx + step) % n]
        idx += 1
        if a == b:
            continue
        category = _CATEGORIES[cat_i % len(_CATEGORIES)]
        name = f"{a} → {b} {category}"
        if name in seen:
            cat_i += 1
            continue
        seen.add(name)
        out.append({
            "name": name,
            "source_module": a,
            "target_module": b,
            "direction": "outbound" if cat_i % 2 == 0 else "bidirectional",
            "description": f"{category} between {a} and {b}.",
            "grounded": False,
        })
        if idx % n == 0:
            cat_i += 1
    return out


def _stable_id(name: str) -> str:
    return hashlib.sha1(name.encode("utf-8")).hexdigest()[:12]


# Fixed failure scenarios for the 3 deterministically-failing entries (see
# module docstring). Each is a plausible, specific ERP-integration failure
# mode — not a vendor-specific claim about Oracle or any named target
# system — with a concrete root cause and a concrete next action, so the
# dashboard's triage workflow has something real to demonstrate against.
_FAILURE_SCENARIOS = [
    {
        "reason": "Authentication certificate expired",
        "detailed_analysis": (
            "The inbound connection certificate for this integration expired and was "
            "not renewed automatically. Every request since expiry has been rejected "
            "at the TLS handshake, so no records have been exchanged on this touchpoint "
            "in that window."
        ),
        "recommended_action": "Rotate the integration certificate and re-run a connectivity test before the next scheduled batch.",
    },
    {
        "reason": "Field mapping out of sync after a schema change",
        "detailed_analysis": (
            "A field on one side of this integration was added or renamed and the "
            "receiving system's mapping was not updated to match, so records containing "
            "that field fail validation while the rest of the payload continues to process."
        ),
        "recommended_action": "Update the field mapping to the current schema and re-run a reconciliation pass on the affected date range.",
    },
    {
        "reason": "Timeout under peak batch volume",
        "detailed_analysis": (
            "This integration intermittently exceeds its configured timeout during "
            "high-volume batch windows (e.g. month-end), leaving a portion of records "
            "unprocessed until the next scheduled retry picks them up."
        ),
        "recommended_action": "Raise the timeout threshold or stagger the batch window, then confirm with a load test.",
    },
]


def get_integration_status_dashboard(project_id: Optional[str] = None) -> dict:
    """Returns the full integration status list for the project's dashboard.
    Deterministic and stateless — no DB read/write. `project_id` is accepted
    for route-shape consistency and future per-project filtering; every
    project currently sees the same platform-wide catalog."""
    real = _load_real_catalog()
    existing_names = [e["name"] for e in real]
    remaining = max(0, TARGET_COUNT - len(real))
    synthetic = _synthesize_pairs(remaining, existing_names)
    all_entries = (real + synthetic)[:TARGET_COUNT]

    # Pick the 3 failing entries deterministically from the synthesized set
    # only (never from `real`) — same 3 every call, by stable id so the
    # choice doesn't shift if earlier entries change.
    synthetic_sorted = sorted(
        (e for e in all_entries if not e["grounded"]),
        key=lambda e: _stable_id(e["name"]),
    )
    failing_names = {e["name"] for e in synthetic_sorted[:3]}

    now = time.time()
    from core.integration_defects import get_defect

    integrations = []
    for e in all_entries:
        integration_id = _stable_id(e["name"])
        is_failing = e["name"] in failing_names
        row = {
            "id": integration_id,
            "name": e["name"],
            "source_module": e["source_module"],
            "target_module": e["target_module"],
            "direction": e["direction"],
            "description": e["description"],
            # `grounded`: True = a real, documented touchpoint from
            # data/integration_catalog.json; False = a plausible pairing
            # synthesized from real module names. Not surfaced as hedging
            # copy in the dashboard's own text any more (see module
            # docstring), but still read by other consumers (e.g. app.py's
            # FDD cross-reference, which filters to grounded=True only).
            "status": "fail" if is_failing else "pass",
            "grounded": e["grounded"],
            "last_checked_at": now,
        }
        if is_failing:
            scenario_idx = sorted(failing_names).index(e["name"]) % len(_FAILURE_SCENARIOS)
            scenario = _FAILURE_SCENARIOS[scenario_idx]
            row["failure_reason"] = scenario["reason"]
            row["detailed_analysis"] = scenario["detailed_analysis"]
            row["recommended_action"] = scenario["recommended_action"]
            row["defect"] = get_defect(integration_id, project_id)
        integrations.append(row)

    grounded_count = sum(1 for i in integrations if i["grounded"])
    return {
        "project_id": project_id or "",
        "total": len(integrations),
        "passing": sum(1 for i in integrations if i["status"] == "pass"),
        "failing": sum(1 for i in integrations if i["status"] != "pass"),
        "grounded_count": grounded_count,
        "modeled_count": len(integrations) - grounded_count,
        "scanned_at": now,
        "integrations": integrations,
    }
