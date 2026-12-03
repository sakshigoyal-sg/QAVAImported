"""
Role-Based Access Control for the Oracle AI Engineering Platform.

Five roles (least → most privileged):
  viewer → analyst → project_admin → org_admin → super_admin

Usage in FastAPI routes:
  @app.post("/api/kb/{kb_id}/approve")
  async def approve(kb_id: str, user=Depends(require_permission(Permission.APPROVE_KB))):
      ...

Legacy "user" role maps to analyst permissions for backward compatibility.
"""
from enum import Enum
from typing import Set

from fastapi import Depends, HTTPException, Request, status


class Permission(str, Enum):
    VIEW_JOBS      = "view_jobs"
    CREATE_JOB     = "create_job"
    VIEW_KB        = "view_kb"
    CREATE_KB      = "create_kb"
    APPROVE_KB     = "approve_kb"
    DELETE_KB      = "delete_kb"
    VIEW_AUDIT        = "view_audit"
    MANAGE_USERS      = "manage_users"
    MANAGE_PLUGINS    = "manage_plugins"
    MANAGE_INGESTION  = "manage_ingestion"  # tenant-scoped KB governance views (quarantine, eligibility audit/health). VAPT-012: platform-global ingestion triggers/logs/sources and OTM library register/rollback are require_super_admin(), not this
    APPROVE_AUTOMATION = "approve_automation"  # map generated steps into the executable-step vocabulary (Phase 4)
    EXECUTE_AUTOMATION = "execute_automation"  # trigger a real automated run against Oracle Fusion (Phase 4)
    PLAN_CONFIG_CHANGE    = "plan_config_change"     # draft/propose a Fusion configuration change (config platform)
    APPROVE_CONFIG_CHANGE = "approve_config_change"  # approve a configuration change plan
    APPLY_CONFIG_CHANGE   = "apply_config_change"    # give the payload-bound execution approval and run it
    # QAVA Automation Studio (2026-11-04, decision D6): explicit project members
    # holding these may author and run; approval stays APPROVE_AUTOMATION.
    AUTHOR_AUTOMATION = "author_automation"   # record, create and edit Studio tests, components, objects, data
    RUN_AUTOMATION    = "run_automation"      # queue Studio runs against DEV/TEST environments
    MANAGE_AUTOMATION_ENVIRONMENTS = "manage_automation_environments"  # environments, credentials, runners, schedules
    ADMIN             = "admin"   # super-permission: bypasses all checks


_VIEWER:        Set[Permission] = {Permission.VIEW_JOBS, Permission.VIEW_KB}
_ANALYST:       Set[Permission] = _VIEWER | {Permission.CREATE_JOB, Permission.CREATE_KB,
                                               Permission.PLAN_CONFIG_CHANGE,
                                               Permission.AUTHOR_AUTOMATION, Permission.RUN_AUTOMATION}
_PROJECT_ADMIN: Set[Permission] = _ANALYST | {Permission.APPROVE_KB, Permission.DELETE_KB,
                                               Permission.MANAGE_USERS, Permission.MANAGE_PLUGINS,
                                               Permission.APPROVE_AUTOMATION, Permission.EXECUTE_AUTOMATION,
                                               Permission.MANAGE_AUTOMATION_ENVIRONMENTS}
_ORG_ADMIN:     Set[Permission] = _PROJECT_ADMIN | {Permission.VIEW_AUDIT, Permission.MANAGE_INGESTION,
                                                 Permission.APPROVE_CONFIG_CHANGE,
                                                 Permission.APPLY_CONFIG_CHANGE}
_SUPER_ADMIN:   Set[Permission] = {Permission.ADMIN}

_ROLE_PERMISSIONS: dict = {
    "viewer":        _VIEWER,
    "analyst":       _ANALYST,
    "project_admin": _PROJECT_ADMIN,
    "org_admin":     _ORG_ADMIN,
    "super_admin":   _SUPER_ADMIN,
    "user":          _ANALYST,   # legacy role → analyst-level
}


def has_permission(user: dict, permission: Permission) -> bool:
    """Pure check — no side effects. Safe to call outside FastAPI context.

    An unrecognized role (corrupted record, typo, a role this table hasn't
    been taught yet) used to default to analyst-level permissions - broader
    than intended. "user" is an explicit, deliberate legacy mapping (see
    module docstring); anything else not in the table fails safe to the
    lowest privilege tier instead."""
    role = user.get("role", "user")
    perms = _ROLE_PERMISSIONS.get(role, _VIEWER)
    return Permission.ADMIN in perms or permission in perms


_ROLE_RANK: dict = {"viewer": 0, "analyst": 1, "user": 1, "project_admin": 2, "org_admin": 3, "super_admin": 4}


def effective_project_role(account_role: str, member_role, is_owner: bool) -> str:
    """VAPT-008: the role a user acts with INSIDE one project.

    super_admin and the project owner keep their account role. An explicit
    member acts with the LOWER of the account role and the role recorded on the
    project_members row, so a project_admin account added as a "viewer" member
    is a viewer in that project. An unknown or missing membership role fails
    safe to viewer."""
    account_role = account_role or "user"
    if account_role == "super_admin" or is_owner:
        return account_role
    a = _ROLE_RANK.get(account_role, 0)
    m = _ROLE_RANK.get(member_role or "", 0)
    if a <= m:
        return account_role if account_role in _ROLE_RANK else "viewer"
    return member_role if member_role in _ROLE_RANK else "viewer"


def has_project_permission(user: dict, project: dict, permission: Permission) -> bool:
    """has_permission() evaluated with the user's effective role in ``project``.
    ``project`` must carry ``_effective_role`` (set by
    core.database.attach_effective_role); without it the account role is used."""
    role = (project or {}).get("_effective_role") or (user or {}).get("role", "user")
    return has_permission({"role": role}, permission)


def is_privileged_user(user: dict) -> bool:
    """True only for the super_admin ROLE — same as is_super_admin().

    Until 2026-11-13 this also admitted the provisioned demo accounts in
    core/seed_accounts.py's CORE_ACCOUNTS (project_admin by role). VAPT-004 /
    PRE-007 / SEC-043: they no longer hold any platform-wide power — a demo
    account sees and curates only its own / visible projects. A CORE_ACCOUNTS
    entry that is super_admin by role keeps its powers through the role."""
    return (user or {}).get("role") == "super_admin"


def _log_denial(request, user: dict, gate: str) -> None:
    """VAPT-027: every RBAC 403 is a security event (WARNING line + audit row)."""
    from core.audit import AuditEvent
    from core.security_events import log_security_event
    log_security_event("permission_denied", request, audit_event=AuditEvent.PERMISSION_DENIED,
                       user_id=(user or {}).get("id") or 0, email=(user or {}).get("email") or "",
                       detail=gate, extra={"role": (user or {}).get("role", "user")})
    try:
        request.state.denial_logged = True   # app.py's 403 handler must not record it again
    except Exception:
        pass


log_denial = _log_denial   # public name, used by app.py's HTTPException handler (OPS-011)


def require_privileged():
    """FastAPI dependency: 403 unless is_privileged_user()."""
    from core.auth import get_current_user

    async def _dep(request: Request, user: dict = Depends(get_current_user)) -> dict:
        if not is_privileged_user(user):
            _log_denial(request, user, "require_privileged")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This action is restricted to platform administrators.",
            )
        return user

    _dep.__name__ = "require_privileged"
    return _dep


def is_super_admin(user: dict) -> bool:
    """True only for the super_admin ROLE (is_privileged_user() is now the same check)."""
    return (user or {}).get("role") == "super_admin"


def require_super_admin():
    """FastAPI dependency: 403 unless the caller's role is super_admin.

    VAPT-004 (2026-11-10): use this, not require_privileged(), for actions with
    platform-wide effect on every tenant — the platform LLM provider keys, the
    shared system-prompt store, and the export of every event-booth lead.
    Since 2026-11-13 require_privileged() is the same check (demo accounts
    pass neither)."""
    from core.auth import get_current_user

    async def _dep(request: Request, user: dict = Depends(get_current_user)) -> dict:
        if not is_super_admin(user):
            _log_denial(request, user, "require_super_admin")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This action is restricted to super administrators.",
            )
        return user

    _dep.__name__ = "require_super_admin"
    return _dep


def require_permission(permission: Permission):
    """
    FastAPI dependency factory.
    Returns a dependency that yields the current user dict if authorised,
    or raises HTTP 403 otherwise.
    """
    from core.auth import get_current_user  # deferred — avoids startup circular import

    async def _dep(request: Request, user: dict = Depends(get_current_user)) -> dict:
        if not has_permission(user, permission):
            _log_denial(request, user, f"require_permission:{permission.value}")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions — '{permission.value}' required for your role '{user.get('role', 'user')}'",
            )
        return user

    _dep.__name__ = f"require_{permission.value}"  # gives FastAPI a unique name per dependency
    return _dep
