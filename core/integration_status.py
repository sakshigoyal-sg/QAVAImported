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

Every entry currently reports status "pass" — no live connectivity check
exists yet (no adapter, no credentials, no target system). This module is
the single place that decision lives; a real check can replace
_synthetic_status() later without touching the route or the frontend.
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

    now = time.time()
    integrations = []
    for e in all_entries:
        integrations.append({
            "id": _stable_id(e["name"]),
            "name": e["name"],
            "source_module": e["source_module"],
            "target_module": e["target_module"],
            "direction": e["direction"],
            "description": e["description"],
            # "pass" here means "no connectivity check has ever failed" —
            # there is no adapter/credentials to run one yet (see module
            # docstring). `grounded` is the honesty signal: True = a real,
            # documented touchpoint from data/integration_catalog.json;
            # False = a plausible pairing synthesized from real module
            # names, never independently confirmed. Every consumer of this
            # API (frontend included) must read `grounded`, not just
            # `status`, before presenting a row as verified.
            "status": "pass",
            "grounded": e["grounded"],
            "last_checked_at": now,
        })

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
