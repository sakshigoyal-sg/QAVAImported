"""
Fixed internal-user account provisioning (2026-07-27).

Single source of truth for "which accounts must exist" — imported both by
app.py's startup (non-destructive: creates/repairs these 3 accounts on every
boot, never touches anything else) and by scripts/seed_users.py (destructive:
wipes every account first, for an explicit manual reset).

WHY THIS RUNS ON EVERY STARTUP, NOT JUST ONCE
data/portal.db is gitignored (data/*.db) and rightly so — it's runtime state,
not something to commit. That means every machine we develop on, and every
future cloud instance, starts from an EMPTY database. A one-time local script
run doesn't travel with the code. Calling ensure_core_accounts() from
app.py's lifespan makes "these 3 accounts exist with the right role" a
property of the running application, portable to any environment, instead of
a manual step someone has to remember to repeat.

WHY PASSWORDS HAVE AN ENV VAR OVERRIDE
The literal passwords below are what was asked for on dev machines. For a
real cloud deployment, set SUPERADMIN_PASSWORD / DEMO1_PASSWORD /
DEMO2_PASSWORD in the environment — the code below prefers the env var and
only falls back to these defaults when unset, so cloud hosting doesn't have
to ship with a password that's sitting in git history. Rotate a password by
setting the env var and restarting; ensure_core_accounts() re-hashes and
updates on every boot.
"""
import logging
import os

logger = logging.getLogger(__name__)

# demo1's feature scope: enterprise-mode-only, with Vision Plus, Test
# Estimation, Copilot Admin, SME Review Queue, Agent Mesh, Test Chat,
# Knowledge Base, and Platform Dashboard hidden per 2026-07-30 requests.
# Non-empty allowed_features on a user row already makes
# static/portal.js::_applyFeatureScope() hide every other nav item AND force
# the Lite/Enterprise mode switcher off (see _scopedAccount), so listing the
# pages demo1 keeps is sufficient — no separate "hide Lite mode" flag needed.
# In-page element hides (scope/active-modules fields, model inputs, etc.) are
# handled client-side in portal.js's _applyDemo1Restrictions(), gated on this
# same account's email — never touches any other user's UI.
DEMO1_ALLOWED_FEATURES = ",".join([
    "testgen", "impact", "config", "fdd",
    "copilot", "platform-kg",
    "taxonomy-coverage", "platform-intel", "history",
])

CORE_ACCOUNTS = [
    {
        "email": "shailesh.goyal@infobeans.com",
        "username": "Shailesh Goyal",
        "role": "super_admin",
        "password_env": "SUPERADMIN_PASSWORD",
        "default_password": "AHFr0cks!!",
        "allowed_features": "",
    },
    {
        "email": "demo1@infobeans.com",
        "username": "Demo User 1",
        "role": "user",
        "password_env": "DEMO1_PASSWORD",
        "default_password": "Oracle@2026",
        "allowed_features": DEMO1_ALLOWED_FEATURES,
    },
    {
        "email": "demo2@infobeans.com",
        "username": "Demo User 2",
        "role": "user",
        "password_env": "DEMO2_PASSWORD",
        "default_password": "Oracle@2026",
        "allowed_features": "",
    },
]


async def ensure_core_accounts() -> None:
    """Create or repair the fixed account set. Upsert-only — never deletes or
    touches any other account, so it's safe to call unconditionally on every
    server start, including against a DB that already has other users (e.g.
    once a future admin UI lets super_admin create additional accounts).
    Non-fatal: one account failing to provision (e.g. a locked DB file during
    a concurrent migration) logs a warning and does not stop the others or
    block server startup.
    """
    import asyncio
    from core.auth import hash_password
    from core.database import create_user_with_role

    for acct in CORE_ACCOUNTS:
        try:
            password = os.environ.get(acct["password_env"], "").strip() or acct["default_password"]
            hashed = await asyncio.to_thread(hash_password, password)
            await create_user_with_role(acct["email"], acct["username"], hashed, acct["role"],
                                         acct.get("allowed_features", ""))
        except Exception as exc:
            logger.warning("[seed_accounts] Could not provision %s: %s", acct["email"], exc)
    logger.info("[seed_accounts] Core accounts ensured: %s", ", ".join(a["email"] for a in CORE_ACCOUNTS))
