"""Release Explorer API routes (CR-01 pilot: the first area moved out of app.py into an APIRouter)."""
import asyncio
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

import core.database as _db
from core.auth import get_current_user

router = APIRouter()


@router.get("/api/release-explorer/{release}")
async def release_explorer_changes(release: str, project_id: Optional[int] = None, current_user: dict = Depends(get_current_user)):
    """Every change in one release as compact rows (type, enablement, testing priority, AI,
    Redwood, geography and tax signals) for the Release Explorer to filter in the browser.
    Release-level reference data, like /api/releases: authenticated, not project-scoped.
    See core/release_explorer.py."""
    from core.release_explorer import get_changes
    data = await asyncio.to_thread(get_changes, release)  # cold read parses a ~600 KB file
    if data is None:
        raise HTTPException(404, "No explorer data for that release")
    if project_id is not None:
        if not await _db.get_project_for_user(project_id, current_user):
            raise HTTPException(404, "Project not found")
        from core.config_review_scope import project_module_labels, _matches
        labels = project_module_labels(project_id)
        if labels:
            rows = [r for r in data["rows"] if _matches(r.get("m", ""), labels)]
            data = {**data, "rows": rows, "count": len(rows)}
    return data


@router.get("/api/release-explorer/{release}/changes/{change_id}")
async def release_explorer_change(release: str, change_id: str, current_user: dict = Depends(get_current_user)):
    """One change in full: Oracle's write-up split into sections, its screenshots, matched
    tests from our library, and our analysis of it."""
    from core.release_explorer import get_change
    data = await asyncio.to_thread(get_change, release, change_id)  # cold read parses a 1-1.5 MB shard
    if data is None:
        raise HTTPException(404, "Change not found")
    return data


@router.get("/api/release-explorer/{release}/changes/{change_id}/images/{name}")
async def release_explorer_image(release: str, change_id: str, name: str, current_user: dict = Depends(get_current_user)):
    """One of Oracle's own screenshots for a change. Behind login, so the SPA fetches it with
    its Authorization header and shows it from a blob URL (the session token never goes in a URL)."""
    from core.release_explorer import image_path
    path = image_path(release, change_id, name)
    if not path:
        raise HTTPException(404, "Image not found")
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "private, max-age=86400"})

