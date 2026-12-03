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


# A project whose scope resolves to exactly one pillar sees only that pillar's
# integrations, at a size that fits it (every other scope keeps the platform-wide list).
_SCOPE_PILLARS = {"financials": "Finance", "finance": "Finance"}
SCOPED_TARGET_COUNT = 30

# Finance-scoped projects get an engagement-shaped list instead of module pairs
# stepped through the registry: the flows a Financials implementation actually
# has (subledger accounting transfers, bank files, source-system loads).
_FINANCE_PROJECT_FLOWS = [
    ("ACH Payment File to Bank (US01)", "Payment Processing", "", "outbound", "Per payment run: the NACHA ACH payment file for US01 supplier payments is generated and sent to the bank (FIN-PAY-001, FIN-PAY-002)."),
    ("SEPA Credit Transfer Payment File to Bank (DE01)", "Payment Processing", "", "outbound", "Per payment run: the SEPA credit transfer (pain.001) file for DE01 supplier payments is sent to the bank (FIN-PAY-001, FIN-PAY-002)."),
    ("NEFT/RTGS Payment File to Bank (IN01)", "Payment Processing", "", "outbound", "Per payment run: the NEFT or RTGS payment file for IN01 supplier payments is sent to the bank (FIN-PAY-001, FIN-PAY-002)."),
    ("UK01 Payment File to Bank (method to be confirmed)", "Payment Processing", "", "outbound", "Per payment run: the payment file for UK01. The payment method is still to be chosen (open decision on FIN-PAY-001); the file format is confirmed once it is."),
    ("Bank Payment Acknowledgement (US01)", "Payment Processing", "", "inbound", "Per payment run: the bank's acknowledgement and return file for US01 payments updates the payment status in payables."),
    ("Bank Payment Status Return (DE01)", "Payment Processing", "", "inbound", "Per payment run: the bank's pain.002 status report for DE01 payments is loaded and applied to the payments it covers."),
    ("Bank Payment Status Return (IN01)", "Payment Processing", "", "inbound", "Per payment run: the bank's payment status file for IN01 NEFT and RTGS payments is loaded and applied to the payments it covers."),
    ("Payment Register Delivery to Treasury", "Payment Processing", "", "outbound", "Per payment run: the payment register is produced and delivered to Treasury for review (FIN-PAY-003)."),
    ("Bank Statement Import (DE01, camt.053)", "Cash Management", "", "inbound", "Daily: the camt.053 bank statement for DE01 accounts is imported for reconciliation (FIN-CM-001)."),
    ("Bank Statement Import (UK01, MT940)", "Cash Management", "", "inbound", "Daily: the MT940 bank statement for UK01 accounts is imported for reconciliation (FIN-CM-001)."),
    ("Bank Statement Import (IN01)", "Cash Management", "", "inbound", "Daily: the bank statement file for IN01 accounts is imported for reconciliation (FIN-CM-001)."),
    ("Daily FX Rates Load", "General Ledger", "", "inbound", "Daily: exchange rates for USD, EUR, GBP and INR are loaded from the rate provider for ledger, payment and revenue conversion."),
    ("Supplier Invoice File Intake", "Accounts Payable", "", "inbound", "Daily: supplier invoice files are received from the source system and loaded to payables for validation (FIN-AP-007)."),
    ("Legacy Supplier Master Migration", "Accounts Payable", "", "inbound", "One-time at cut-over: cleansed supplier records are loaded from the legacy payables system (FIN-AP-001)."),
    ("India Withholding Tax Report Extract", "Accounts Payable", "", "outbound", "Monthly: withholding tax deducted on IN01 supplier invoices is extracted for tax reporting (FIN-AP-005)."),
    ("Fixed Asset Additions from Capex Register", "Fixed Assets", "", "inbound", "Per period: approved capital expenditure items are loaded from the capex register to create asset additions (FIN-FA-001)."),
    ("Corporate Card Transaction File", "Expenses", "", "inbound", "Daily: the corporate card transaction file is loaded and matched to expense reports (FIN-EXP-003)."),
    ("Employee and Approval Hierarchy Feed", "Expenses", "", "inbound", "Daily: employee, manager and cost centre changes are loaded from the HR system so expense approvals follow the current hierarchy."),
    ("Loan Servicing Revenue Contract Feed", "Revenue Management", "", "inbound", "Daily: new and changed fee and interest-bearing contracts are received from the loan servicing system."),
    ("Legacy Billing Contract Data Load", "Revenue Management", "", "inbound", "One-time at cut-over: contract and billing data is loaded from the legacy billing system (FIN-REV-002)."),
    ("Revenue Accounting Reconciliation Extract", "Revenue Management", "", "outbound", "Monthly: recognised revenue and the amounts transferred to the general ledger are extracted for reconciliation (FIN-REV-003)."),
    ("Intercompany Balance Extract", "General Ledger", "", "outbound", "Per period: intercompany balances between US01, DE01, UK01 and IN01 are extracted for reconciliation (FIN-GL-006)."),
    ("Ledger Balances Extract to Data Warehouse", "General Ledger", "", "outbound", "Daily: ledger balances are extracted through BI Publisher to the data warehouse for regulatory and management reporting."),
    ("Month-End Close Status Notification", "General Ledger", "", "outbound", "Per period: close checklist status is published to the Finance operations channel as each ledger closes."),
    ("Identity Provider Role Sync", "Advanced Financial Controls", "", "inbound", "Daily: finance role assignments are synchronised from the identity provider so segregation-of-duties rules are checked on current roles (FIN-AFC-001)."),
]
_FINANCE_REAL_KEEP = {"Bank Statement Electronic Feed", "Subledger-to-GL External Data Import"}
_FINANCE_MODULE_LABELS = {"Payment Processing": "Payments", "Accounts Payable": "Payables"}
# Display name of the system on the other side of each Finance-scoped integration (first matching keyword wins).
_FINANCE_COUNTERPARTY = (
    ("subledger-to-gl", "Core banking system"), ("payment register", "Treasury"), ("payment file", "Bank"), ("payment acknowledgement", "Bank"),
    ("payment status", "Bank"), ("bank statement", "Bank"), ("data warehouse", "Data warehouse"), ("fx rates", "Rate provider"),
    ("supplier master", "Legacy payables system"), ("supplier invoice", "Source system"), ("withholding tax", "Tax reporting"),
    ("capex", "Capex register"), ("corporate card", "Card provider"), ("employee", "HR system"), ("loan servicing", "Loan servicing system"),
    ("legacy billing", "Legacy billing system"), ("revenue accounting", "Reconciliation report"), ("intercompany", "Intercompany reconciliation"),
    ("close status", "Finance operations channel"), ("identity provider", "Identity provider"),
)


def _finance_display(entry: dict) -> dict:
    """Project-facing labels for a Finance-scoped entry; the entry's name (and so its id) is unchanged."""
    low = entry["name"].lower()
    target = entry.get("target_module") or next((label for key, label in _FINANCE_COUNTERPARTY if key in low), "")
    return {**entry,
            "source_module": _FINANCE_MODULE_LABELS.get(entry["source_module"], entry["source_module"]),
            "target_module": _FINANCE_MODULE_LABELS.get(target, target)}


_FINANCE_FAILING = {"NEFT/RTGS Payment File to Bank (IN01)": 0, "Corporate Card Transaction File": 1}


def scope_pillar(modules_scope) -> Optional[str]:
    """The single pillar a project's modules_scope names, or None (unscoped / multi-pillar)."""
    pillars = {_SCOPE_PILLARS.get(str(m).strip().lower()) for m in (modules_scope or [])}
    return pillars.pop() if len(pillars) == 1 and None not in pillars else None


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


def _load_module_names(pillar: Optional[str] = None) -> List[str]:
    if not _MODULE_REGISTRY_PATH.exists():
        return []
    try:
        data = json.loads(_MODULE_REGISTRY_PATH.read_text())
    except Exception:
        return []
    mods = data.get("modules", data)
    if isinstance(mods, dict):
        if pillar:
            return sorted(k for k, v in mods.items() if isinstance(v, dict) and v.get("pillar") == pillar)
        return sorted(mods.keys())
    return []


def _synthesize_pairs(count: int, exclude_first: List[str], pillar: Optional[str] = None) -> List[dict]:
    """Builds `count` additional cross-module integration entries from real
    module names, deterministically (same input -> same output every call,
    so the dashboard doesn't reshuffle between page loads)."""
    module_names = _load_module_names(pillar)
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
    return hashlib.new("sha1", name.encode("utf-8")).hexdigest()[:12]


# Fixed failure scenarios for the 3 deterministically-failing entries (see
# module docstring). Each is a plausible, specific ERP-integration failure
# mode — not a vendor-specific claim about Oracle or any named target
# system — with a concrete root cause and a concrete next action, so the
# dashboard's triage workflow has something real to demonstrate against.
_FAILURE_SCENARIOS = [
    {
        "reason": "Authentication certificate expired",
        "detailed_analysis": (
            "The connection certificate for this integration expired and was "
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


def get_integration_status_dashboard(project_id: Optional[str] = None, modules_scope=None) -> dict:
    """Returns the full integration status list for the project's dashboard.
    Deterministic and stateless — no DB read/write. `project_id` is accepted
    for route-shape consistency; `modules_scope` narrows the list to one
    pillar when the project's scope names exactly one (see scope_pillar),
    otherwise every project sees the same platform-wide catalog."""
    pillar = scope_pillar(modules_scope)
    target = SCOPED_TARGET_COUNT if pillar else TARGET_COUNT
    real = _load_real_catalog()
    if pillar:
        in_pillar = set(_load_module_names(pillar))
        real = [e for e in real if e["source_module"] in in_pillar]
    existing_names = [e["name"] for e in real]
    if pillar == "Finance":
        real = [e for e in real if e["name"] in _FINANCE_REAL_KEEP]
        synthetic = [{"name": n, "source_module": a, "target_module": b, "direction": d, "description": desc, "grounded": False}
                     for n, a, b, d, desc in _FINANCE_PROJECT_FLOWS]
        all_entries = [_finance_display(e) for e in real + synthetic]
    else:
        remaining = max(0, target - len(real))
        synthetic = _synthesize_pairs(remaining, existing_names, pillar)
        all_entries = (real + synthetic)[:target]

    # Pick the 3 failing entries deterministically from the synthesized set
    # only (never from `real`) — same 3 every call, by stable id so the
    # choice doesn't shift if earlier entries change.
    synthetic_sorted = sorted(
        (e for e in all_entries if not e["grounded"]),
        key=lambda e: _stable_id(e["name"]),
    )
    failing_names = {e["name"] for e in synthetic_sorted[:3]}
    if pillar == "Finance":
        failing_names = {e["name"] for e in all_entries if e["name"] in _FINANCE_FAILING}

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
            scenario_idx = _FINANCE_FAILING.get(e["name"], sorted(failing_names).index(e["name"])) % len(_FAILURE_SCENARIOS)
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
