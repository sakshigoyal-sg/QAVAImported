"""The dedicated HCM client account: demo2's menu, its own organisation, no committed password."""
import asyncio

from core import seed_accounts


def _acct(email):
    return next(a for a in seed_accounts.CORE_ACCOUNTS if a["email"] == email)


def test_hcm_account_matches_demo2_menu_in_its_own_org():
    hcm, demo2 = _acct("hcm@infobeans.com"), _acct("demo2@infobeans.com")
    assert hcm["allowed_features"] == demo2["allowed_features"]
    assert hcm["role"] == "project_admin" and hcm["theme_variant"] == demo2["theme_variant"]
    assert hcm["org_name"] and hcm["org_name"] != demo2["org_name"]
    assert hcm["default_password"] == ""     # no password is committed


def test_hcm_account_is_not_created_without_its_password_variable(monkeypatch):
    monkeypatch.delenv("HCM_PASSWORD", raising=False)
    monkeypatch.setenv("ENV", "development")
    created = []

    async def fake_create(email, *a, **k):
        created.append(email)
        return {"id": 1}

    async def fake_org(name):
        return 1

    import core.database as db
    monkeypatch.setattr(db, "create_user_with_role", fake_create)
    monkeypatch.setattr(db, "ensure_organization", fake_org)
    asyncio.run(seed_accounts.ensure_core_accounts())
    assert "hcm@infobeans.com" not in created
    assert "demo2@infobeans.com" in created      # the others still provision in development
