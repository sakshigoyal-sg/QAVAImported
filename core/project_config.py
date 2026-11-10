"""
Project Configuration — holds client-specific test generation settings.
Pass a ProjectConfig to generate_test_cases() to get tailored output.

Built-in module-level configs define the Oracle Fusion process structure
(sections, test type mandate, integration sub-sections). These apply to
ANY client using that module.

Client-specific data (context_block, custom_keywords) is filled in at
runtime from the UI — not hardcoded per client.
"""

from __future__ import annotations
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class ProjectConfig:
    """Settings for test generation — module structure + client context."""

    # Client name shown in Excel and prompts (filled from UI)
    client_name: str = ""

    # Client-specific context prepended to every AI prompt (filled from UI)
    context_block: str = ""

    # Named process section headings — splits document by section (Change 1)
    # Driven by module config, not by client
    section_patterns: list[str] = field(default_factory=list)

    # Keywords that identify client-customisation paragraphs (Change 2)
    # Filled from UI — e.g. project-specific decision keywords
    custom_keywords: list[str] = field(default_factory=list)

    # Mandatory test type labels per section (Change 3)
    # Driven by module config (e.g. TC-01..TC-05 for Inventory/3PL)
    test_type_mandate: list[dict] = field(default_factory=list)

    # Integration sub-sections to expand "Integration Points" into (Change 6)
    # Driven by module config
    integration_sub_sections: list[dict] = field(default_factory=list)

    # Whether this module uses 3PL/WMS external execution
    has_3pl: bool = False

    # Real reference values for this client — e.g. {"Supplier": ["Acme Corp",
    # "Global Metals Inc"], "Business Unit": ["US East Ops"]}. When set, test
    # generation uses these specific values instead of inventing generic ones
    # ("ABC Corp", "Vision Operations"). Filled from UI / API, persisted per
    # client_name — see save_test_data_catalog / load_test_data_catalog below.
    test_data_catalog: dict[str, list[str]] = field(default_factory=dict)


# ── Oracle Fusion Inventory Management — applies to ALL clients ────────────────
# Sections, test types, and integration structure are standard Oracle Inventory.
# Any client using Oracle Fusion Inventory gets this config.

ORACLE_INVENTORY_CONFIG = ProjectConfig(
    has_3pl=True,

    section_patterns=[
        "Receive Load",
        "Inspect Material",
        "Put Away Loads",
        "Manage Supplier Returns",
        "Manage Receipts",
        "Manage Inventory Transactions",
        "Review Inventory Balances",
        "Define ABC Classifications",
        "Perform Cycle Counting",
        "Perform Physical Inventory Count",
        "Plan Inventory Replenishment",
        "Manage Consigned Inventory from Suppliers",
        "Manage Consigned Inventory to Customers",
        "Reserve Inventory",
        "Manage and Release Pick Waves",
        "Pick Loads",
        "Capture Shipping Costs",
        "Process and Confirm Shipments",
        "Communicate Shipping Messages",
        "Integration Points",
        "Security Roles",
        "Potential Functional Extensions",
    ],

    test_type_mandate=[
        {
            "code": "TC-01",
            "name": "Happy Path",
            "test_type": "Positive",
            "description": "Standard successful execution — all fields valid, authorised role, full flow to completion",
        },
        {
            "code": "TC-02",
            "name": "3PL/WMS Integration Path",
            "test_type": "Integration",
            "description": "Execution performed by external 3PL/WMS — only confirmation interfaced back to Oracle. Verify Oracle receives and processes the confirmation correctly.",
        },
        {
            "code": "TC-03",
            "name": "Manual Fallback",
            "test_type": "Positive",
            "description": "When 3PL cannot integrate, transactions executed manually in Oracle Inventory by warehouse user. All steps done in Oracle UI directly.",
        },
        {
            "code": "TC-04",
            "name": "Exception / Error Path",
            "test_type": "Validation",
            "description": "Partial receipt, lock code applied, quality rejection, serial number mismatch, or system fault. Verify Oracle shows correct error and allows correction.",
        },
        {
            "code": "TC-05",
            "name": "Boundary Condition",
            "test_type": "Boundary",
            "description": "Minimum quantity (zero/1), partial LPN, COO mismatch, zero stock scenario, max serial range.",
        },
    ],

    integration_sub_sections=[
        {"id": "INT-01", "name": "Outbound Shipment Request",
         "description": "Outbound Shipment Request sent from Oracle Inventory to 3PL/WMS"},
        {"id": "INT-02", "name": "Receipt Advice",
         "description": "Receipt Advice sent from Oracle Inventory to 3PL/WMS"},
        {"id": "INT-03", "name": "Receipt Confirmation",
         "description": "Receipt Confirmation received from 3PL/WMS back to Oracle"},
        {"id": "INT-04", "name": "Shipment Confirmation",
         "description": "Shipment Confirmation received from 3PL/WMS back to Oracle"},
        {"id": "INT-05", "name": "Inventory Balance Reconciliation",
         "description": "Inventory Balance reconciliation via spreadsheet interface"},
        {"id": "INT-06", "name": "Error Correction",
         "description": "Resend of rejected shipment request lines"},
        {"id": "INT-07", "name": "Contract Manufacturer Integration",
         "description": "Contract Manufacturer inbound/outbound integration (same flow as 3PL)"},
        {"id": "INT-08", "name": "Pallet/Box Serial Derivation",
         "description": "Pallet/Box to serial number derivation via PaaS lookup table"},
    ],
)


# ── Module registry — maps Oracle module names to their base config ────────────

_MODULE_CONFIGS: dict[str, ProjectConfig] = {
    "inventory": ORACLE_INVENTORY_CONFIG,
    "inventory management": ORACLE_INVENTORY_CONFIG,
    "scm": ORACLE_INVENTORY_CONFIG,
    "supply chain": ORACLE_INVENTORY_CONFIG,
    "warehouse": ORACLE_INVENTORY_CONFIG,
    "wms": ORACLE_INVENTORY_CONFIG,
}


def get_config_for_module(module: str) -> Optional[ProjectConfig]:
    """
    Return the base ProjectConfig for an Oracle module.
    Returns None if no module-specific config exists (falls back to standard generation).
    """
    return _MODULE_CONFIGS.get((module or "").lower().strip())


def build_client_config(
    client_name: str,
    module: str,
    context_block: str = "",
    custom_keywords: list[str] = None,
    include_test_data_catalog: bool = False,
) -> ProjectConfig:
    """
    Build a ProjectConfig for a specific client + module combination.
    Starts from the module base config (sections, mandate, integrations)
    then overlays the client-specific context and keywords.

    This is what gets called at runtime from the upload endpoint.
    """
    import copy
    base = get_config_for_module(module)
    if base:
        cfg = copy.deepcopy(base)
    else:
        cfg = ProjectConfig()

    cfg.client_name = client_name
    if context_block:
        cfg.context_block = context_block
    if custom_keywords:
        cfg.custom_keywords = custom_keywords
    # VAPT-009: fail closed — the catalog is loaded only when the caller passes
    # include_test_data_catalog=True after checking that the
    # requesting user is authorised for this client_name's catalog
    # (app.py::_catalog_access_allowed); client_name alone is a free-text claim.
    if client_name and include_test_data_catalog:
        catalog = load_test_data_catalog(client_name)
        if catalog:
            cfg.test_data_catalog = catalog

    return cfg


# ── Per-client test data catalog ────────────────────────────────────────────
# File-based, same pattern as other lightweight per-entity JSON stores in this
# codebase (data/discovered_agents_<release>.json, release_ingestion_state.json).

_CATALOG_DIR = Path(__file__).parent.parent / "data" / "test_data_catalogs"


def _catalog_path(client_name: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in client_name.strip())[:80]
    return _CATALOG_DIR / f"{safe or 'default'}.json"


def _catalog_owner_path(client_name: str) -> Path:
    return _catalog_path(client_name).with_suffix(".owner.json")


def get_test_data_catalog_owner(client_name: str) -> Optional[dict]:
    """VAPT-009: the ownership record written when the catalog was first
    created — {"creator_user_id", "org_id", "client_name", "created_at"} — or
    None (no catalog yet, or a legacy catalog saved before ownership existed).
    Shares _catalog_path's storage key, so names that normalise to the same
    file share one owner record (a collision cannot bypass ownership)."""
    path = _catalog_owner_path(client_name)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else None
    except Exception as e:
        logger.warning("Unreadable test data catalog owner record for '%s': %s", client_name, e)
        return {"creator_user_id": None, "org_id": None, "unreadable": True}   # fail closed


def test_data_catalog_exists(client_name: str) -> bool:
    return _catalog_path(client_name).exists()


def save_test_data_catalog(client_name: str, catalog: dict[str, list[str]],
                           owner: Optional[dict] = None) -> None:
    """Persist a client's reference-value catalog. Overwrites any existing one.

    `owner` ({"creator_user_id", "org_id"}) is recorded only when no ownership
    record exists yet, i.e. on first creation; later writes never change it."""
    if not client_name.strip():
        raise ValueError("client_name is required to save a test data catalog")
    _CATALOG_DIR.mkdir(parents=True, exist_ok=True)
    if owner is not None and get_test_data_catalog_owner(client_name) is None:
        from datetime import datetime, timezone
        _catalog_owner_path(client_name).write_text(json.dumps({
            "creator_user_id": owner.get("creator_user_id"),
            "org_id": owner.get("org_id"),
            "client_name": client_name.strip(),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }, indent=2))
    clean = {
        str(field).strip(): [str(v).strip() for v in values if str(v).strip()]
        for field, values in (catalog or {}).items()
        if str(field).strip() and values
    }
    _catalog_path(client_name).write_text(json.dumps(clean, indent=2))
    logger.info("Test data catalog saved for client '%s': %d field(s)", client_name, len(clean))


def load_test_data_catalog(client_name: str) -> dict[str, list[str]]:
    """Return a client's saved catalog, or {} if none exists."""
    path = _catalog_path(client_name)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except Exception as e:
        logger.warning("Failed to load test data catalog for '%s': %s", client_name, e)
        return {}


def delete_test_data_catalog(client_name: str) -> bool:
    path = _catalog_path(client_name)
    owner_path = _catalog_owner_path(client_name)
    if owner_path.exists():
        owner_path.unlink()
    if path.exists():
        path.unlink()
        return True
    return False


# ── Per-project presentation display fields (Phase 5) ───────────────────────
# copilot_projects has no oracle_release/environment/test_cycle columns (and
# adding them there would be a schema change for what is, today, only display
# text for one client-presentation account). Same file-based per-entity JSON
# pattern as the test-data catalog above, keyed by project_id instead of
# client_name — the single source every screen (Command Center header,
# Automation Dashboard hero, Release Assurance) reads through, so none of them
# can independently drift from another (see Phase 5 plan §16).

_PRESENTATION_DIR = Path(__file__).parent.parent / "data" / "project_presentation"


def _presentation_path(project_id: int) -> Path:
    return _PRESENTATION_DIR / f"{int(project_id)}.json"


def save_presentation_config(project_id: int, config: dict) -> None:
    """config keys: application, release, test_cycle, environment,
    latest_release_assessment_job_id (any subset — merges onto the existing
    file rather than requiring every key every call)."""
    _PRESENTATION_DIR.mkdir(parents=True, exist_ok=True)
    existing = load_presentation_config(project_id)
    existing.update({k: v for k, v in (config or {}).items() if v is not None})
    _presentation_path(project_id).write_text(json.dumps(existing, indent=2))
    logger.info("Presentation config saved for project %s: %s", project_id, list(existing.keys()))


def load_presentation_config(project_id: int) -> dict:
    """Returns {} (never raises) when no presentation config has been saved for
    this project — callers should fall back to neutral placeholders, not crash,
    since most projects never opt into this display layer."""
    path = _presentation_path(project_id)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except Exception as e:
        logger.warning("Failed to load presentation config for project %s: %s", project_id, e)
        return {}


def build_catalog_prompt_block(catalog: dict[str, list[str]]) -> str:
    """Render a client's catalog as an instruction block for the generation prompt."""
    if not catalog:
        return ""
    lines = [
        "\n\nCLIENT TEST DATA CATALOG (use these ACTUAL values instead of inventing "
        "generic placeholders — every test_data value for a listed field must come "
        "from this catalog, cycling through the values across test cases):"
    ]
    for field_name, values in catalog.items():
        lines.append(f"  - {field_name}: {', '.join(values[:15])}")
    return "\n".join(lines)
