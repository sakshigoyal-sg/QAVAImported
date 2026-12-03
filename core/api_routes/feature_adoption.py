"""HTTP boundary for Oracle release adoption assessments."""
import asyncio
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from core import database as _db
from core.auth import get_current_user

router = APIRouter()


@router.get("/api/feature-adoption/releases")
async def feature_adoption_releases(current_user: dict = Depends(get_current_user)):
    from core import feature_adoption as fa
    def _catalog():
        releases = fa.list_releases()
        return {"releases": releases, "default": fa.default_release(releases)}

    try:
        return await asyncio.to_thread(_catalog)
    except fa.FeatureAdoptionError as exc:
        raise HTTPException(500, str(exc)) from exc


@router.get("/api/copilot/projects/{project_id}/feature-adoption")
async def feature_adoption_assessment(
    project_id: int, release: Optional[str] = None, current_user: dict = Depends(get_current_user),
):
    from core import feature_adoption as fa
    project = await _db.get_project_for_user(project_id, current_user)
    if not project:
        raise HTTPException(404, "Not found")

    def _assess():
        releases = None if release else fa.list_releases()
        code = (release or fa.default_release(releases) or "").strip().upper()
        profile = fa.load_project_profile(project_id, project.get("name"))
        result = fa.analyze(code, project.get("modules_scope") or [], profile)
        return result, fa.list_releases() if releases is None else releases

    try:
        result, releases = await asyncio.to_thread(_assess)   # JSON reads + assessing every feature
    except fa.InvalidRelease as exc:
        raise HTTPException(422, str(exc)) from exc
    except fa.ReleaseNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    except fa.FeatureAdoptionError as exc:
        raise HTTPException(500, str(exc)) from exc
    return {
        "project": {"id": project["id"], "name": project["name"], "modules_scope": project.get("modules_scope") or []},
        "releases": releases,
        **result,
    }
