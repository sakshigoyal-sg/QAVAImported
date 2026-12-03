"""Conflict-resistant export seam for later Oracle portal integration."""

import hashlib, json
from typing import Dict, List
from .package import export_flow_package


def build_portal_import_bundle(
    project_ref: str, cases: List[Dict], suites: List[Dict], plans: List[Dict], flows: list, signing_key: bytes
) -> Dict:
    payload = {
        "contract": "fusion-test-studio.portal-import",
        "version": "1.0.0",
        "project_ref": project_ref,
        "disposition": "DRAFT_ONLY",
        "test_cases": cases,
        "suites": suites,
        "plans": plans,
        "flows": [export_flow_package(f, signing_key) for f in flows],
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    payload["bundle_hash"] = hashlib.sha256(raw).hexdigest()
    return payload


def validate_import_bundle(bundle: Dict):
    if bundle.get("contract") != "fusion-test-studio.portal-import" or bundle.get("version") != "1.0.0":
        raise ValueError("unsupported import contract")
    if bundle.get("disposition") != "DRAFT_ONLY":
        raise ValueError("bundle cannot bypass draft review")
    supplied = bundle.get("bundle_hash")
    body = {k: v for k, v in bundle.items() if k != "bundle_hash"}
    expected = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    if supplied != expected:
        raise ValueError("bundle integrity failure")
