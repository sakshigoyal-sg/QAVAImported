"""HTTP boundary for Oracle knowledge capability availability (A1)."""
from fastapi import APIRouter, Depends

from core import knowledge_assets
from core.auth import get_current_user
from core.rbac import is_privileged_user

router = APIRouter()


@router.get("/api/knowledge/capabilities")
async def get_knowledge_capabilities(current_user: dict = Depends(get_current_user)):
    """Which Oracle intelligence capabilities are usable in this environment, and why not when they are not.

    Ordinary users see id, name, state and a one-line reason. Administrators also see per-dataset detail (paths, distribution).
    """
    caps = knowledge_assets.capability_status()
    settings = knowledge_assets.settings_from_env()
    admin = is_privileged_user(current_user)
    out = []
    for c in caps:
        row = {"id": c["id"], "name": c["name"], "state": c["state"], "reason": c["reason"] if admin else _short(c)}
        if admin:
            row["datasets"] = c["datasets"]
        out.append(row)
    body = {"capabilities": out, "summary": knowledge_assets.summary_line(caps)}
    if admin:
        body["posture"], body["environment"] = settings.posture, settings.environment
    return body


def _short(c: dict) -> str:
    return "" if c["state"] == "available" else "Not available in this environment."
