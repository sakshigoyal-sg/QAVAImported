"""demo1 carries demo2's page set (it now shows the HCM implementation project)."""
from core import seed_accounts


def test_demo1_and_demo2_share_one_menu():
    by = {a["email"]: a for a in seed_accounts.CORE_ACCOUNTS}
    assert by["demo1@infobeans.com"]["allowed_features"] == by["demo2@infobeans.com"]["allowed_features"]
    assert "projects" in by["demo1@infobeans.com"]["allowed_features"].split(",")[0]
    assert not any(a["email"] == "hcm@infobeans.com" for a in seed_accounts.CORE_ACCOUNTS)
