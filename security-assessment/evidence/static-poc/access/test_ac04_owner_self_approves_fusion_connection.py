"""AC-04: Fusion (FSCR) connections are a platform-admin-only domain (Setup page,
require_privileged, bounded 1-365 day approval). But the generic copilot
environment-profile routes let the PROJECT OWNER (project_admin) approve the same
environment_profiles row with any or no expiry, satisfying the config_read gate
for real Fusion-pod reads, overwriting the admin's approval, or deactivating it."""
import time

import pytest

import core.database as _database
import core.fusion_environment as fe
from _poc_common import client, iso, project, user  # noqa: F401
from core.config_platform import store as cp_store

pytestmark = pytest.mark.anyio


async def _registered_connection(owner, p):
    prof = await _database.create_environment_profile(p["id"], None, "Owner DEV", "dev", "https://pod.example.com",
                                                      "", "fscr-pkce:Owner DEV", "L4", "fscr",
                                                      ["config_read", "config_write"], owner["id"])
    cp_store.create_connection(prof["id"], p["id"], "DEV", "Owner DEV", "https://pod.example.com", "", "cid", "", {},
                               owner["id"])
    return prof


async def test_owner_bypasses_platform_admin_approval_for_fusion_reads(monkeypatch):
    called = []
    monkeypatch.setattr(fe, "snapshot_departments", lambda *a, **k: called.append(a))   # no FSCR / no network
    owner, ho = await user("project_admin")
    p = await project(owner)
    prof = await _registered_connection(owner, p)
    snap = f"/api/config-platform/projects/{p['id']}/snapshots"
    async with client() as c:
        r = await c.post(snap, headers=ho, json={"environment_id": prof["id"]})
        assert r.status_code == 403 and "not been approved" in r.text          # gate holds before
        # owner (not a platform admin) approves it himself, with NO expiry
        r = await c.post(f"/api/copilot/projects/{p['id']}/environments/{prof['id']}/approve", headers=ho, json={})
        assert r.status_code == 200, r.text
        assert r.json()["approval_owner_id"] == owner["id"] and r.json()["approval_expires_at"] is None
        r = await c.post(snap, headers=ho, json={"environment_id": prof["id"]})
    assert r.status_code == 200 and r.json() == {"started": True}                # real pod read now authorised
    assert called


async def test_owner_overwrites_admin_approval_and_expiry(monkeypatch):
    owner, ho = await user("project_admin")
    p = await project(owner)
    prof = await _registered_connection(owner, p)
    admin, hs = await user("super_admin")
    async with client() as c:
        r = await c.post(f"/api/config-platform/projects/{p['id']}/connections/{prof['id']}/approve", headers=hs,
                         json={"days": 1})
        assert r.status_code == 200
        far = time.time() + 50 * 365 * 86400
        r = await c.post(f"/api/copilot/projects/{p['id']}/environments/{prof['id']}/approve", headers=ho,
                         json={"approval_expires_at": far})
        assert r.status_code == 200
    got = await _database.get_environment_profile(p["id"], prof["id"])
    assert got["approval_owner_id"] == owner["id"] and got["approval_expires_at"] == far   # admin approval replaced
