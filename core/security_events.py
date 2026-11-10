"""
Security-event logging (VAPT-027, 2026-11-10).

One helper, ``log_security_event()``, used by the login route, the token check
(core/auth.py::get_current_user) and the RBAC denials (core/rbac.py's
require_permission / require_privileged / require_super_admin). Each event is
written twice:

* a WARNING line on the ``qava.security`` logger —
  ``security_event kind=... user_id=... email=... ip=... method=... path=... detail=...``
  (CR/LF in any value is escaped by core/logging_config.py's formatter);
* a row in the append-only ``audit_log`` (core/audit.py) with the same fields
  in ``metadata``.

Never logs passwords or tokens: callers pass only user id / email / role /
route / a short reason. Never raises.

Per (kind, ip) the events are capped at ``SECURITY_EVENT_MAX_PER_MINUTE``
(default 30): a flood of garbage tokens or denied requests must not turn into
a flood of synchronous audit-log writes. The first event after a suppressed
burst reports how many were suppressed.
"""
import logging
import os
import time
from typing import Any, Dict, Optional

logger = logging.getLogger("qava.security")

_MAX_PER_MINUTE = int(os.environ.get("SECURITY_EVENT_MAX_PER_MINUTE", "30") or 30)
_MAX_KEYS = 5000
_window: Dict[str, list] = {}   # key -> [window_start, count, suppressed]


def request_ip(request: Any) -> str:
    """The caller's address, honouring X-Forwarded-For only from a trusted proxy
    (same rule as the login throttle, core.event_catalogue.client_ip)."""
    if request is None:
        return ""
    try:
        from core.event_catalogue import client_ip, trusted_proxy_networks
        peer = request.client.host if getattr(request, "client", None) else None
        return client_ip(peer, request.headers.get("x-forwarded-for"), trusted_proxy_networks())
    except Exception:
        return ""


def _admit(key: str) -> Optional[int]:
    """None = drop this event; otherwise the number suppressed since the last one."""
    now = time.time()
    if len(_window) > _MAX_KEYS:
        for k in [k for k, v in _window.items() if v[0] < now - 120]:
            _window.pop(k, None)
    slot = _window.get(key)
    if slot is None or slot[0] < now - 60:
        suppressed = slot[2] if slot else 0
        _window[key] = [now, 1, 0]
        return suppressed
    if slot[1] >= _MAX_PER_MINUTE:
        slot[2] += 1
        return None
    slot[1] += 1
    suppressed, slot[2] = slot[2], 0
    return suppressed


def log_security_event(
    kind: str,
    request: Any = None,
    *,
    audit_event: Any = None,
    user_id: int = 0,
    email: str = "",
    detail: str = "",
    extra: Optional[dict] = None,
) -> None:
    try:
        ip = request_ip(request)
        method = getattr(request, "method", "") if request is not None else ""
        path = ""
        if request is not None:
            try:
                path = request.url.path
            except Exception:
                path = ""
        suppressed = _admit(f"{kind}|{ip}")
        if suppressed is None:
            return
        meta = {"kind": kind, "ip": ip, "method": method, "path": path}
        if email:
            meta["email"] = email
        if detail:
            meta["detail"] = detail
        if suppressed:
            meta["suppressed_since_last"] = suppressed
        if extra:
            meta.update(extra)
        logger.warning(
            "security_event kind=%s user_id=%s email=%s ip=%s method=%s path=%s detail=%s%s",
            kind, user_id or 0, email or "-", ip or "-", method or "-", path or "-", detail or "-",
            (" suppressed_since_last=%d" % suppressed) if suppressed else "",
        )
        if audit_event is not None:
            from core.audit import audit_log
            audit_log(audit_event, user_id=user_id or 0, resource_id=path, metadata=meta)
    except Exception as exc:  # never let logging break a request
        logger.debug("log_security_event failed: %s", exc)
