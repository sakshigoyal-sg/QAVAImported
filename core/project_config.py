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
from dataclasses import dataclass, field
from typing import Optional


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
    # Filled from UI — e.g. "For Parkview", "Parkview decided"
    custom_keywords: list[str] = field(default_factory=list)

    # Mandatory test type labels per section (Change 3)
    # Driven by module config (e.g. TC-01..TC-05 for Inventory/3PL)
    test_type_mandate: list[dict] = field(default_factory=list)

    # Integration sub-sections to expand "Integration Points" into (Change 6)
    # Driven by module config
    integration_sub_sections: list[dict] = field(default_factory=list)

    # Whether this module uses 3PL/WMS external execution
    has_3pl: bool = False


# ── Oracle Fusion Inventory Management — applies to ALL clients ────────────────
# Sections, test types, and integration structure are standard Oracle Inventory.
# Any client (Parkview, NCRV, etc.) using Oracle Fusion Inventory gets this config.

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
            "test_type": "Negative",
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

    return cfg
