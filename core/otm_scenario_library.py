"""
Wave 3 Packet 1C — Governed OTM Scenario Library registration (correction pass).

Registers the frozen 28-scenario OTM Scenario Library content baseline (Packet 1B,
normalized this session) plus its 10-step conceptual journey as a
governed reference collection. Adds, on top of the first draft of this
packet: scenario titles + resolved Oracle source snapshots, project-scoped
journey drafts (add/remove/replace/reorder/reset), concurrency-safe
idempotent registration, controlled admin rollback, full-replacement (never
merge) overlay writes, and strict overlay validation.

Isolation guarantee (extends, never touches, Packet 1A's guarantees):
  - `otm_scenario_library_scenarios.canonical_id` is a POINTER (an OTM-prefixed string,
    e.g. "OTM-ORD-001") onto rows already ingested by
    scripts/ingest_otm_design_reference_library.py into kb_tc_index with
    content_class='DESIGN_REFERENCE'. Nothing here ever INSERTs into
    kb_tc_index, changes content_class, or touches eligibility_status.
    `title`/`oracle_source_*` columns are a SNAPSHOT resolved from
    kb_tc_index.oracle_source_refs at registration time — never a live
    join, never a copy of step content, just the citation, frozen alongside
    a `source_snapshot_hash` so drift from the design-reference library is
    detectable rather than silently reflected.
  - Nothing in this module is executable. is_scenario_executable()
    always returns False, regardless of automation_design_classification.
    No execute/run route exists anywhere in this packet.
  - The global collection (otm_scenario_library_collections/otm_scenario_library_scenarios/
    otm_scenario_library_journey_steps) is immutable once REGISTERED — no function in
    this module ever UPDATEs those rows. Project customization lives
    entirely in otm_scenario_library_project_journey_drafts, a separate table.
  - Every project-scoped read/write (overlay AND journey draft) is scoped
    by project_id in its WHERE/UNIQUE clause (structural isolation); the
    app.py route layer independently checks project ownership/visibility
    before calling in, matching core/automation_flow_engine.py's pattern.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import sqlite3
import time
import urllib.parse
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

import aiosqlite

from core.audit import AuditEvent, audit_log
from core.repository import DatabaseDomain, router as _repo

COLLECTION_KEY = "otm_global_3pl_operations"

SOURCE_MATURITY_VALUES = frozenset({"DESIGN_ONLY", "SOURCE_VERIFIED"})
AI_REVIEW_STATUS_VALUES = frozenset({
    "AI_FUNCTIONAL_REVIEWED", "BLOCKED_NEEDS_EVIDENCE", "ENVIRONMENT_MAPPING_REQUIRED",
})
AUTOMATION_CLASSIFICATION_VALUES = frozenset({
    "AUTOMATION_DESIGN_CANDIDATE", "ENVIRONMENT_MAPPING_REQUIRED",
    "SPLIT_SCOPE", "NOT_A_CANDIDATE", "BLOCKED_NEEDS_EVIDENCE",
})
EXPECTED_CLASSIFICATION_TOTALS = {
    "AUTOMATION_DESIGN_CANDIDATE": 20,
    "ENVIRONMENT_MAPPING_REQUIRED": 4,
    "SPLIT_SCOPE": 2,
    "BLOCKED_NEEDS_EVIDENCE": 2,
    "NOT_A_CANDIDATE": 0,
}

JOURNEY_STATUS = ("CONCEPTUAL_JOURNEY", "NOT_EXECUTABLE", "ENVIRONMENT_MAPPING_REQUIRED")
STEP_TYPE_VALUES = frozenset({"SCENARIO", "ORCHESTRATION_ONLY"})
LINK_STEP_KEY = "LINK-STEP-01"

# Organization-administrator policy for project-scoped scenario-library data (overlay +
# journey draft): READ follows the platform's existing org-visibility rule
# (core.database.get_project_for_user — org_admin sees any same-org
# project), WRITE stays owner-only, matching every other project-scoped
# mutation in this codebase (automation_flow_engine.create_initial_draft,
# environment_profiles). super_admin bypasses both, also matching platform
# policy elsewhere. This module does not enforce this itself (no request
# context — see class docstrings below); the app.py route layer does, and
# tests/test_otm_scenario_library.py proves both layers.
ORG_ADMIN_CAN_EDIT_PROJECT_OVERLAY = False

# ── Allowed project-overlay fields (structural allowlist — an unknown key
# is rejected rather than silently stored, so a caller typo never becomes a
# permanent, unreferenced field). AUTH_PROFILE is a REFERENCE IDENTIFIER
# ONLY (e.g. "profile-3") — never a credential; app.py's Pydantic validator
# additionally rejects secret-shaped values for every field. ─────────────
ALLOWED_OVERLAY_FIELDS = frozenset({
    "source_system", "integration_protocol", "schema_version", "auth_profile",
    "origin_location_gid", "dest_location_gid", "order_base_type", "order_release_type",
    "equipment_group", "itinerary_id", "rate_offering_id", "rate_record_id",
    "service_provider", "tender_method",
    "carrier_user", "planner_user",
    "event_group", "quick_code", "status_group", "status_code",
    "invoice_rule", "match_rule_profile", "approval_rule",
    "currency", "cost_type",
})

# ── Canonical overlay-value validation — shared by save_project_overlay()
# below AND app.py's OtmScenarioLibraryOverlayUpdate Pydantic model, so a direct
# internal caller can never bypass the rules enforced at the HTTP boundary
# (a prior draft had the same limits duplicated in app.py only). ─────────
OVERLAY_MAX_VALUE_LEN = 200
OVERLAY_MAX_PAYLOAD_BYTES = 4000
_OVERLAY_SECRET_PATTERNS = (
    re.compile(r"(?i)bearer\s+\S+"),
    re.compile(r"(?i)^sk-[a-z0-9_-]{8,}"),
    re.compile(r"^ey[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}"),  # JWT-shaped
    re.compile(r"(?i)(password|passwd|secret|api[_-]?key|access[_-]?token)\s*[:=]"),
)

# ── Canonical Oracle source-URL trust check — used both at registration
# time (filters what gets snapshotted as "primary") and is re-derivable at
# read time for anything not already snapshotted. A lookalike host like
# "docs.oracle.com.attacker.example" is rejected by EXACT hostname
# equality against this allowlist, never substring/suffix matching. ─────
TRUSTED_ORACLE_HOSTNAMES = frozenset({"docs.oracle.com"})
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")


class InvalidScenarioLibraryContentError(ValueError):
    pass


class ScenarioLibraryConflictError(ValueError):
    """A collection_key is already REGISTERED under a DIFFERENT content
    hash — refuses to silently overwrite the frozen baseline."""


class OverlayValidationError(ValueError):
    pass


class DraftRevisionConflictError(ValueError):
    """The caller's expected_revision no longer matches the stored draft's
    current revision — someone else's mutation landed first. Never a data
    loss: the caller's change was simply never applied; the route layer
    maps this to HTTP 409 and the frontend reloads the latest draft."""


def validate_oracle_source_url(url: Optional[str]) -> dict:
    """Canonical trust check for a single Oracle source URL. Returns
    {"trusted": bool, "reason": str} — never raises, since an untrusted or
    malformed URL from ingested content is a data-quality finding to
    record and act on, not a fatal error to catch. A URL is trusted only
    if it is HTTPS, an absolute URL, carries no embedded username/
    password, contains no control characters, and its hostname is EXACTLY
    one of TRUSTED_ORACLE_HOSTNAMES (never a prefix/suffix/substring
    match, which is what makes a lookalike host like
    "docs.oracle.com.attacker.example" or "evil-docs.oracle.com" safe to
    reject)."""
    if not url or not isinstance(url, str):
        return {"trusted": False, "reason": "missing"}
    if _CONTROL_CHAR_RE.search(url):
        return {"trusted": False, "reason": "control characters in URL"}
    try:
        parsed = urllib.parse.urlsplit(url)
        hostname = parsed.hostname  # triggers parsing of the authority; can raise on malformed IPv6 etc.
    except (ValueError, UnicodeError):
        return {"trusted": False, "reason": "malformed URL"}
    if not parsed.scheme or not parsed.netloc:
        return {"trusted": False, "reason": "not an absolute URL"}
    if parsed.scheme.lower() != "https":
        return {"trusted": False, "reason": f"scheme {parsed.scheme!r} is not https"}
    if parsed.username or parsed.password:
        return {"trusted": False, "reason": "URL contains embedded credentials"}
    hostname = (hostname or "").lower()
    if hostname not in TRUSTED_ORACLE_HOSTNAMES:
        return {"trusted": False, "reason": f"hostname {hostname!r} is not an allowlisted Oracle host"}
    return {"trusted": True, "reason": "ok"}


def validate_overlay_strict(overlay: dict) -> dict:
    """The single canonical overlay-validation implementation. Rejects
    unknown fields, non-string values (including bool/list/dict — Python's
    bool is a subclass of int, never of str, so it is caught by the
    isinstance(str) check below same as any other non-string), trims
    whitespace, drops blank/None values (full-replacement "clear" signal),
    enforces OVERLAY_MAX_VALUE_LEN per value and OVERLAY_MAX_PAYLOAD_BYTES
    total (measured with len(value.encode('utf-8')) — BYTE length, not
    character count, so multi-byte values can't smuggle past a
    character-count cap), rejects secret-shaped values, and validates/
    normalizes currency as a 3-letter code. Returns a cleaned dict or
    raises OverlayValidationError. Called by BOTH save_project_overlay()
    below and app.py's OtmScenarioLibraryOverlayUpdate Pydantic validator — the
    single source of truth for these rules."""
    if not isinstance(overlay, dict):
        raise OverlayValidationError("overlay must be an object")

    cleaned: dict = {}
    total_bytes = 0
    for key, val in overlay.items():
        if key not in ALLOWED_OVERLAY_FIELDS:
            raise OverlayValidationError(f"unknown overlay field: {key}")
        if val is None:
            continue  # explicit null == clear this field
        if isinstance(val, bool) or isinstance(val, (list, dict)):
            raise OverlayValidationError(f"overlay field {key!r} must be a plain string, not {type(val).__name__}")
        if not isinstance(val, str):
            raise OverlayValidationError(f"overlay field {key!r} must be a string")
        val = val.strip()
        if not val:
            continue  # blank == clear this field
        if len(val) > OVERLAY_MAX_VALUE_LEN:
            raise OverlayValidationError(f"overlay field {key!r} exceeds {OVERLAY_MAX_VALUE_LEN} characters")
        for pat in _OVERLAY_SECRET_PATTERNS:
            if pat.search(val):
                raise OverlayValidationError(
                    f"overlay field {key!r} looks like it may contain a credential or token — rejected. "
                    f"auth_profile must be a reference identifier only, never a credential."
                )
        if key == "currency":
            if not re.fullmatch(r"[A-Za-z]{3}", val):
                raise OverlayValidationError("currency must be a 3-letter code")
            val = val.upper()
        total_bytes += len(key.encode("utf-8")) + len(val.encode("utf-8"))
        cleaned[key] = val

    if total_bytes > OVERLAY_MAX_PAYLOAD_BYTES:
        raise OverlayValidationError(f"overlay payload exceeds {OVERLAY_MAX_PAYLOAD_BYTES} bytes")
    return cleaned


# ── The frozen content baseline (data, not fetched — see Packet 1B's final
# normalization pass this session) ─────────────────────────────────────────

def _scn(canonical_id, title, journey, maturity, review_status, classification,
          business_outcome="NOT_DOCUMENTED", otm_status_group="NOT_DOCUMENTED",
          otm_status_code="NOT_DOCUMENTED", integration_response="NOT_DOCUMENTED",
          trigger_text="", evidence_required="", configuration_dependencies=None,
          version_dependency=None, blocking_reason=None):
    return {
        "canonical_id": canonical_id, "title": title, "journey_name": journey,
        "source_maturity": maturity, "ai_functional_review_status": review_status,
        "business_outcome": business_outcome, "otm_status_group": otm_status_group,
        "otm_status_code": otm_status_code, "integration_response": integration_response,
        "trigger_text": trigger_text, "evidence_required": evidence_required,
        "configuration_dependencies": configuration_dependencies or [],
        "version_dependency": version_dependency,
        "automation_design_classification": classification,
        "blocking_reason": blocking_reason,
    }


LIBRARY_SCENARIOS: List[dict] = [
    _scn("OTM-INT-001", "Submit transportation order via REST JSON (submission-only claim)",
         "Order Intake & Release", "DESIGN_ONLY", "BLOCKED_NEEDS_EVIDENCE", "BLOCKED_NEEDS_EVIDENCE",
         blocking_reason="REST JSON confirmed only as a general inbound method, never tied to the order object or an outcome"),
    _scn("OTM-INT-002", "Submit order data via Standard Transmission XML (submission-only claim)",
         "Order Intake & Release", "DESIGN_ONLY", "BLOCKED_NEEDS_EVIDENCE", "BLOCKED_NEEDS_EVIDENCE",
         blocking_reason="Standard Transmission XML confirmed only as a general inbound method"),
    _scn("OTM-INT-005", "Prevent duplicate order after retry",
         "Order Intake & Release", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome="no duplicate business object created",
         integration_response="TRANSACTION_CODE=II (Insert-and-Ignore; transaction control, not a status)",
         trigger_text="RETRY_TRANSMISSION_ID resubmits same BUSINESS_OBJECT_GID under II",
         evidence_required="integration log: zero net change, no second object row",
         configuration_dependencies=["sender's TRANSACTION_CODE choice"]),
    _scn("OTM-INT-007", "Reject order with unknown location",
         "Order Intake & Release", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome="order release rejected/not created", integration_response="FK Not Found Error",
         trigger_text="submission references unresolvable ORIGIN_LOCATION_GID",
         evidence_required="error in integration log, no order release created",
         configuration_dependencies=["Location master-data completeness"]),
    _scn("OTM-ORD-001", "Create order release from an Order Base",
         "Order Intake & Release", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome="order release created from Order Base",
         trigger_text="Process Manager run against release-eligible Order Base",
         evidence_required="new order release linked to order base",
         configuration_dependencies=["Shippable-flag setup"]),
    _scn("OTM-ORD-002", "Create partial order release",
         "Order Intake & Release", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome="partial order release created",
         trigger_text="Release Line(s) action on subset quantity",
         evidence_required="order base + new release shown, remainder on base",
         configuration_dependencies=["release config (line vs. ship-unit default)"]),
    _scn("OTM-ORD-004", "Apply Insert-versus-Modify transaction handling for an Order Base",
         "Order Intake & Release", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome="new Order Base created via Insert path (not modified in place)",
         integration_response="Order Base - Insert agent invoked in place of Modify",
         trigger_text="UI/IU transaction code targets non-existent ORDER_BASE_GID",
         evidence_required="Insert agent execution recorded in place of Modify",
         configuration_dependencies=["transaction code used by sender"]),
    _scn("OTM-ORD-005", "Apply status-dependent Order Release Modify agent behaviour",
         "Order Intake & Release", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome='order release modification not applied ("No Processing")',
         integration_response='"Order Release - Mod - No Processing" (agent-level, named exactly)',
         trigger_text="MODIFY transmission, shipment status ENROUTE (excl. NOT_STARTED)",
         evidence_required="order release unchanged, no-processing action logged",
         configuration_dependencies=["active automation agent for tenant"]),
    _scn("OTM-PLN-001", "Plan one integrated order via Bulk Plan",
         "Planning & Consolidation", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome="shipment built from order release via Bulk Plan",
         trigger_text="Bulk Plan run against single integrated order release",
         evidence_required="SHIPMENT_ID created and linked",
         configuration_dependencies=["routing method"], version_dependency="26B-DEP"),
    _scn("OTM-PLN-003", "Consolidate compatible orders",
         "Planning & Consolidation", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome="consolidated shipment",
         trigger_text="Bulk Plan against 3 compatible order releases",
         evidence_required="SHIPMENT_ID containing all 3 releases",
         configuration_dependencies=["consolidation/continuous-move tuning"]),
    _scn("OTM-PLN-008", "Validate Total Number of Stops in Bulk Plan Results",
         "Planning & Consolidation", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome="Total Number of Stops metric validated",
         trigger_text="Bulk Plan completes against prepared multi-stop data",
         evidence_required="Results Tab value matches prepared stop count"),
    _scn("OTM-PLN-009", "Route order releases through a cross-dock network node during bulk planning",
         "Planning & Consolidation", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "ENVIRONMENT_MAPPING_REQUIRED",
         business_outcome="order release routed through cross-dock node",
         trigger_text="cross-dock-eligible itinerary selected",
         evidence_required='"Orders Sent Thru XDocks" metric (named exactly)',
         configuration_dependencies=["cross-dock node must exist"], version_dependency="26B-DEP",
         blocking_reason="needs a stable, reusable cross-dock network fixture"),
    _scn("OTM-TND-002", "Observe automatic tender to a subcontracted carrier",
         "Tendering to Subcontracted Carriers", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "ENVIRONMENT_MAPPING_REQUIRED",
         business_outcome="tender sent automatically, no manual action",
         trigger_text="shipment meets auto-tender threshold (exact rule NOT_DOCUMENTED)",
         evidence_required="tender history: tender sent, no manual action logged",
         configuration_dependencies=["max-automatic-tender-recipients threshold"],
         blocking_reason="auto-tender threshold rule not documented generically"),
    _scn("OTM-TND-003", "Accept tender through carrier collaboration",
         "Tendering to Subcontracted Carriers", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome="tender accepted by carrier", otm_status_group="Tender Acceptance", otm_status_code="ACCEPTED",
         trigger_text="carrier selects Accept in Online Booking/Tendering",
         evidence_required="planner-side status + accepting provider/time",
         configuration_dependencies=["carrier collaboration account linkage"]),
    _scn("OTM-TND-005", "Retender to backup carrier",
         "Tendering to Subcontracted Carriers", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome="shipment retendered to backup carrier",
         trigger_text="primary-carrier tender DECLINED + retender action",
         evidence_required="tender history: decline + new tender",
         configuration_dependencies=["MAX_NUMBER_OF_RETENDERS"]),
    _scn("OTM-TND-010", "Run urgent broadcast or spot tender",
         "Tendering to Subcontracted Carriers", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "ENVIRONMENT_MAPPING_REQUIRED",
         business_outcome="provider secured via spot/broadcast tender",
         trigger_text="Spot Bid Workbench / Broadcast Tender run",
         evidence_required="provider response list",
         configuration_dependencies=["spot/broadcast pool", "undefined multi-response acceptance rule"],
         blocking_reason="acceptance rule for multi-provider response undefined"),
    _scn("OTM-EXE-001", 'Receive a "Picked Up" shipment tracking event',
         "Execution & Visibility", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome="Picked Up tracking event recorded",
         trigger_text='Add Shipment Tracking Event, EVENT_GROUP="Picked Up"',
         evidence_required="event history entry",
         configuration_dependencies=["tenant QUICK_CODE mapping"], version_dependency="26B-DEP"),
    _scn("OTM-EXE-002", 'Receive a "Departed" shipment tracking event',
         "Execution & Visibility", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome="Departed tracking event recorded",
         trigger_text='Add Shipment Tracking Event, EVENT_GROUP="Departed"',
         evidence_required="event history entry",
         configuration_dependencies=["tenant QUICK_CODE mapping"], version_dependency="26B-DEP"),
    _scn("OTM-EXE-005", 'Receive a "Delivered" shipment tracking event',
         "Execution & Visibility", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome="Delivered tracking event recorded (no POD signer/reference claim)",
         trigger_text='Add Shipment Tracking Event, EVENT_GROUP="Delivered"',
         evidence_required="event history entry only",
         configuration_dependencies=["tenant QUICK_CODE mapping"], version_dependency="26B-DEP"),
    _scn("OTM-EXE-010", "Display end-to-end Track and Trace",
         "Execution & Visibility", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         trigger_text="Track and Trace search executed by reference",
         evidence_required="screen shows origin/destination/dates/stops/references"),
    _scn("OTM-EXP-001", "Detect shipment lateness via the IS_LATE calculated attribute",
         "Exceptions & Settlement", "SOURCE_VERIFIED", "ENVIRONMENT_MAPPING_REQUIRED", "ENVIRONMENT_MAPPING_REQUIRED",
         trigger_text="IS_LATE calculated attribute evaluates true",
         configuration_dependencies=["late-tolerance rule, tenant-specific"], version_dependency="26B-DEP",
         blocking_reason="observation/confirmation procedure is PROPOSED_ENVIRONMENT_PATH, not documented"),
    _scn("OTM-EXP-005", 'Receive a "Delivery Problem" shipment tracking event',
         "Exceptions & Settlement", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome="Delivery Problem tracking event recorded (no unresolved-delivery claim)",
         trigger_text='Add Shipment Tracking Event, EVENT_GROUP="Delivery Problem"',
         evidence_required="event history entry only",
         configuration_dependencies=["reason-code list tenant-configured"], version_dependency="26B-DEP"),
    _scn("OTM-EXP-006", "Safely reprocess an inbound order transmission after an interruption",
         "Exceptions & Settlement", "DESIGN_ONLY", "BLOCKED_NEEDS_EVIDENCE", "SPLIT_SCOPE",
         business_outcome="Confirmed half: no duplicate object on resend. Unconfirmed half: NOT_DOCUMENTED",
         integration_response="Confirmed: TRANSACTION_CODE=II. Unconfirmed: NOT_DOCUMENTED",
         trigger_text="Confirmed: resend same BUSINESS_OBJECT_GID under II. Unconfirmed: simulated endpoint outage (harness assumption)",
         configuration_dependencies=["sender TRANSACTION_CODE", "outage-simulation capability does not exist in harness"],
         blocking_reason="outage/recovery half remains unevidenced"),
    _scn("OTM-EXP-009", "Diagnose failed order releases or movements",
         "Exceptions & Settlement", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome="failed order releases/movements identified (diagnosis only)",
         otm_status_group="Planning Results", otm_status_code='"Failed Order Movements" / "Failed Order Releases"',
         trigger_text="Bulk Plan run with missing/expired rate record",
         evidence_required="failed-order list + Graphical Diagnostics view",
         configuration_dependencies=["rate record validity window"], version_dependency="26B-DEP"),
    _scn("OTM-FIN-001", "Create invoice from executed shipment",
         "Exceptions & Settlement", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome="invoice created, auto-matched to source shipment", otm_status_group="Payment",
         trigger_text="Create Invoice action, shipment at PAYMENT_NEW",
         evidence_required="invoice detail + status transition",
         configuration_dependencies=["INVOICE_RULE selection"]),
    _scn("OTM-FIN-002", "Import and match carrier invoice",
         "Exceptions & Settlement", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "SPLIT_SCOPE",
         business_outcome="Component A (import): NOT_DOCUMENTED. Component B (matching): invoice matched to shipment",
         otm_status_group="Payment", otm_status_code="MATCHED",
         trigger_text="A: PROPOSED_ENVIRONMENT_PATH. B: Find Valid Matches/AutoMatch run",
         configuration_dependencies=["A: unconfirmed", "B: MATCH_RULE_PROFILE"],
         blocking_reason="invoice import mechanism unconfirmed; only matching (Component B) is automatable"),
    _scn("OTM-FIN-004", "Prevent duplicate invoice payment",
         "Exceptions & Settlement", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome="duplicate invoice rejected as non-original match", otm_status_group="Payment",
         otm_status_code="MATCH_NON_ORIGINAL_INVOICE",
         trigger_text="second invoice, referencing a shipment with an existing original matched invoice, run through matching",
         evidence_required="both invoices' match status"),
    _scn("OTM-FIN-005", "Approve invoice within tolerance",
         "Exceptions & Settlement", "SOURCE_VERIFIED", "AI_FUNCTIONAL_REVIEWED", "AUTOMATION_DESIGN_CANDIDATE",
         business_outcome="invoice approved within tolerance", otm_status_group="Payment", otm_status_code="APPROVAL_APPROVED",
         trigger_text="Approve Invoice action within tolerance",
         evidence_required="invoice status before/after",
         configuration_dependencies=["APPROVAL_RULE cost/weight threshold"]),
]

LIBRARY_JOURNEY_STEPS: List[dict] = [
    {"step_order": 1, "step_label": "Customer order received from the source system",
     "scenario_ref": "OTM-INT-001", "step_type": "SCENARIO"},
    {"step_order": 2, "step_label": "Order release available",
     "scenario_ref": "OTM-ORD-001", "step_type": "SCENARIO"},
    {"step_order": 3, "step_label": "Bulk planning",
     "scenario_ref": "OTM-PLN-001", "step_type": "SCENARIO"},
    {"step_order": 4, "step_label": "Buy shipment created",
     "scenario_ref": None, "step_type": "ORCHESTRATION_ONLY"},
    {"step_order": 5, "step_label": "Automatic tender to subcontracted carrier",
     "scenario_ref": "OTM-TND-002", "step_type": "SCENARIO"},
    {"step_order": 6, "step_label": "Carrier acceptance",
     "scenario_ref": "OTM-TND-003", "step_type": "SCENARIO"},
    {"step_order": 7, "step_label": "Pickup event",
     "scenario_ref": "OTM-EXE-001", "step_type": "SCENARIO"},
    {"step_order": 8, "step_label": "Delivered event",
     "scenario_ref": "OTM-EXE-005", "step_type": "SCENARIO"},
    {"step_order": 9, "step_label": "Carrier invoice matching",
     "scenario_ref": "OTM-FIN-002", "step_type": "SCENARIO"},
    {"step_order": 10, "step_label": "Carrier invoice approval",
     "scenario_ref": "OTM-FIN-005", "step_type": "SCENARIO"},
]
# LINK-STEP-01 is step_order 4 — the only ORCHESTRATION_ONLY entry.
LINK_STEP_ORDER = 4

NOT_EXECUTABLE_REASON = (
    "AI-assisted functional-review content only. No SME approval, no "
    "classic-OTM execution adapter, no registered automation objects, no "
    "connected environment — nothing in this collection can run."
)


def _content_payload() -> dict:
    return {"scenarios": LIBRARY_SCENARIOS, "journey": LIBRARY_JOURNEY_STEPS}


def compute_content_hash() -> str:
    blob = json.dumps(_content_payload(), sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _validate_scenarios(scenarios: List[dict]) -> None:
    ids = [s["canonical_id"] for s in scenarios]
    if len(ids) != 28:
        raise InvalidScenarioLibraryContentError(f"expected exactly 28 scenarios, got {len(ids)}")
    if len(set(ids)) != len(ids):
        raise InvalidScenarioLibraryContentError("duplicate canonical_id in scenario library set")
    for s in scenarios:
        if not s["canonical_id"].startswith("OTM-"):
            raise InvalidScenarioLibraryContentError(f"canonical_id must be OTM-prefixed: {s['canonical_id']}")
        if not s.get("title", "").strip():
            raise InvalidScenarioLibraryContentError(f"{s['canonical_id']}: missing title")
        if s["source_maturity"] not in SOURCE_MATURITY_VALUES:
            raise InvalidScenarioLibraryContentError(f"{s['canonical_id']}: invalid source_maturity {s['source_maturity']!r}")
        if s["ai_functional_review_status"] not in AI_REVIEW_STATUS_VALUES:
            raise InvalidScenarioLibraryContentError(
                f"{s['canonical_id']}: invalid ai_functional_review_status {s['ai_functional_review_status']!r}")
        if s["automation_design_classification"] not in AUTOMATION_CLASSIFICATION_VALUES:
            raise InvalidScenarioLibraryContentError(
                f"{s['canonical_id']}: invalid automation_design_classification "
                f"{s['automation_design_classification']!r}")
    totals: Dict[str, int] = {k: 0 for k in EXPECTED_CLASSIFICATION_TOTALS}
    for s in scenarios:
        totals[s["automation_design_classification"]] += 1
    if totals != EXPECTED_CLASSIFICATION_TOTALS:
        raise InvalidScenarioLibraryContentError(f"classification totals mismatch: {totals} != {EXPECTED_CLASSIFICATION_TOTALS}")


def _validate_journey(steps: List[dict], scenario_ids: set) -> None:
    orders = [s["step_order"] for s in steps]
    if len(orders) != len(set(orders)):
        raise InvalidScenarioLibraryContentError("duplicate step_order in scenario library journey")
    scenario_step_count = 0
    for s in steps:
        if s["step_type"] not in STEP_TYPE_VALUES:
            raise InvalidScenarioLibraryContentError(f"invalid step_type {s['step_type']!r} at step {s['step_order']}")
        if s["step_type"] == "SCENARIO":
            scenario_step_count += 1
            if not s["scenario_ref"]:
                raise InvalidScenarioLibraryContentError(f"SCENARIO step {s['step_order']} missing scenario_ref")
            if s["scenario_ref"] not in scenario_ids:
                raise InvalidScenarioLibraryContentError(
                    f"journey step {s['step_order']} references unknown scenario {s['scenario_ref']}")
        elif s["scenario_ref"] is not None:
            raise InvalidScenarioLibraryContentError(
                f"ORCHESTRATION_ONLY step {s['step_order']} must not carry a scenario_ref")
    if scenario_step_count != 9:
        raise InvalidScenarioLibraryContentError(f"expected exactly 9 real scenario steps, got {scenario_step_count}")


def resolve_canonical_reference(canonical_id: str) -> bool:
    """Read-only proof that a canonical_id has real ingested content behind
    it in the design-reference library (content_class='DESIGN_REFERENCE',
    scenario_id=canonical_id). Never copies anything, never touches
    kb_tc_index's write path."""
    import core.kb_design_references as _dr
    conn = _dr._conn()
    try:
        row = conn.execute(
            "SELECT 1 FROM kb_tc_index WHERE content_class='DESIGN_REFERENCE' AND scenario_id=? LIMIT 1",
            (canonical_id,),
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def _resolve_source_snapshot(canonical_id: str) -> dict:
    """Reads the design-reference library's own oracle_source_refs for the
    first (deterministically, lowest case_id) row matching this
    canonical_id, validates EVERY ref's URL (not only the first) via
    validate_oracle_source_url(), and snapshots the result: `primary_url`/
    `primary_title` are taken from the first TRUSTED ref only — an
    untrusted ref is still recorded (annotated `trusted: False` with a
    `trust_reason`) inside the full `refs` list for admin inspection, but
    NEVER surfaced as `primary_url`, which is the field the API/frontend
    treat as "safe to render as a clickable link." `validation_status` is
    the primary trusted ref's own `status` field (CITED/URL_CHECKED/etc,
    never invented) — falls back to the first ref's status, or
    NOT_DOCUMENTED, when nothing is trusted. A sha256 over the ANNOTATED
    ref list makes a later change to the library's citations (or their
    trust outcome) DETECTABLE rather than silently picked up. Read-only —
    the exact same dedicated connection helper core/kb_design_references.py
    itself uses, never a write path."""
    import core.kb_design_references as _dr
    conn = _dr._conn()
    try:
        row = conn.execute(
            "SELECT oracle_source_refs, release FROM kb_tc_index "
            "WHERE content_class='DESIGN_REFERENCE' AND scenario_id=? "
            "ORDER BY case_id LIMIT 1",
            (canonical_id,),
        ).fetchone()
    finally:
        conn.close()

    if not row:
        return {"refs": [], "release": None, "primary_url": None, "primary_title": None,
                "validation_status": "NOT_DOCUMENTED", "snapshot_hash": None}

    try:
        raw_refs = json.loads(row["oracle_source_refs"] or "[]")
    except Exception:
        raw_refs = []

    annotated_refs = []
    for ref in raw_refs:
        if not isinstance(ref, dict):
            continue
        trust = validate_oracle_source_url(ref.get("url"))
        annotated_refs.append({**ref, "trusted": trust["trusted"], "trust_reason": trust["reason"]})

    trusted_refs = [r for r in annotated_refs if r["trusted"]]
    primary = trusted_refs[0] if trusted_refs else None
    fallback_status = annotated_refs[0].get("status") if annotated_refs else None
    snapshot_hash = (
        hashlib.sha256(json.dumps(annotated_refs, sort_keys=True).encode("utf-8")).hexdigest()
        if annotated_refs else None
    )
    return {
        "refs": annotated_refs, "release": row["release"],
        "primary_url": primary["url"] if primary else None,
        "primary_title": primary["title"] if primary else None,
        "validation_status": (primary.get("status") if primary else fallback_status) or "NOT_DOCUMENTED",
        "snapshot_hash": snapshot_hash,
    }


async def register_scenario_library(actor_id: int, collection_key: str = COLLECTION_KEY,
                                      require_resolution: bool = True) -> dict:
    """Idempotent AND concurrency-safe. Two concurrent calls: whichever
    acquires the SQLite write lock first (BEGIN IMMEDIATE, below) performs
    the registration; the other blocks (via busy_timeout) until the first
    COMMITs, then finds the now-existing REGISTERED row and returns it —
    deterministic, no unhandled database error, no duplicate collection/
    scenario/journey-step rows. A defense-in-depth UNIQUE INDEX on
    otm_scenario_library_collections(collection_key) WHERE status='REGISTERED'
    (core/database.py) makes "at most one active generation per key" a
    guarantee the database itself enforces, not just this function's logic.

    If a collection already exists under this collection_key with a
    DIFFERENT content hash (and is still REGISTERED), this raises rather
    than silently replacing the frozen baseline — use rollback_pilot_
    collection() first (an explicit, confirmed, audited action) to retire
    the old generation before registering new content under the same key."""
    _validate_scenarios(LIBRARY_SCENARIOS)
    scenario_ids = {s["canonical_id"] for s in LIBRARY_SCENARIOS}
    _validate_journey(LIBRARY_JOURNEY_STEPS, scenario_ids)

    if require_resolution:
        unresolved = [cid for cid in sorted(scenario_ids) if not resolve_canonical_reference(cid)]
        if unresolved:
            raise InvalidScenarioLibraryContentError(
                f"{len(unresolved)} canonical reference(s) do not resolve against the design-reference "
                f"library: {unresolved}"
            )

    content_hash = compute_content_hash()
    source_snapshots = {cid: _resolve_source_snapshot(cid) for cid in scenario_ids}

    # SOURCE_VERIFIED is a claim that a real, trustworthy Oracle citation
    # backs the scenario — registration must refuse to make that claim if
    # every resolved reference turned out untrusted (wrong scheme, wrong
    # host, embedded credentials, etc). DESIGN_ONLY scenarios are exempt —
    # an absent/untrusted source is expected and already surfaced via their
    # BLOCKED_NEEDS_EVIDENCE review status, not a registration blocker.
    untrusted_verified = [
        s["canonical_id"] for s in LIBRARY_SCENARIOS
        if s["source_maturity"] == "SOURCE_VERIFIED"
        and source_snapshots[s["canonical_id"]]["primary_url"] is None
    ]
    if untrusted_verified:
        raise InvalidScenarioLibraryContentError(
            f"{len(untrusted_verified)} SOURCE_VERIFIED scenario(s) have no trusted Oracle source "
            f"remaining after URL validation: {untrusted_verified}"
        )

    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA busy_timeout=8000")

        try:
            await conn.execute("BEGIN IMMEDIATE")

            async with conn.execute(
                "SELECT * FROM otm_scenario_library_collections WHERE collection_key=? AND status='REGISTERED' "
                "ORDER BY id DESC LIMIT 1",
                (collection_key,),
            ) as cur:
                existing_active = await cur.fetchone()

            if existing_active:
                existing_active = dict(existing_active)
                await conn.execute("COMMIT")
                if existing_active["content_hash"] == content_hash:
                    return existing_active  # idempotent no-op
                raise ScenarioLibraryConflictError(
                    f"collection_key {collection_key!r} is already REGISTERED under a different "
                    f"content hash — roll back the existing generation first (rollback_scenario_library) "
                    f"rather than silently replacing the frozen baseline"
                )

            now = time.time()
            cur = await conn.execute(
                "INSERT INTO otm_scenario_library_collections (collection_key, content_hash, status, registered_by, registered_at) "
                "VALUES (?,?,?,?,?)",
                (collection_key, content_hash, "REGISTERED", actor_id, now),
            )
            collection_id = cur.lastrowid

            for s in LIBRARY_SCENARIOS:
                snap = source_snapshots[s["canonical_id"]]
                await conn.execute(
                    "INSERT INTO otm_scenario_library_scenarios "
                    "(collection_id, canonical_id, title, journey_name, source_maturity, ai_functional_review_status, "
                    " business_outcome, otm_status_group, otm_status_code, integration_response, trigger_text, "
                    " evidence_required, configuration_dependencies_json, version_dependency, "
                    " automation_design_classification, blocking_reason, "
                    " oracle_source_refs_json, oracle_source_url, oracle_source_title, source_release, "
                    " source_validation_status, source_snapshot_hash) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (collection_id, s["canonical_id"], s["title"], s["journey_name"], s["source_maturity"],
                     s["ai_functional_review_status"], s["business_outcome"], s["otm_status_group"],
                     s["otm_status_code"], s["integration_response"], s["trigger_text"],
                     s["evidence_required"], json.dumps(s["configuration_dependencies"]),
                     s["version_dependency"], s["automation_design_classification"], s["blocking_reason"],
                     json.dumps(snap["refs"]), snap["primary_url"], snap["primary_title"],
                     snap["release"], snap["validation_status"], snap["snapshot_hash"]),
                )

            for step in LIBRARY_JOURNEY_STEPS:
                await conn.execute(
                    "INSERT INTO otm_scenario_library_journey_steps (collection_id, step_order, step_label, scenario_ref, step_type) "
                    "VALUES (?,?,?,?,?)",
                    (collection_id, step["step_order"], step["step_label"], step["scenario_ref"], step["step_type"]),
                )

            await conn.execute("COMMIT")

        except sqlite3.IntegrityError as _err:
            try:
                await conn.execute("ROLLBACK")
            except Exception:
                pass
            # Defensive fallback for the partial-unique-index catching a race
            # BEGIN IMMEDIATE didn't (e.g. a stale/short busy_timeout) —
            # resolve deterministically the same way the happy path does.
            async with conn.execute(
                "SELECT * FROM otm_scenario_library_collections WHERE collection_key=? AND status='REGISTERED' "
                "ORDER BY id DESC LIMIT 1",
                (collection_key,),
            ) as cur:
                existing_active = await cur.fetchone()
            if existing_active:
                existing_active = dict(existing_active)
                if existing_active["content_hash"] == content_hash:
                    return existing_active
            raise ScenarioLibraryConflictError(
                f"collection_key {collection_key!r} registration conflict could not be resolved deterministically"
            ) from _err
        except Exception:
            try:
                await conn.execute("ROLLBACK")
            except Exception:
                pass
            raise

    audit_log(AuditEvent.OTM_SCENARIO_LIBRARY_REGISTERED, user_id=actor_id, resource_id=str(collection_id),
              metadata={"collection_key": collection_key, "content_hash": content_hash, "scenario_count": 28})

    # Knowledge Graph projection is best-effort and never blocks
    # registration — matches this codebase's "validation never crashes"
    # convention (core/knowledge_graph writes already treat a single failed
    # observation as loggable, not fatal, per ingestion.py's own docstring).
    # A failed/partial projection can always be re-run directly via
    # project_into_knowledge_graph(collection_id, actor_id) — it is
    # idempotent (deterministic entity ids, ON CONFLICT DO NOTHING ledger
    # inserts), so re-running after a fix is always safe.
    try:
        await project_into_knowledge_graph(collection_id, actor_id)
    except Exception as e:
        logger.warning("register_scenario_library: Knowledge Graph projection failed for collection %s: %s",
                        collection_id, e)

    return {"id": collection_id, "collection_key": collection_key, "content_hash": content_hash,
            "status": "REGISTERED", "registered_by": actor_id, "registered_at": now}


async def inspect_scenario_library_dependents(collection_key: str, content_hash: str) -> Optional[dict]:
    """Read-only report of exactly what a rollback of this (collection_key,
    content_hash) generation would remove — call this BEFORE
    rollback_scenario_library() so the caller reviews the blast radius."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM otm_scenario_library_collections WHERE collection_key=? AND content_hash=?",
            (collection_key, content_hash),
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return None
        collection_id = row["id"]

        async def _count(table):
            async with conn.execute(f"SELECT COUNT(*) c FROM {table} WHERE collection_id=?", (collection_id,)) as c:
                r = await c.fetchone()
                return r["c"]

        scenario_count = await _count("otm_scenario_library_scenarios")
        step_count = await _count("otm_scenario_library_journey_steps")
        overlay_count = await _count("otm_scenario_library_project_overlays")
        draft_count = await _count("otm_scenario_library_project_journey_drafts")
        graph_projection_count = await _count("otm_scenario_library_graph_projections")

    return {
        "collection_id": collection_id, "collection_key": collection_key, "content_hash": content_hash,
        "status": row["status"], "scenario_count": scenario_count, "journey_step_count": step_count,
        "project_overlay_count": overlay_count, "project_journey_draft_count": draft_count,
        "graph_projection_count": graph_projection_count,
    }


async def rollback_scenario_library(collection_key: str, content_hash: str, actor_id: int,
                                      confirm: bool = False) -> dict:
    """Admin-only, controlled removal of one EXACT (collection_key,
    content_hash) generation's dependent rows (scenarios, journey steps,
    project overlays, project journey drafts) — deleted explicitly, not via
    declared FK cascade (PRAGMA foreign_keys=ON is not reliably set on
    every connection in this codebase, ADR-047, so cascade is not relied
    on). The otm_scenario_library_collections row itself is soft-marked
    status='ROLLED_BACK' (never hard-deleted) so the generation remains a
    permanent, auditable record — and so the partial unique index on
    (collection_key) WHERE status='REGISTERED' immediately allows a fresh
    registration under the same key.

    Requires confirm=True (never a casual call). Idempotent: rolling back
    an already-ROLLED_BACK generation is a safe no-op. Never touches any
    OTHER collection — every delete is scoped by this exact collection_id,
    resolved from the (collection_key, content_hash) pair, never by key
    alone."""
    if not confirm:
        raise InvalidScenarioLibraryContentError(
            "rollback requires confirm=True — call inspect_scenario_library_dependents() first "
            "to review what will be removed"
        )

    dependents = await inspect_scenario_library_dependents(collection_key, content_hash)
    if dependents is None:
        return {"status": "not_found", "collection_key": collection_key, "content_hash": content_hash}

    # dependents["status"] is the COLLECTION's lifecycle status
    # (REGISTERED/ROLLED_BACK) — rename it before merging so it can never
    # collide with (and silently override) this function's own operation-
    # result "status" key below.
    prior_collection_status = dependents.pop("status")
    dependents["collection_status_before_rollback"] = prior_collection_status

    if prior_collection_status == "ROLLED_BACK":
        return {"status": "already_rolled_back", **dependents}

    collection_id = dependents["collection_id"]
    now = time.time()

    # Graph rollback first — removes ONLY this collection's exclusively-
    # owned E2E_SCENARIO entities (never the shared module or the 88 test
    # cases; see rollback_scenario_library_graph_projection's docstring).
    # Best-effort, matching registration's projection: never blocks the
    # DB-level rollback below.
    try:
        graph_entities_removed = await rollback_scenario_library_graph_projection(collection_id)
    except Exception as e:
        logger.warning("rollback_scenario_library: graph-projection rollback failed for collection %s: %s",
                        collection_id, e)
        graph_entities_removed = 0
    dependents["graph_entities_removed"] = graph_entities_removed

    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        await conn.execute("DELETE FROM otm_scenario_library_project_journey_drafts WHERE collection_id=?", (collection_id,))
        await conn.execute("DELETE FROM otm_scenario_library_project_overlays WHERE collection_id=?", (collection_id,))
        await conn.execute("DELETE FROM otm_scenario_library_journey_steps WHERE collection_id=?", (collection_id,))
        await conn.execute("DELETE FROM otm_scenario_library_scenarios WHERE collection_id=?", (collection_id,))
        await conn.execute(
            "UPDATE otm_scenario_library_collections SET status='ROLLED_BACK', rolled_back_by=?, rolled_back_at=? WHERE id=?",
            (actor_id, now, collection_id),
        )
        await conn.commit()

    audit_log(AuditEvent.OTM_SCENARIO_LIBRARY_ROLLED_BACK, user_id=actor_id, resource_id=str(collection_id),
              metadata={"collection_key": collection_key, "content_hash": content_hash, **dependents})

    return {"status": "rolled_back", **dependents}


async def get_scenario_library(collection_key: str = COLLECTION_KEY) -> Optional[dict]:
    """Returns the current REGISTERED generation for this key, or None if
    none is active (never registered, or the only generation was rolled
    back)."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM otm_scenario_library_collections WHERE collection_key=? AND status='REGISTERED' LIMIT 1",
            (collection_key,),
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return None
        collection = dict(row)
        collection_id = collection["id"]

        scenarios = await list_scenarios(collection_id)
        journey = await get_global_journey(collection_id)

    totals: Dict[str, int] = {k: 0 for k in EXPECTED_CLASSIFICATION_TOTALS}
    for s in scenarios:
        totals[s["automation_design_classification"]] += 1

    return {
        **collection,
        "scenarios": scenarios,
        "journey": {
            "status": list(JOURNEY_STATUS),
            "not_executable_reason": NOT_EXECUTABLE_REASON,
            "steps": journey,
        },
        "classification_totals": totals,
    }


async def list_scenarios(collection_id: int, journey_name: Optional[str] = None,
                                 source_maturity: Optional[str] = None,
                                 automation_design_classification: Optional[str] = None) -> List[dict]:
    where = ["collection_id = ?"]
    params: list = [collection_id]
    if journey_name:
        where.append("journey_name = ?")
        params.append(journey_name)
    if source_maturity:
        where.append("source_maturity = ?")
        params.append(source_maturity)
    if automation_design_classification:
        where.append("automation_design_classification = ?")
        params.append(automation_design_classification)
    where_sql = " AND ".join(where)

    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            f"SELECT * FROM otm_scenario_library_scenarios WHERE {where_sql} ORDER BY canonical_id", params
        ) as cur:
            rows = await cur.fetchall()

    out = []
    for r in rows:
        d = dict(r)
        d["configuration_dependencies"] = json.loads(d.pop("configuration_dependencies_json") or "[]")
        try:
            d["oracle_source_refs"] = json.loads(d.pop("oracle_source_refs_json") or "[]")
        except Exception:
            d["oracle_source_refs"] = []
        d["is_executable"] = is_scenario_executable(d)
        out.append(d)
    return out


async def get_scenario(collection_id: int, canonical_id: str) -> Optional[dict]:
    """Wave 3 Packet 1D — exact single-scenario lookup for the
    scenario-to-flow bridge (never a scan of list_scenarios()'s full
    result in the caller). Same row shape list_scenarios() returns
    (configuration_dependencies/oracle_source_refs already decoded,
    is_executable attached)."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM otm_scenario_library_scenarios WHERE collection_id=? AND canonical_id=?",
            (collection_id, canonical_id),
        ) as cur:
            row = await cur.fetchone()
    if not row:
        return None
    d = dict(row)
    d["configuration_dependencies"] = json.loads(d.pop("configuration_dependencies_json") or "[]")
    try:
        d["oracle_source_refs"] = json.loads(d.pop("oracle_source_refs_json") or "[]")
    except Exception:
        d["oracle_source_refs"] = []
    d["is_executable"] = is_scenario_executable(d)
    return d


# Wave 3 Packet 1D — automation_design_classification values that never
# yield draft creation, regardless of ai_functional_review_status. Distinct
# from EXPECTED_CLASSIFICATION_TOTALS above: that dict is a registration-
# time content-integrity check, this frozenset is a runtime authorization
# rule (deliberately duplicated as a literal, not derived from the other,
# since a future classification value could be added to one without
# implying anything about the other).
_BLOCKED_CLASSIFICATIONS = frozenset({"BLOCKED_NEEDS_EVIDENCE", "NOT_A_CANDIDATE"})
_BLOCKED_REVIEW_STATUSES = frozenset({"BLOCKED_NEEDS_EVIDENCE"})
_REQUIRES_WARNING_CLASSIFICATIONS = frozenset({"ENVIRONMENT_MAPPING_REQUIRED", "SPLIT_SCOPE"})


def classify_scenario_readiness(scenario: dict) -> dict:
    """Wave 3 Packet 1D — the SOLE authorization/readiness decision for
    whether a scenario may be turned into a draft flow. Pure function, no
    I/O, takes only already-governed scenario fields — the route is the
    only caller and derives nothing from frontend-supplied values.
    Returns {allowed, reason, warning}: `reason` is populated (and
    `allowed=False`) for a hard block; `warning` is populated (with
    `allowed=True`) for a scenario that may become a draft but is not yet
    execution-ready."""
    classification = scenario.get("automation_design_classification") or ""
    review_status = scenario.get("ai_functional_review_status") or ""
    title = (scenario.get("title") or "").strip()
    trigger_text = (scenario.get("trigger_text") or "").strip()
    business_outcome = (scenario.get("business_outcome") or "").strip()

    if classification in _BLOCKED_CLASSIFICATIONS:
        reason = scenario.get("blocking_reason") or (
            f"scenario is classified {classification} and is not a candidate for draft-flow generation"
        )
        return {"allowed": False, "reason": reason, "warning": None}
    if review_status in _BLOCKED_REVIEW_STATUSES:
        reason = scenario.get("blocking_reason") or (
            f"scenario's functional review status is {review_status}"
        )
        return {"allowed": False, "reason": reason, "warning": None}
    missing = [
        name for name, value in (("title", title), ("trigger_text", trigger_text),
                                  ("business_outcome", business_outcome))
        if not value
    ]
    if missing:
        return {
            "allowed": False,
            "reason": f"scenario is missing required field(s): {', '.join(missing)}",
            "warning": None,
        }

    warning = None
    if classification in _REQUIRES_WARNING_CLASSIFICATIONS:
        if classification == "ENVIRONMENT_MAPPING_REQUIRED":
            warning = (
                "This scenario is classified ENVIRONMENT_MAPPING_REQUIRED — "
                "do not submit or activate this draft until environment/object mapping is complete."
            )
        else:
            warning = (
                "This scenario is classified SPLIT_SCOPE — it may cover more than one discrete "
                "flow; review whether it should be split before treating this draft as complete."
            )
    return {"allowed": True, "reason": None, "warning": warning}


def build_scenario_query_text(scenario: dict) -> str:
    """Wave 3 Packet 1D — pure function, no I/O. Composes ONLY already-
    governed scenario fields into the same shape of free text a person
    would type into the existing "Generate from Scenario" box, so
    generate_flow_from_scenario() (Packet 3.11, unchanged) can interpret/
    retrieve/compose against it exactly as it does for any other scenario
    description. Never includes oracle_source_refs/oracle_source_url —
    those stay provenance metadata (see core/flow_scenario_lineage.py),
    never folded into text a semantic search embeds against. Never invents
    navigation, fields, actions, or expected results beyond what's already
    on the scenario row."""
    title = (scenario.get("title") or "").strip()
    journey_name = (scenario.get("journey_name") or "").strip()
    trigger_text = (scenario.get("trigger_text") or "").strip()
    business_outcome = (scenario.get("business_outcome") or "").strip()
    evidence_required = (scenario.get("evidence_required") or "").strip()
    config_deps = [d for d in (scenario.get("configuration_dependencies") or []) if d]

    parts = []
    if title and journey_name:
        parts.append(f"{title} (journey: {journey_name}).")
    elif title:
        parts.append(f"{title}.")
    if trigger_text:
        parts.append(f"Trigger: {trigger_text}.")
    if business_outcome:
        parts.append(f"Expected outcome: {business_outcome}.")
    if config_deps:
        parts.append(f"Configuration dependencies: {', '.join(config_deps)}.")
    if evidence_required:
        parts.append(f"Evidence required: {evidence_required}.")
    return " ".join(parts)


async def get_global_journey(collection_id: int) -> List[dict]:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM otm_scenario_library_journey_steps WHERE collection_id=? ORDER BY step_order", (collection_id,)
        ) as cur:
            rows = await cur.fetchall()
    return [dict(r) for r in rows]


def is_scenario_executable(_scenario: dict) -> bool:
    """Always False. Nothing in this scenario library is executable,
    regardless of automation_design_classification — that field describes
    design-time candidacy for a FUTURE packet, never a present capability.
    No execute/run route exists anywhere for this collection."""
    return False


# ── Project-scoped environment overlays (PUT = full replacement) ─────────

async def save_project_overlay(project_id: int, collection_id: int, overlay: dict,
                                 actor_id: int, org_id: Optional[int] = None) -> dict:
    """FULL REPLACEMENT, never merge: `overlay` becomes the ENTIRE stored
    value. A field present in the previously-stored overlay but absent (or
    blank) from `overlay` here is REMOVED — this is what makes "clear a
    mapped value" possible. Callers that want to preserve untouched fields
    must resend them; app.py's PUT route documents this explicitly.
    Validated through validate_overlay_strict() — the SAME rules app.py's
    Pydantic model enforces, so a direct/internal caller can never bypass
    the length/type/secret-pattern limits enforced at the HTTP boundary.
    Does NOT check project ownership (see module docstring) — the caller
    (app.py route) does. Never touches otm_scenario_library_scenarios/
    otm_scenario_library_collections."""
    overlay = validate_overlay_strict(overlay)
    now = time.time()
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        await conn.execute(
            "INSERT INTO otm_scenario_library_project_overlays (project_id, org_id, collection_id, overlay_json, updated_by, updated_at) "
            "VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(project_id, collection_id) DO UPDATE SET "
            "overlay_json=excluded.overlay_json, org_id=excluded.org_id, "
            "updated_by=excluded.updated_by, updated_at=excluded.updated_at",
            (project_id, org_id, collection_id, json.dumps(overlay), actor_id, now),
        )
        await conn.commit()

    audit_log(AuditEvent.OTM_SCENARIO_LIBRARY_OVERLAY_SAVED, user_id=actor_id, project_id=str(project_id),
              resource_id=str(collection_id), metadata={"fields_present": sorted(overlay.keys())})

    return {"project_id": project_id, "collection_id": collection_id, "overlay": overlay,
            "updated_by": actor_id, "updated_at": now}


async def get_project_overlay(project_id: int, collection_id: int) -> dict:
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM otm_scenario_library_project_overlays WHERE project_id=? AND collection_id=?",
            (project_id, collection_id),
        ) as cur:
            row = await cur.fetchone()

    overlay = json.loads(row["overlay_json"]) if row else {}
    completed = sorted(set(overlay.keys()) & ALLOWED_OVERLAY_FIELDS)
    missing = sorted(ALLOWED_OVERLAY_FIELDS - set(completed))
    return {
        "project_id": project_id, "collection_id": collection_id, "overlay": overlay,
        "completed_fields": completed, "missing_fields": missing,
        "updated_by": row["updated_by"] if row else None,
        "updated_at": row["updated_at"] if row else None,
    }


# ── Project-scoped journey drafts (add/remove/replace/reorder/reset) ─────
#
# Global otm_scenario_library_journey_steps rows are NEVER written by anything below.
# A project's draft is stored, whole, as one JSON blob per (project_id,
# collection_id) — reads before any customization synthesize the frozen
# baseline on the fly (is_customized=False); the first mutation persists a
# real row. Step identity is stable and requires no generated ids: a
# SCENARIO step's key IS its canonical_id (duplicates within one draft are
# rejected, so this is always unique), and the sole possible
# ORCHESTRATION_ONLY step's key is the constant LINK_STEP_KEY. This
# keeps step identity stable across reads without a UUID/session table.

def _baseline_draft_steps() -> List[dict]:
    steps = []
    for s in LIBRARY_JOURNEY_STEPS:
        key = s["scenario_ref"] if s["step_type"] == "SCENARIO" else LINK_STEP_KEY
        steps.append({"key": key, "step_type": s["step_type"], "scenario_ref": s["scenario_ref"],
                      "step_label": s["step_label"]})
    return steps


def _scenario_title(canonical_id: str) -> str:
    for s in LIBRARY_SCENARIOS:
        if s["canonical_id"] == canonical_id:
            return s["title"]
    return canonical_id


async def get_project_journey_draft(project_id: int, collection_id: int) -> dict:
    """`revision` is 0 ONLY when no draft row has ever existed for this
    project (still on the frozen baseline, never customized). Once a row
    exists, `revision` is monotonic for that row's lifetime — including
    across reset(), which no longer deletes the row (see
    reset_project_journey_draft's docstring) — so revision never returns
    to 0 after a row has existed. `is_customized` is an explicit persisted
    column, not inferred from row existence, precisely because a
    just-reset row still exists (with is_customized=False) but is no
    longer "customized" content. Every mutation function below requires
    the caller to pass back whichever revision this returned, and treats 0
    as a meaningful, checked value ("I believe no draft row exists yet"),
    not a sentinel to ignore."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT * FROM otm_scenario_library_project_journey_drafts WHERE project_id=? AND collection_id=?",
            (project_id, collection_id),
        ) as cur:
            row = await cur.fetchone()

    if not row:
        return {"project_id": project_id, "collection_id": collection_id,
                "is_customized": False, "steps": _baseline_draft_steps(), "revision": 0,
                "updated_by": None, "updated_at": None}

    steps = json.loads(row["steps_json"])
    return {"project_id": project_id, "collection_id": collection_id,
            "is_customized": bool(row["is_customized"]), "steps": steps, "revision": row["revision"],
            "updated_by": row["updated_by"], "updated_at": row["updated_at"]}


async def _write_draft_with_revision(project_id: int, collection_id: int, expected_revision: int,
                                       new_steps: List[dict], actor_id: int,
                                       org_id: Optional[int] = None) -> dict:
    """The one place any draft mutation actually persists. Atomic
    compare-and-swap: the entire check-and-write is ONE SQL statement
    (a conditional INSERT for revision 0 → 1, or a conditional
    `UPDATE ... WHERE revision=?` for every later revision) — SQLite
    serializes writers, so two concurrent calls can never both succeed
    against the same expected_revision. The loser's statement always
    reports zero rows affected (a duplicate-key IntegrityError for the
    INSERT case, a zero-rowcount UPDATE for the CAS case); both are turned
    into DraftRevisionConflictError rather than a silent no-op, so no
    successful change is ever lost without the caller finding out."""
    now = time.time()
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        if expected_revision == 0:
            try:
                await conn.execute(
                    "INSERT INTO otm_scenario_library_project_journey_drafts "
                    "(project_id, org_id, collection_id, steps_json, is_customized, revision, created_by, "
                    " created_at, updated_by, updated_at) VALUES (?,?,?,?,1,1,?,?,?,?)",
                    (project_id, org_id, collection_id, json.dumps(new_steps), actor_id, now, actor_id, now),
                )
                await conn.commit()
            except sqlite3.IntegrityError as _err:
                raise DraftRevisionConflictError(
                    f"journey draft for project {project_id} was already customized by another "
                    f"request since revision 0 was read — reload the latest draft and reapply your change"
                ) from _err
            new_revision = 1
        else:
            cur = await conn.execute(
                "UPDATE otm_scenario_library_project_journey_drafts SET steps_json=?, is_customized=1, revision=revision+1, "
                "org_id=?, updated_by=?, updated_at=? "
                "WHERE project_id=? AND collection_id=? AND revision=?",
                (json.dumps(new_steps), org_id, actor_id, now, project_id, collection_id, expected_revision),
            )
            await conn.commit()
            if cur.rowcount == 0:
                current = await (await conn.execute(
                    "SELECT revision FROM otm_scenario_library_project_journey_drafts WHERE project_id=? AND collection_id=?",
                    (project_id, collection_id),
                )).fetchone()
                current_revision = current[0] if current else 0
                raise DraftRevisionConflictError(
                    f"journey draft for project {project_id} changed since revision {expected_revision} "
                    f"was read (current revision: {current_revision}) — reload the latest draft and "
                    f"reapply your change"
                )
            new_revision = expected_revision + 1

    audit_log(AuditEvent.OTM_SCENARIO_LIBRARY_JOURNEY_DRAFT_SAVED, user_id=actor_id, project_id=str(project_id),
              resource_id=str(collection_id), metadata={"step_count": len(new_steps), "revision": new_revision})

    return {"project_id": project_id, "collection_id": collection_id, "is_customized": True,
            "steps": new_steps, "revision": new_revision, "updated_by": actor_id, "updated_at": now}


async def reset_project_journey_draft(project_id: int, collection_id: int, expected_revision: int,
                                        actor_id: int, org_id: Optional[int] = None) -> dict:
    """Resets the STEPS back to the frozen baseline and clears
    `is_customized` — but, unlike an earlier version of this function,
    NEVER deletes the draft row once one exists and NEVER returns
    `revision` to 0. Revision is monotonic for the lifetime of a project's
    draft: a project that has never been customized (no row yet) stays at
    revision 0 with no row created — reset there is a genuine, row-free
    no-op, still revision-checked (expected_revision=0 with a row already
    present is a real conflict, exactly like every other mutation).  Once
    a row exists, reset is just another CAS-checked mutation like
    add/remove/replace/reorder: `UPDATE ... WHERE revision=?`,
    `revision+1` — including on a project that's already at baseline
    (is_customized=False): calling reset again still increments revision,
    because it is still a successful, applied mutation, not a pure read."""
    now = time.time()
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        if expected_revision == 0:
            row = await (await conn.execute(
                "SELECT revision FROM otm_scenario_library_project_journey_drafts WHERE project_id=? AND collection_id=?",
                (project_id, collection_id),
            )).fetchone()
            if row is not None:
                raise DraftRevisionConflictError(
                    f"journey draft for project {project_id} was customized by another request since "
                    f"revision 0 was read — reload the latest draft"
                )
            return await get_project_journey_draft(project_id, collection_id)  # true no-op, stays at revision 0

        baseline_steps = _baseline_draft_steps()
        cur = await conn.execute(
            "UPDATE otm_scenario_library_project_journey_drafts SET steps_json=?, is_customized=0, revision=revision+1, "
            "org_id=?, updated_by=?, updated_at=? "
            "WHERE project_id=? AND collection_id=? AND revision=?",
            (json.dumps(baseline_steps), org_id, actor_id, now, project_id, collection_id, expected_revision),
        )
        await conn.commit()
        if cur.rowcount == 0:
            current = await (await conn.execute(
                "SELECT revision FROM otm_scenario_library_project_journey_drafts WHERE project_id=? AND collection_id=?",
                (project_id, collection_id),
            )).fetchone()
            current_revision = current[0] if current else 0
            raise DraftRevisionConflictError(
                f"journey draft for project {project_id} changed since revision {expected_revision} "
                f"was read (current revision: {current_revision}) — reload the latest draft and "
                f"reapply your change"
            )
        new_revision = expected_revision + 1

    audit_log(AuditEvent.OTM_SCENARIO_LIBRARY_JOURNEY_DRAFT_SAVED, user_id=actor_id, project_id=str(project_id),
              resource_id=str(collection_id), metadata={"action": "reset_to_baseline", "revision": new_revision})

    return {"project_id": project_id, "collection_id": collection_id, "is_customized": False,
            "steps": baseline_steps, "revision": new_revision, "updated_by": actor_id, "updated_at": now}


async def add_scenario_to_draft(project_id: int, collection_id: int, canonical_id: str,
                                  expected_revision: int, actor_id: int, position: Optional[int] = None,
                                  org_id: Optional[int] = None) -> dict:
    valid_ids = {s["canonical_id"] for s in LIBRARY_SCENARIOS}
    if canonical_id not in valid_ids:
        raise InvalidScenarioLibraryContentError(f"{canonical_id} is not one of the 28 governed scenario library scenarios")

    current = await get_project_journey_draft(project_id, collection_id)
    steps = current["steps"]
    if any(st["key"] == canonical_id for st in steps):
        raise InvalidScenarioLibraryContentError(f"{canonical_id} is already in this project's journey draft")

    new_step = {"key": canonical_id, "step_type": "SCENARIO", "scenario_ref": canonical_id,
                "step_label": _scenario_title(canonical_id)}
    if position is None or position >= len(steps):
        steps = steps + [new_step]
    else:
        position = max(0, position)
        steps = steps[:position] + [new_step] + steps[position:]

    return await _write_draft_with_revision(project_id, collection_id, expected_revision, steps, actor_id, org_id)


async def remove_step_from_draft(project_id: int, collection_id: int, step_key: str,
                                   expected_revision: int, actor_id: int,
                                   org_id: Optional[int] = None) -> dict:
    current = await get_project_journey_draft(project_id, collection_id)
    steps = current["steps"]
    target = next((st for st in steps if st["key"] == step_key), None)
    if target is None:
        raise InvalidScenarioLibraryContentError(f"no journey-draft step with key {step_key!r}")
    if target["step_type"] != "SCENARIO":
        raise InvalidScenarioLibraryContentError("ORCHESTRATION_ONLY steps cannot be removed")

    steps = [st for st in steps if st["key"] != step_key]
    return await _write_draft_with_revision(project_id, collection_id, expected_revision, steps, actor_id, org_id)


async def replace_step_in_draft(project_id: int, collection_id: int, step_key: str,
                                  new_canonical_id: str, expected_revision: int, actor_id: int,
                                  org_id: Optional[int] = None) -> dict:
    valid_ids = {s["canonical_id"] for s in LIBRARY_SCENARIOS}
    if new_canonical_id not in valid_ids:
        raise InvalidScenarioLibraryContentError(f"{new_canonical_id} is not one of the 28 governed scenario library scenarios")

    current = await get_project_journey_draft(project_id, collection_id)
    steps = current["steps"]
    target = next((st for st in steps if st["key"] == step_key), None)
    if target is None:
        raise InvalidScenarioLibraryContentError(f"no journey-draft step with key {step_key!r}")
    if target["step_type"] != "SCENARIO":
        raise InvalidScenarioLibraryContentError("ORCHESTRATION_ONLY steps cannot be replaced")
    if any(st["key"] == new_canonical_id for st in steps if st["key"] != step_key):
        raise InvalidScenarioLibraryContentError(f"{new_canonical_id} is already in this project's journey draft")

    new_steps = []
    for st in steps:
        if st["key"] == step_key:
            new_steps.append({"key": new_canonical_id, "step_type": "SCENARIO",
                               "scenario_ref": new_canonical_id, "step_label": _scenario_title(new_canonical_id)})
        else:
            new_steps.append(st)

    return await _write_draft_with_revision(
        project_id, collection_id, expected_revision, new_steps, actor_id, org_id
    )


async def reorder_project_journey_draft(project_id: int, collection_id: int, new_key_order: List[str],
                                          expected_revision: int, actor_id: int,
                                          org_id: Optional[int] = None) -> dict:
    current = await get_project_journey_draft(project_id, collection_id)
    steps = current["steps"]
    by_key = {st["key"]: st for st in steps}
    if set(new_key_order) != set(by_key.keys()) or len(new_key_order) != len(steps):
        raise InvalidScenarioLibraryContentError("reorder must be a permutation of the current draft's step keys")

    reordered = [by_key[k] for k in new_key_order]
    return await _write_draft_with_revision(
        project_id, collection_id, expected_revision, reordered, actor_id, org_id
    )


# ── Knowledge Graph integration ────────────────────────────────────────────
#
# Reuses the EXISTING Knowledge Graph exactly as every other module does —
# no separate OTM graph, no separate coverage engine. The canonical module
# ("Transportation Management", pillar Supply Chain Management) is the same
# entity every KB-seeded test case for this module already resolves to
# (core/knowledge_graph/graph.py::seed_from_kb_entry + find_or_create); the
# 88 reviewed test cases are projected through that SAME existing function,
# not a new one; the 28 scenarios reuse the existing E2E_SCENARIO entity
# type and the same batch/submit_observations() ingestion boundary the P2P/
# H2R/etc scenario builder already uses (core/knowledge_graph/producers/
# e2e_scenario.py is the direct model this follows).
#
# What IS new here (necessarily — nothing existing does this): recording
# WHICH graph entities this collection generation exclusively owns, so its
# rollback can remove exactly those and nothing shared (core.knowledge_graph
# has no other notion of "collection ownership" — modules and test cases are
# global/shared by every existing producer's own design).

KG_MODULE_NAME = "Transportation Management"
KG_MODULE_PILLAR = "SCM"  # core/knowledge_graph/graph.py::_PILLAR_MAP's value — "Supply Chain Management" is that pillar code's display name
KG_SCENARIO_MATURITY_LABEL = "DESIGN_STAGE"
KG_SCENARIO_NOT_EXECUTABLE_LABEL = "NOT_EXECUTABLE"


def _eligible_transportation_management_kb_entries() -> list:
    """Resolves the governed set of reviewed Transportation Management KB
    test_generation entries the SAME way Packet 1A's eligibility system
    already decided it — by querying kb_tc_index for
    eligibility_status='ELIGIBLE' rows whose module is Transportation
    Management and whose content_class is NOT 'DESIGN_REFERENCE' (the
    500-case design-reference library, kept excluded here exactly like it
    is excluded from every other retrieval path), collecting the distinct
    kb_entry_id set, then loading only those KB JSON files. This is a
    QUERY over an existing governance decision, not a new one — the 174
    quarantined rows and the 500 design-reference rows are excluded
    automatically because they were never (or no longer) marked
    eligibility_status='ELIGIBLE' by that existing system, not because of
    any new filtering logic invented here."""
    import core.kb_design_references as _dr  # reuses the same dedicated KNOWLEDGE-domain connection helper
    import core.knowledge_base as _kb

    conn = _dr._conn()
    try:
        rows = conn.execute(
            "SELECT DISTINCT kb_entry_id FROM kb_tc_index "
            "WHERE LOWER(module)=LOWER(?) AND eligibility_status='ELIGIBLE' "
            "AND (content_class IS NULL OR content_class <> 'DESIGN_REFERENCE')",
            (KG_MODULE_NAME,),
        ).fetchall()
    finally:
        conn.close()
    eligible_kb_ids = {r["kb_entry_id"] for r in rows if r["kb_entry_id"]}

    entries = []
    if not _kb.SUBDIR_TG.exists():
        return entries
    for kb_id in eligible_kb_ids:
        matches = list(_kb.SUBDIR_TG.glob(f"kb_{kb_id[:8]}_*.json"))
        for path in matches:
            try:
                entries.append(json.loads(path.read_text()))
            except Exception:
                continue
    return entries


def _quarantined_transportation_management_kb_entry_ids() -> set:
    """The kb_entry_ids kb_tc_index currently marks QUARANTINED (or
    anything other than ELIGIBLE) for Transportation Management, excluding
    design-reference rows — used only to prove/clean up that no
    quarantined content ever ends up counted as graph-validated coverage,
    never to project anything."""
    import core.kb_design_references as _dr
    conn = _dr._conn()
    try:
        rows = conn.execute(
            "SELECT DISTINCT kb_entry_id FROM kb_tc_index "
            "WHERE LOWER(module)=LOWER(?) AND eligibility_status <> 'ELIGIBLE' "
            "AND (content_class IS NULL OR content_class <> 'DESIGN_REFERENCE')",
            (KG_MODULE_NAME,),
        ).fetchall()
    finally:
        conn.close()
    return {r["kb_entry_id"] for r in rows if r["kb_entry_id"]}


def _remove_quarantined_entities_from_graph(kg) -> int:
    """Idempotent cleanup: removes any TEST_CASE graph entity whose
    kb_entry_id belongs to a quarantined (non-ELIGIBLE) KB file for
    Transportation Management — content that should never have counted as
    validated graph coverage. Safe to call every projection: a no-op once
    already clean. Queries kg_entities directly (a scoped, indexed lookup
    by kb_entry_id) rather than KnowledgeGraph.find_entities(), which is a
    paginated browse API (default/typical limit far below this graph's
    total entity count) not meant for an exhaustive scan. Uses
    KnowledgeGraph.remove_entities(), the same primitive the collection-
    owned scenario rollback below uses — this call is NOT collection-owned
    (quarantine is a KB-wide governance fact, not something any one
    collection generation created), so it is never recorded in
    otm_scenario_library_graph_projections and never undone by a
    collection rollback."""
    quarantined_ids = _quarantined_transportation_management_kb_entry_ids()
    if not quarantined_ids:
        return 0
    from core.knowledge_graph.graph import _conn as _kg_conn
    conn = _kg_conn()
    try:
        placeholders = ",".join("?" for _ in quarantined_ids)
        rows = conn.execute(
            f"SELECT id FROM kg_entities WHERE type='test_case' "
            f"AND json_extract(props_json, '$.kb_entry_id') IN ({placeholders})",
            tuple(quarantined_ids),
        ).fetchall()
    finally:
        conn.close()
    to_remove = [r["id"] for r in rows]
    if not to_remove:
        return 0
    return kg.remove_entities(to_remove)


def _scenario_graph_identity_key(canonical_id: str) -> str:
    return f"e2e_otm_{canonical_id.replace('-', '_').lower()}"


async def project_into_knowledge_graph(collection_id: int, actor_id: int) -> dict:
    """Projects this REGISTERED collection's governed content into the
    EXISTING Knowledge Graph:
      1. The 88 reviewed Transportation Management test cases, via the
         SAME core/knowledge_graph/graph.py::seed_from_kb_entry() every
         other module's KB-seeded coverage already uses — creates/merges
         the shared MODULE entity and TEST_CASE entities with deterministic
         ids, so re-running this is a safe upsert, never a duplicate.
      2. The 28 governed scenarios, as E2E_SCENARIO entities (the SAME
         entity type/relationship shape core/knowledge_graph/producers/
         e2e_scenario.py already uses for other scenario builders), linked
         to the module via Relation.PART_OF, tagged DESIGN_STAGE/
         NOT_EXECUTABLE — never TEST_CASE, so they can never inflate
         reviewed test-case coverage counts (get_module_coverage() only
         counts type='test_case').
    Only the 28 scenario entity ids are recorded as owned by this
    collection_id (otm_scenario_library_graph_projections) — the module
    and the 88 test cases are shared graph content, never collection-owned,
    never touched by this collection's rollback. Also runs the idempotent
    quarantined-entity cleanup (not collection-owned, a KB-wide fact)."""
    scenarios = await list_scenarios(collection_id)
    # A concurrent registration may hold BEGIN IMMEDIATE until its coroutine
    # resumes. SQLite's synchronous busy handler must leave that loop free.
    module_eid, entry_count, owned_entity_ids = await asyncio.to_thread(
        _project_graph_content, collection_id, scenarios,
    )
    now = time.time()
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        for eid in owned_entity_ids:
            await conn.execute(
                "INSERT INTO otm_scenario_library_graph_projections (collection_id, entity_id, entity_type, created_at) "
                "VALUES (?,?,?,?) ON CONFLICT(collection_id, entity_id) DO NOTHING",
                (collection_id, eid, "e2e_scenario", now),
            )
        await conn.commit()

    return {
        "module_entity_id": module_eid,
        "test_case_entries_projected": entry_count,
        "scenario_entities_owned": len(owned_entity_ids),
    }


def _project_graph_content(collection_id: int, scenarios: List[dict]):
    from core.knowledge_graph.graph import KnowledgeGraph
    from core.knowledge_graph.entity_types import EntityType as _EntityType
    from core.knowledge_graph.relations import Relation as _Relation
    from core.knowledge_graph.ingestion import Observation, EdgeObservation, ObservationBatch, submit_observations

    kg = KnowledgeGraph()

    # 1. Module (shared, global — find_or_create is the existing idempotent
    # lookup-or-insert every module entity already goes through).
    module_eid = kg.find_or_create(_EntityType.MODULE, KG_MODULE_NAME, {"pillar": KG_MODULE_PILLAR},
                                    governed_global=True)

    # 2. The 88 reviewed test cases — reuse seed_from_kb_entry verbatim,
    # but ONLY for a KB entry that has no test_case entity linked to this
    # module yet. Confirmed live: for every one of the 11 eligible
    # Transportation Management KB files, seed_from_kb_entry()'s per-test-
    # case entity_id (`tc_{kb_id[:8]}_{tc_id_val[:8]}`) collapses ALL of
    # that file's test cases onto ONE entity id whenever a test case's own
    # tc_id happens to start with the same 8 characters as its kb_id — the
    # exact convention this 11-file set uses (`{kb_id[:8]}-00N`). Every one
    # of the 88 test cases was already correctly present in the graph
    # (real, unique entity ids, from whatever pipeline originally ingested
    # them) before this packet touched anything; calling seed_from_kb_entry
    # again added one spurious, collided duplicate per file (99 instead of
    # 88 — confirmed against the live DB and traced to this exact cause).
    # This is a pre-existing defect in seed_from_kb_entry() itself (shared,
    # platform-wide code, not otm-specific) — out of this packet's scope to
    # fix at the root, so it is worked around here by skipping re-seeding
    # for any KB entry this module already has test_case coverage for,
    # which also happens to be the correct idempotent behavior regardless.
    from core.knowledge_graph.graph import seed_from_kb_entry, _conn as _kg_conn
    test_case_entries = _eligible_transportation_management_kb_entries()
    already_projected_kb_ids = set()
    if module_eid:
        conn = _kg_conn()
        try:
            rows = conn.execute(
                "SELECT DISTINCT json_extract(tc.props_json,'$.kb_entry_id') AS kbid "
                "FROM kg_edges e "
                "JOIN kg_entities tc ON tc.id=e.from_id AND tc.type='test_case' "
                "WHERE e.to_id=?",
                (module_eid,),
            ).fetchall()
            already_projected_kb_ids = {r[0] for r in rows if r[0]}
        finally:
            conn.close()
    for entry in test_case_entries:
        kb_id = entry.get("kb_id", "")
        if kb_id in already_projected_kb_ids:
            continue
        try:
            seed_from_kb_entry(kg, entry)
        except Exception as e:
            logger.warning("project_into_knowledge_graph: seed_from_kb_entry failed for %s: %s",
                            kb_id[:8] if kb_id else "?", e)

    _remove_quarantined_entities_from_graph(kg)

    # 3. The 28 scenarios — E2E_SCENARIO entities, PART_OF the module,
    # explicitly non-executable/design-stage.
    owned_entity_ids: List[str] = []
    for s in scenarios:
        identity_key = _scenario_graph_identity_key(s["canonical_id"])
        observations = [
            Observation(
                ref="scenario:0", entity_type=_EntityType.E2E_SCENARIO, name=s["title"],
                props={
                    "canonical_id": s["canonical_id"],
                    "journey_name": s["journey_name"],
                    "source_maturity": s["source_maturity"],
                    "ai_functional_review_status": s["ai_functional_review_status"],
                    "automation_design_classification": s["automation_design_classification"],
                    "oracle_source_url": s.get("oracle_source_url"),
                    "graph_maturity": KG_SCENARIO_MATURITY_LABEL,
                    "graph_execution_status": KG_SCENARIO_NOT_EXECUTABLE_LABEL,
                    "executable": False,
                },
                origin="document_extraction", source_ref=str(collection_id), identity_key=identity_key,
            ),
            Observation(
                ref="mod:0", entity_type=_EntityType.MODULE, name=KG_MODULE_NAME, props={},
                origin="document_extraction", source_ref=str(collection_id), identity_key=module_eid,
            ),
        ]
        edges = [EdgeObservation(from_ref="scenario:0", to_ref="mod:0", relation=_Relation.PART_OF,
                                   origin="document_extraction")]
        batch = ObservationBatch(project_id="", source_type="document_extraction",
                                   observations=observations, edges=edges)
        result = submit_observations(kg, batch)
        scenario_eid = result.ref_to_id.get("scenario:0")
        if scenario_eid:
            owned_entity_ids.append(scenario_eid)

    return module_eid, len(test_case_entries), owned_entity_ids


async def rollback_scenario_library_graph_projection(collection_id: int) -> int:
    """Removes ONLY the graph entities otm_scenario_library_graph_projections
    records as owned by this exact collection_id (the 28 E2E_SCENARIO
    entities) — never the shared MODULE entity, never any TEST_CASE
    entity, never another collection's or another project's entities.
    Idempotent: a collection with no recorded projection (never projected,
    or already rolled back) is a safe no-op. Returns the number of entity
    rows actually removed from the graph."""
    async with _repo.connection(DatabaseDomain.AUTOMATION) as conn:
        conn.row_factory = aiosqlite.Row
        async with conn.execute(
            "SELECT entity_id FROM otm_scenario_library_graph_projections WHERE collection_id=?",
            (collection_id,),
        ) as cur:
            rows = await cur.fetchall()
        owned_ids = [r["entity_id"] for r in rows]

        if owned_ids:
            from core.knowledge_graph.graph import KnowledgeGraph
            removed = KnowledgeGraph().remove_entities(owned_ids)
        else:
            removed = 0

        await conn.execute("DELETE FROM otm_scenario_library_graph_projections WHERE collection_id=?", (collection_id,))
        await conn.commit()

    return removed
