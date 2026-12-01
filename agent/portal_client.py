"""
Portal REST client — thin httpx wrapper around the InfoBeans QAVA API.
Handles JWT auth (login once, refresh on 401), all endpoints the agent needs.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class PortalClient:
    """Async HTTP client for InfoBeans QAVA."""

    def __init__(self, base_url: str, email: str, password: str, timeout: float = 60.0):
        self.base_url = base_url.rstrip("/")
        self.email = email
        self.password = password
        self.timeout = timeout
        self._token: str | None = None
        self._client: httpx.AsyncClient | None = None

    # ── Lifecycle ──────────────────────────────────────────────────────────────

    async def __aenter__(self):
        self._client = httpx.AsyncClient(timeout=self.timeout)
        await self._login()
        return self

    async def __aexit__(self, *_):
        if self._client:
            await self._client.aclose()

    async def _login(self):
        resp = await self._client.post(
            f"{self.base_url}/auth/login",
            json={"email": self.email, "password": self.password},
        )
        resp.raise_for_status()
        body = resp.json()
        self._token = body["access_token"]
        # PRIV-006: the account id, not the email address
        logger.info("[PortalClient] Authenticated as user id %s", (body.get("user") or {}).get("id", "?"))

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._token}"}

    async def _get(self, path: str, **kwargs) -> Any:
        resp = await self._client.get(
            f"{self.base_url}{path}", headers=self._headers(), **kwargs
        )
        if resp.status_code == 401:
            await self._login()
            resp = await self._client.get(
                f"{self.base_url}{path}", headers=self._headers(), **kwargs
            )
        resp.raise_for_status()
        return resp.json()

    async def _post(self, path: str, **kwargs) -> Any:
        resp = await self._client.post(
            f"{self.base_url}{path}", headers=self._headers(), **kwargs
        )
        if resp.status_code == 401:
            await self._login()
            resp = await self._client.post(
                f"{self.base_url}{path}", headers=self._headers(), **kwargs
            )
        resp.raise_for_status()
        return resp.json()

    async def _delete(self, path: str) -> Any:
        resp = await self._client.delete(
            f"{self.base_url}{path}", headers=self._headers()
        )
        if resp.status_code == 401:
            await self._login()
            resp = await self._client.delete(
                f"{self.base_url}{path}", headers=self._headers()
            )
        resp.raise_for_status()
        return resp.json()

    # ── Portal API ─────────────────────────────────────────────────────────────

    async def get_health(self) -> dict:
        """Check portal health — returns basic system status."""
        try:
            resp = await self._client.get(f"{self.base_url}/health", timeout=10.0)
            return resp.json() if resp.status_code == 200 else {"status": "unreachable", "code": resp.status_code}
        except Exception as e:
            return {"status": "error", "error": str(e)}

    async def list_history(self, limit: int = 20) -> list[dict]:
        """Return job history for the agent's own account (latest first)."""
        data = await self._get("/history")
        jobs = data.get("jobs", data) if isinstance(data, dict) else data
        return jobs[:limit] if isinstance(jobs, list) else []

    async def get_all_activity(self, limit: int = 200, job_type: str = "") -> dict:
        """
        Return ALL users' activity — every job type plus KB uploads.
        Requires the /agent/activity endpoint (added to app.py).
        """
        params = {"limit": limit}
        if job_type:
            params["job_type"] = job_type
        return await self._get("/agent/activity", params=params)

    async def get_job_status(self, job_id: str) -> dict:
        """Fetch a single job's status and stats."""
        return await self._get(f"/status/{job_id}")

    async def get_kb_entries(self, entry_type: str = "") -> list[dict]:
        """List knowledge base entries, optionally filtered by type."""
        params = {"type": entry_type} if entry_type else {}
        data = await self._get("/kb/entries", params=params)
        return data if isinstance(data, list) else []

    async def get_kb_stats(self) -> dict:
        """Return KB aggregate stats."""
        return await self._get("/kb/stats")

    async def upload_kb_json(self, entry_type: str, content: dict, module: str = "") -> dict:
        """Upload a JSON entry to the knowledge base."""
        import json as _json
        files = {
            "file": (
                f"agent_{entry_type}.json",
                _json.dumps(content).encode(),
                "application/json",
            )
        }
        data = {"entry_type": entry_type, "as_draft": "true"}   # CR-53: agent writes wait for human approval
        if module:
            data["module"] = module
        resp = await self._client.post(
            f"{self.base_url}/kb/upload",
            headers=self._headers(),
            files=files,
            data=data,
            timeout=30.0,
        )
        if resp.status_code == 401:
            await self._login()
            resp = await self._client.post(
                f"{self.base_url}/kb/upload",
                headers=self._headers(),
                files=files,
                data=data,
                timeout=30.0,
            )
        resp.raise_for_status()
        return resp.json()

    async def upload_kb_text(self, title: str, content: str, module: str = "", source: str = "") -> dict:
        """Upload plain-text training content (business process / oracle knowledge)."""
        files = {
            "file": (
                f"{title[:40].replace(' ', '_')}.txt",
                content.encode("utf-8"),
                "text/plain",
            )
        }
        data = {"entry_type": "business_process", "as_draft": "true"}   # CR-53
        if module:
            data["module"] = module
        resp = await self._client.post(
            f"{self.base_url}/kb/upload",
            headers=self._headers(),
            files=files,
            data=data,
            timeout=30.0,
        )
        if resp.status_code == 401:
            await self._login()
            resp = await self._client.post(
                f"{self.base_url}/kb/upload",
                headers=self._headers(),
                files=files,
                data=data,
                timeout=30.0,
            )
        resp.raise_for_status()
        return resp.json()
