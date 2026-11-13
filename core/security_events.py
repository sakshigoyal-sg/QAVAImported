"""
Security-event logging (VAPT-027, 2026-11-10).

One helper, ``log_security_event()``, used by the login route, the token check
(core/auth.py::get_current_user) and the RBAC denials (core/rbac.py's
require_permission / require_privileged / require_super_admin). Each event is
written twice:

* a WARNING line on the ``qava.security`` logger —
  ``security_event kind=... user_id=... actor=... ip=... method=... path=... detail=...``
  (CR/LF in any value is escaped by core/logging_config.py's formatter);
* a row in the append-only ``audit_log`` (core/audit.py) with the same fields
  in ``metadata`` — written off the event loop (executor) when called from
  async code, so a burst of denials cannot stall request handling.

Never logs passwords or tokens: callers pass only user id / email / role /
route / a short reason. Never raises.

PRIV-022 / PRIV-006 (2026-11-13): the email a caller passes is never written,
neither to the log line nor to the append-only audit row. The actor is the
account id; where there is none (a failed sign-in for an unknown address, a
throttled request) the row carries ``email_hmac`` — a keyed pseudonym
(core/pseudonym.py) that still lets repeated attempts on one address be
correlated. What was typed into the email field (sometimes a mistyped address,
occasionally a password) therefore never reaches a store that cannot be erased.

Per (kind, ip) the events are capped at ``SECURITY_EVENT_MAX_PER_MINUTE``
(default 30): a flood of garbage tokens or denied requests must not turn into
a flood of synchronous audit-log writes. The first event after a suppressed
burst reports how many were suppressed.
"""
import asyncio
import logging
import os
import time
from typing import Any, Dict, Optional

logger = logging.getLogger("qava.security")

_MAX_PER_MINUTE = int(os.environ.get("SECURITY_EVENT_MAX_PER_MINUTE", "30") or 30)
_MAX_KEYS = 5000
_window: Dict[str, list] = {}   # key -> [window_start, count, suppressed]
_pending: set = set()           # in-flight off-loop audit writes (see _write_audit)


def _write_audit(audit_event: Any, user_id: int, path: str, meta: dict) -> None:
    """core.audit.audit_log is a synchronous SQLite write. On the event loop it
    blocks every other request for up to the busy timeout when the DB is busy
    (confirmed: concurrent wrong-password guesses hit "database is locked"), so
    inside a running loop it runs in the default executor, fire-and-forget."""
    from core import audit as _audit

    def _do():
        _audit.audit_log(audit_event, user_id=user_id or 0, resource_id=path, metadata=meta)

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        _do()
        return
    fut = loop.run_in_executor(None, _do)
    _pending.add(fut)
    fut.add_done_callback(_pending.discard)


async def flush_pending() -> None:
    """Wait for in-flight audit writes (tests, graceful shutdown)."""
    while _pending:
        await asyncio.gather(*list(_pending), return_exceptions=True)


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
        actor = "-"
        if user_id:
            actor = "user:%s" % user_id
        elif email:
            from core.pseudonym import email_pseudonym
            meta["email_hmac"] = email_pseudonym(email)
            actor = "email_hmac:%s" % meta["email_hmac"]
        if detail:
            meta["detail"] = detail
        if suppressed:
            meta["suppressed_since_last"] = suppressed
        if extra:
            meta.update(extra)
        logger.warning(
            "security_event kind=%s user_id=%s actor=%s ip=%s method=%s path=%s detail=%s%s",
            kind, user_id or 0, actor, ip or "-", method or "-", path or "-", detail or "-",
            (" suppressed_since_last=%d" % suppressed) if suppressed else "",
        )
        if audit_event is not None:
            _write_audit(audit_event, user_id, path, meta)
    except Exception as exc:  # never let logging break a request
        logger.debug("log_security_event failed: %s", exc)
