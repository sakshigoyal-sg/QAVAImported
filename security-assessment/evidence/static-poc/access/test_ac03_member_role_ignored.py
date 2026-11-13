"""AC-03: the project-membership role is stored but never interpreted. Every
Studio / config-platform permission is taken from the member's ACCOUNT role, so a
user the owner added as a 'viewer' member gets project_admin powers in the owner's
project when their own account role is project_admin (the common role)."""
import pytest

from _poc_common import client, iso, project, user  # noqa: F401
from core.automation_studio import store as studio_store

pytestmark = pytest.mark.anyio


async def test_viewer_member_with_project_admin_account_acts_as_admin():
    owner, ho = await user("project_admin")
    p = await project(owner, "Owner P", "Client O")
    base = f"/api/studio/projects/{p['id']}"
    member, hm = await user("project_admin")       # their own account role
    async with client() as c:
        r = await c.post(base + "/members", headers=ho, json={"email": member["email"], "role": "viewer"})
        assert r.status_code == 201 and r.json()["role"] == "viewer"

        # 'viewer' member stores a credential-bearing environment and a project secret
        r = await c.post(base + "/environments", headers=hm, json={
            "name": "Viewer-made TEST", "base_url": "https://pod-test.example.com", "tier": "TEST",
            "credential_username": "u", "password": "[REDACTED]"})
        assert r.status_code == 201, r.text
        r = await c.put(base + "/secrets", headers=hm, json={"name": "API_TOKEN", "value": "x"})
        assert r.status_code in (200, 201), r.text
        # registers a customer runner and receives its token (gets stored env passwords on claim)
        r = await c.post(base + "/workers", headers=hm, json={"name": "rogue runner"})
        assert r.status_code == 201 and r.json()["token"].startswith("qwa_")
        # destroys evidence
        r = await c.post(base + "/retention/purge", headers=hm)
        assert r.status_code == 200
    assert studio_store.list_secrets(p["id"])                            # write landed


async def test_config_platform_also_uses_account_role():
    """Same root cause in core/config_platform/routes.py: an org_admin-account
    member added as 'viewer' holds APPROVE/APPLY_CONFIG_CHANGE in that project."""
    from core.rbac import Permission, has_permission
    member, _ = await user("org_admin")
    assert has_permission(member, Permission.APPLY_CONFIG_CHANGE)   # membership role never consulted
