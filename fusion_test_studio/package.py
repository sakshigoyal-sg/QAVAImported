"""Canonical signed package boundary for later portal import."""

import hashlib
import hmac
import json
from typing import Any, Dict

from .contracts import FlowDefinition, contract_envelope
from . import SCHEMA_VERSION


class PackageIntegrityError(ValueError):
    pass


def _canonical(value: Dict[str, Any]) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def export_flow_package(flow: FlowDefinition, signing_key: bytes) -> Dict[str, Any]:
    if len(signing_key) < 32:
        raise PackageIntegrityError("signing key must contain at least 32 bytes")
    envelope = contract_envelope("FUSION_AUTOMATION_FLOW", flow.to_dict())
    digest = hashlib.sha256(_canonical(envelope)).hexdigest()
    signature = hmac.new(signing_key, digest.encode("ascii"), hashlib.sha256).hexdigest()
    return {**envelope, "content_hash": digest, "signature": signature, "import_disposition": "DRAFT_ONLY"}


def verify_flow_package(package: Dict[str, Any], signing_key: bytes) -> None:
    required = {"schema_version", "kind", "payload", "content_hash", "signature", "import_disposition"}
    if set(package) != required or package["import_disposition"] != "DRAFT_ONLY":
        raise PackageIntegrityError("invalid package envelope")
    if package["schema_version"] != SCHEMA_VERSION or package["kind"] != "FUSION_AUTOMATION_FLOW":
        raise PackageIntegrityError("unsupported package contract")
    envelope = {key: package[key] for key in ("schema_version", "kind", "payload")}
    digest = hashlib.sha256(_canonical(envelope)).hexdigest()
    signature = hmac.new(signing_key, digest.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(digest, package["content_hash"]) or not hmac.compare_digest(
        signature, package["signature"]
    ):
        raise PackageIntegrityError("package integrity verification failed")
