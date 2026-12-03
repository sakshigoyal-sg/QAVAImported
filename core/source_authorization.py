"""Source-specific authorization gate for knowledge collection (replaces the blanket ADR-096 pause; ADR-100).

Reads data/oracle_knowledge/source_authorization.json. Only `allowed` and `conditional` pass; `hold`, `prohibited` and
`not_determined` block. A restricted source can only be `allowed` for an action beyond discovery when the row records a
`rights_confirmation` (by, date, reference). The registry is an engineering control, not a legal opinion.
"""
from __future__ import annotations

import functools
import json
import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)
_PATH = Path(__file__).resolve().parent.parent / "data" / "oracle_knowledge" / "source_authorization.json"
PASSING = {"allowed", "conditional"}
OPEN_SOURCES = {"oracle_github_upl", "infobeans_owned_assets", "customer_project_artifacts"}  # licensed/owned: no Oracle-restriction check


class SourceNotAuthorized(RuntimeError):
    pass


def load_registry(path: Optional[Path] = None) -> Dict[str, Any]:
    return json.loads((path or _PATH).read_text(encoding="utf-8"))


def decision(source_id: str, action: str, registry: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Return {"allowed": bool, "value": str, "conditions": [...], "reason": str}. Unknown source or action blocks."""
    try:
        reg = registry or load_registry()
    except Exception as exc:  # unreadable registry must block, not allow
        return {"allowed": False, "value": "error", "conditions": [], "reason": f"authorization registry unreadable: {exc}"}
    row = next((s for s in reg.get("sources", []) if s.get("id") == source_id), None)
    if row is None:
        return {"allowed": False, "value": "unknown_source", "conditions": [], "reason": f"source {source_id!r} is not in the authorization registry"}
    value = (row.get("actions") or {}).get(action)
    if value is None:
        return {"allowed": False, "value": "unknown_action", "conditions": [], "reason": f"action {action!r} is not defined"}
    if value == "allowed" and source_id not in OPEN_SOURCES and action != "discovery_access" and not row.get("rights_confirmation"):
        return {"allowed": False, "value": "unconfirmed", "conditions": [], "reason": "restricted source marked allowed without rights_confirmation"}
    return {"allowed": value in PASSING, "value": value, "conditions": list(row.get("conditions") or []),
            "reason": "" if value in PASSING else f"{source_id}: {action} is {value} (see docs/engineering/source-authorization-matrix.md)"}


def require(source_id: str, action: str, registry: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    d = decision(source_id, action, registry)
    if not d["allowed"]:
        raise SourceNotAuthorized(d["reason"])
    return d


def eligible_repos(registry: Optional[Dict[str, Any]] = None) -> List[str]:
    reg = registry or load_registry()
    return [r["repo"] for r in reg.get("github_repositories", []) if r.get("eligible")]


def validate_registry(reg: Dict[str, Any]) -> List[str]:
    """Problems that would let a restricted source pass without a recorded confirmation."""
    problems: List[str] = []
    acts = reg.get("actions", [])
    for s in reg.get("sources", []):
        if set(s.get("actions", {})) != set(acts):
            problems.append(f"{s.get('id')}: actions differ from the defined set")
        if s.get("id") not in OPEN_SOURCES and not s.get("rights_confirmation"):
            for a, v in s.get("actions", {}).items():
                if v in PASSING and a != "discovery_access":
                    problems.append(f"{s['id']}.{a} is {v} without rights_confirmation")
        rc = s.get("rights_confirmation")
        if rc and not all(rc.get(k) for k in ("by", "date", "reference")):
            problems.append(f"{s['id']}: rights_confirmation needs by, date and reference")
    return problems


def gated(source_id: str, action: str = "automated_collection", skipped: Optional[Callable[[Dict[str, Any]], Any]] = None):
    """Decorator for collection entry points: a blocked source returns a skipped result and performs no network work."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*a, **kw):
            d = decision(source_id, action)
            if not d["allowed"]:
                logger.info("[SourceAuth] %s blocked for %s: %s", fn.__name__, source_id, d["reason"])
                res = {"success": False, "skipped": True, "reason": "source_not_authorized", "source_id": source_id, "action": action, "detail": d["reason"]}
                return skipped(res) if skipped else res
            return fn(*a, **kw)
        wrapper.__source_gate__ = (source_id, action)
        return wrapper
    return deco
