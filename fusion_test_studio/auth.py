"""Self-contained API-key + 3-tier role model for the Studio's own human-operator
routes. Deliberately NOT JWT/session-based: this standalone module has no user
directory of its own, and DESIGN.md already states that bridging to the main
portal's core/auth.py / core/rbac.py is future integration work, not something to
improvise here. This is the realistic "enterprise-grade" boundary for a module
that must stand on its own today: every key maps to one role and one actor name,
and every gated route requires a Bearer key -- fails closed (401) if no keys are
configured at all, matching this module's existing "no approved environment
configured" fail-closed pattern rather than silently allowing everything through.

Separate from, and does not replace, the extension's own pairing-derived bearer
token (extension_bridge.py) -- that authenticates a paired browser-extension
instance to one recording session, not a human operator, and is already
single-use/expiring/scoped.
"""

import os
from dataclasses import dataclass
from fastapi import Header, HTTPException

ROLE_RANK = {"viewer": 0, "operator": 1, "admin": 2}


@dataclass(frozen=True)
class Actor:
    name: str
    role: str
    key_id: str  # last 6 chars of the key, safe to log/audit -- never the key itself


def _parse_keys(raw: str):
    keys = {}
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry:
            continue
        parts = entry.split(":", 2)
        if len(parts) != 3:
            continue
        key, role, actor_name = (p.strip() for p in parts)
        if not key or role not in ROLE_RANK or not actor_name:
            continue
        keys[key] = Actor(name=actor_name, role=role, key_id=key[-6:])
    return keys


def _load_keys():
    return _parse_keys(os.environ.get("FUSION_STUDIO_API_KEYS", ""))


# Loaded once at import time, same lifecycle as every other env-derived module
# constant in this codebase (ALLOWED_RECORDING_HOSTS in api.py, etc).
_API_KEYS = _load_keys()


def reload_keys_for_tests():
    """Test-only hook: FUSION_STUDIO_API_KEYS is read once at import, so tests
    that set the env var after import need an explicit re-parse."""
    global _API_KEYS
    _API_KEYS = _load_keys()
    return _API_KEYS


def require_role(min_role: str):
    if min_role not in ROLE_RANK:
        raise ValueError(f"unknown role {min_role!r}")

    def dependency(authorization: str = Header(default="")) -> Actor:
        if not _API_KEYS:
            raise HTTPException(
                401,
                {
                    "message": "Fusion Test Studio has no API keys configured.",
                    "hint": "Set FUSION_STUDIO_API_KEYS (key:role:actor_name[,...]) before this route can be used.",
                },
            )
        if not authorization.startswith("Bearer "):
            raise HTTPException(
                401, {"message": "Bearer token required", "hint": "Pass Authorization: Bearer <api-key>."}
            )
        key = authorization[7:]
        actor = _API_KEYS.get(key)
        if actor is None:
            raise HTTPException(401, {"message": "invalid API key"})
        if ROLE_RANK[actor.role] < ROLE_RANK[min_role]:
            raise HTTPException(403, {"message": f"role '{actor.role}' cannot perform an '{min_role}'-level action"})
        return actor

    return dependency
