"""Bidirectional, project-bound Recorder Agent ↔ Portal synchronization."""

import hashlib
import hmac
import json
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlparse


class PortalSyncError(RuntimeError):
    pass


@dataclass(frozen=True)
class PairingContext:
    session_id: str
    project_id: int
    portal_base_url: str
    exchange_token: str
    expires_at_epoch: int
    environment_ref: str
    requested_test_case_id: Optional[str] = None

    def validate(self) -> None:
        parsed = urlparse(self.portal_base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise PortalSyncError("invalid portal URL")
        if parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "localhost"}:
            raise PortalSyncError("remote portal pairing requires HTTPS")
        if self.project_id <= 0 or not self.session_id or len(self.exchange_token) < 32:
            raise PortalSyncError("invalid project-bound pairing context")
        if self.expires_at_epoch <= int(time.time()):
            raise PortalSyncError("pairing context has expired")


def build_recording_delivery(
    pairing: PairingContext,
    flow: Dict[str, Any],
    test_case: Dict[str, Any],
    signing_key: bytes,
    delivery_id: Optional[str] = None,
) -> Dict[str, Any]:
    pairing.validate()
    if len(signing_key) < 32:
        raise PortalSyncError("agent signing key is too short")
    payload = {
        "contract": "infobeans.recorder-delivery",
        "version": "1.0.0",
        "delivery_id": delivery_id or str(uuid.uuid4()),
        "session_id": pairing.session_id,
        "project_id": pairing.project_id,
        "environment_ref": pairing.environment_ref,
        "requested_test_case_id": pairing.requested_test_case_id,
        "import_disposition": "DRAFT_ONLY",
        "test_case": test_case,
        "automation_flow": flow,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    payload["content_hash"] = hashlib.sha256(canonical).hexdigest()
    payload["signature"] = hmac.new(signing_key, canonical, hashlib.sha256).hexdigest()
    return payload


class PortalSyncClient:
    """Transport-injected client; bearer token is never persisted in a flow."""

    def __init__(self, pairing: PairingContext, transport: Callable[[str, str, Dict[str, str], Optional[Dict]], Dict]):
        pairing.validate()
        self.pairing = pairing
        self.transport = transport

    def pull_context(self) -> Dict[str, Any]:
        return self.transport(
            "GET",
            f"{self.pairing.portal_base_url}/api/recorder/sessions/{self.pairing.session_id}/context",
            self._headers(),
            None,
        )

    def push_draft(self, delivery: Dict[str, Any]) -> Dict[str, Any]:
        if (
            delivery.get("project_id") != self.pairing.project_id
            or delivery.get("session_id") != self.pairing.session_id
        ):
            raise PortalSyncError("delivery does not match the paired project/session")
        result = self.transport(
            "POST",
            f"{self.pairing.portal_base_url}/api/recorder/sessions/{self.pairing.session_id}/drafts",
            self._headers(),
            delivery,
        )
        if result.get("status") not in {"DRAFT_CREATED", "IDEMPOTENT_REPLAY"}:
            raise PortalSyncError("portal did not accept the governed draft")
        return result

    def _headers(self) -> Dict[str, str]:
        self.pairing.validate()
        return {"Authorization": f"Bearer {self.pairing.exchange_token}", "Content-Type": "application/json"}
