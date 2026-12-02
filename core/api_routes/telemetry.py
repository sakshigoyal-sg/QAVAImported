"""HTTP boundary for project and platform telemetry dashboards."""
from fastapi import APIRouter, Depends, HTTPException

from core.auth import get_current_user
from core.rbac import is_privileged_user
from core.scope_context import ScopeDeniedError, resolve_scope

router = APIRouter()


@router.get("/api/telemetry/dashboard")
async def get_telemetry_dashboard(
    days: int = 7,
    project_id: str = "",
    current_user: dict = Depends(get_current_user),
):
    """Return structured telemetry: cost, latency, quality, error rate."""
    from core.telemetry import Telemetry
    project_id = project_id.strip()
    if project_id:
        # A caller-supplied project filter is a claim, not a fact: another tenant's
        # per-project cost and latency must not be readable by guessing its id.
        try:
            await resolve_scope(current_user, project_id)
        except ScopeDeniedError as _err:
            raise HTTPException(status_code=404, detail="Project not found.") from _err
    elif not is_privileged_user(current_user):
        # With no project_id this is the platform-wide aggregate across every
        # tenant's cost/latency/error data - that's a platform-admin view, not
        # something any signed-in user should see by omitting the filter.
        raise HTTPException(status_code=403, detail="Platform-wide telemetry requires a project_id or admin access.")
    return await Telemetry().get_dashboard(days=max(1, min(days, 90)), project_id=project_id)
