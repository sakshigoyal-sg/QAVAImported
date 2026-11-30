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

VAPT-001 (2026-11-10): the committed defaults are used only when ENV is
explicitly development/dev/test — with ENV unset an account without its
variable is not created. And a default never overwrites an existing
account's password: only an explicitly set variable rotates it.
"""
import logging
import os
from core.env import env_value

logger = logging.getLogger(__name__)

# demo1's feature scope (Phase 5 — client presentation readiness, 2026-08-06):
# a coherent enterprise-testing-platform story — Project Overview (landing),
# Automation, Release Assurance (relabeled "impact"), Process Map (relabeled
# "platform-kg"), Generate Tests. Non-empty allowed_features on a user row
# already makes static/portal.js::_applyFeatureScope() hide every other nav
# item AND force the Lite/Enterprise mode switcher off (see _scopedAccount),
# so listing the pages demo1 keeps is sufficient — no separate "hide Lite
# mode" flag needed. Order matters: _applyFeatureScope() now navigates a
# scoped account to allowed[0] on login (see portal.js), so "projects" must
# stay first for demo1 to land on the Project Command Center.
DEMO1_ALLOWED_FEATURES = ",".join([
    "projects", "test-mgmt", "run-history", "automation", "impact", "config", "platform-kg", "testgen", "fdd",
    # Added 2026-10-05: Configuration Review's BU-vs-reference comparison and
    # Feature Adoption (release features vs. this project's scope) both
    # shipped as real, client-facing capabilities before this list was last
    # updated, so they were silently hidden from the only two accounts that
    # read this list at all — every unscoped account already saw them.
    "config-review", "feature-adoption",
    # Added 2026-10-26: Release Explorer (every 26D change by pillar/module).
    "release-explorer",
])

# demo2's feature scope (Phase 8 — second scoped client-demo account, started
# as demo1's exact page set; Demo2 Journey extension — 2026-09-03 — adds four
# pages demo1 does NOT get, to also showcase Knowledge Base, Knowledge Graph
# SME review, video-to-test-case analysis, and the RAG Copilot in this
# account's walkthrough. Deliberately its own list now, not an alias of
# DEMO1_ALLOWED_FEATURES, so demo1 stays byte-for-byte unaffected.
DEMO2_ALLOWED_FEATURES = ",".join([
    "projects", "test-mgmt", "run-history", "automation", "impact", "config", "platform-kg", "testgen", "fdd",
    "kb", "platform-review", "video", "copilot",
    # Added 2026-10-05 — see DEMO1_ALLOWED_FEATURES' comment above.
    "config-review", "feature-adoption",
    # Added 2026-10-26: Release Explorer (every 26D change by pillar/module).
    "release-explorer",
])

# Org-level project visibility (Part A, 2026-08-11). Each account carries an
# `org_name`; ensure_core_accounts() resolves it to a real organizations.id
# once per boot (idempotent lookup-or-insert) and stamps it on the user row,
# so org_admin/super_admin can later see every project in their own org while
# non-admins stay owner-only. CRITICAL: demo1 and demo2 are two deliberately-
# isolated client demo stories (different personas, themes, project data) —
# they MUST stay in different orgs, or one demo account would start seeing the
# other's projects. The two super_admins bypass org scoping entirely, but keep
# a populated org for consistency.
CORE_ACCOUNTS = [
    {
        "email": "shailesh.goyal@infobeans.com",
        "username": "Shailesh Goyal",
        "role": "super_admin",
        "password_env": "SUPERADMIN_PASSWORD",
        "default_password": "AHFr0cks!!",
        "allowed_features": "",
        "theme_variant": "",
        "org_name": "InfoBeans Internal",
    },
    {
        # Second admin account (2026-08-11) — unscoped super_admin, same
        # provisioning pattern as the owner account above.
        "email": "oracleadmin@infobeans.com",
        "username": "Oracle Admin",
        "role": "super_admin",
        "password_env": "ORACLEADMIN_PASSWORD",
        "default_password": "Oracle@2026",
        "allowed_features": "",
        "theme_variant": "",
        "org_name": "InfoBeans Internal",
    },
    {
        # Was presented client-facing as "Sarah Mitchell, Test Manager"
        # (Phase 5); changed 2026-09-30 per explicit request to show the
        # real account owner's name instead — the login email stays
        # demo1@infobeans.com, but the username field (rendered wherever the
        # UI shows the logged-in user's name) is this, so no separate
        # display-name mapping is needed anywhere.
        "email": "demo1@infobeans.com",
        "username": "Shailesh Goyal",
        "role": "project_admin",
        "password_env": "DEMO1_PASSWORD",
        "default_password": "Oracle@2026",
        "allowed_features": DEMO1_ALLOWED_FEATURES,
        "theme_variant": "",
        "org_name": "Acme Manufacturing",
    },
    {
        # Second scoped client-demo persona (Phase 8) — displayed as
        # "InfoBeans Admin" for a distinct HCM/Finance implementation story
        # (InfoBeans GBU), rendered in the opkey-inspired purple/
        # lavender theme instead of InfoBeans red/charcoal. See
        # static/style.css's :root[data-brand="opkey"] block and
        # static/portal.js's _applyThemeVariant().
        "email": "demo2@infobeans.com",
        "username": "InfoBeans Admin",
        "role": "project_admin",
        "password_env": "DEMO2_PASSWORD",
        "default_password": "Oracle@2026",
        "allowed_features": DEMO2_ALLOWED_FEATURES,
        "theme_variant": "opkey",
        "org_name": "InfoBeans GBU",
    },
    {
        # Dedicated client-demo account for the HCM implementation project (2026-11-30):
        # demo2's menu, features and theme, in its own organisation so it sees only that
        # project (see scripts/assign_project_to_user.py, which moves project 230 to it).
        # No committed default password: it is created only when HCM_PASSWORD is set.
        "email": "hcm@infobeans.com",
        "username": "InfoBeans HCM",
        "role": "project_admin",
        "password_env": "HCM_PASSWORD",
        "default_password": "",
        "allowed_features": DEMO2_ALLOWED_FEATURES,
        "theme_variant": "opkey",
        "org_name": "InfoBeans HCM",
    },
]


# ENV values in which a core account with no *_PASSWORD variable may be created with
# its committed default password. Anything else, including ENV unset, never uses them.
_DEFAULT_PASSWORD_ENVS = frozenset({"development", "dev", "test"})


def _acct_label(acct: dict) -> str:
    """How a core account is named in a log line (PRIV-006): by the name of its
    password variable, which identifies the account without printing an email."""
    return "account[%s]" % acct.get("password_env", "?")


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
    from core.database import create_user_with_role, ensure_organization

    org_ids: dict = {}  # org_name -> id, resolved once, reused across accounts
    ensured: list = []
    # VAPT-001 (2026-11-10): the committed default passwords are an explicit opt-in for
    # local development only. Before this, any environment that merely forgot
    # ENV=production (the default was "development") provisioned the two super_admin
    # accounts with passwords sitting in git, and re-applied them on every restart.
    env_name = env_value()
    defaults_allowed = env_name in _DEFAULT_PASSWORD_ENVS
    for acct in CORE_ACCOUNTS:
        try:
            env_password = os.environ.get(acct["password_env"], "").strip()
            if not env_password and (not defaults_allowed or not acct.get("default_password")):
                # Skip creation; an existing account keeps whatever password it already has.
                logger.error("[seed_accounts] %s is not set and ENV=%r is not development/test: NOT "
                             "provisioning %s with the committed default password. Set %s to create "
                             "or rotate it.", acct["password_env"], env_name or "(unset)",
                             _acct_label(acct), acct["password_env"])
                continue
            password = env_password or acct["default_password"]
            hashed = await asyncio.to_thread(hash_password, password)
            org_name = acct.get("org_name", "").strip()
            org_id = None
            if org_name:
                if org_name not in org_ids:
                    org_ids[org_name] = await ensure_organization(org_name)
                org_id = org_ids[org_name]
            created = await create_user_with_role(acct["email"], acct["username"], hashed, acct["role"],
                                         acct.get("allowed_features", ""), acct.get("theme_variant", ""),
                                         org_id=org_id,
                                         # Only an explicitly set variable rotates an existing
                                         # account's password; the default never overwrites one.
                                         update_password=bool(env_password))
            ensured.append("id=%s" % (created or {}).get("id", "?"))
        except Exception as exc:
            logger.warning("[seed_accounts] Could not provision %s: %s", _acct_label(acct), exc)
    # PRIV-006: account ids, never email addresses, in the log.
    logger.info("[seed_accounts] Core accounts ensured: %s", ", ".join(ensured) or "(none)")
