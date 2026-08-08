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

from fastapi import Depends, HTTPException, status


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
    MANAGE_INGESTION  = "manage_ingestion"  # trigger/view ingestion runs, view ingested sources
    APPROVE_AUTOMATION = "approve_automation"  # map generated steps into the executable-step vocabulary (Phase 4)
    EXECUTE_AUTOMATION = "execute_automation"  # trigger a real automated run against Oracle Fusion (Phase 4)
    ADMIN             = "admin"   # super-permission: bypasses all checks


_VIEWER:        Set[Permission] = {Permission.VIEW_JOBS, Permission.VIEW_KB}
_ANALYST:       Set[Permission] = _VIEWER | {Permission.CREATE_JOB, Permission.CREATE_KB}
_PROJECT_ADMIN: Set[Permission] = _ANALYST | {Permission.APPROVE_KB, Permission.DELETE_KB,
                                               Permission.MANAGE_USERS, Permission.MANAGE_PLUGINS,
                                               Permission.APPROVE_AUTOMATION, Permission.EXECUTE_AUTOMATION}
_ORG_ADMIN:     Set[Permission] = _PROJECT_ADMIN | {Permission.VIEW_AUDIT, Permission.MANAGE_INGESTION}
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
    """Pure check — no side effects. Safe to call outside FastAPI context."""
    role = user.get("role", "user")
    perms = _ROLE_PERMISSIONS.get(role, _ANALYST)
    return Permission.ADMIN in perms or permission in perms


def require_permission(permission: Permission):
    """
    FastAPI dependency factory.
    Returns a dependency that yields the current user dict if authorised,
    or raises HTTP 403 otherwise.
    """
    from core.auth import get_current_user  # deferred — avoids startup circular import

    async def _dep(user: dict = Depends(get_current_user)) -> dict:
        if not has_permission(user, permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions — '{permission.value}' required for your role '{user.get('role', 'user')}'",
            )
        return user

    _dep.__name__ = f"require_{permission.value}"  # gives FastAPI a unique name per dependency
    return _dep
