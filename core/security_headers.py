"""
Security response headers, applied by a pure-ASGI middleware that is registered
LAST in app.py and is therefore the outermost user middleware.

VAPT-033 (2026-11-10): the headers used to be added by an ``@app.middleware("http")``
function registered *inside* ``cost_and_rate_gate``, ``SelectiveGZipMiddleware`` and
``RequestGuardMiddleware``, so the request guard's 401/413, the cost gate's 429 and
Starlette's unhandled-exception 500 left without CSP / X-Frame-Options /
nosniff. Being outermost, this middleware sees every response those layers
produce; for an exception raised before any response started it sends the same
plain "Internal Server Error" 500 Starlette would, with the headers, and then
re-raises so ``ServerErrorMiddleware`` still logs it (it skips sending because a
response has started).

The policy itself is unchanged from the old ``add_security_headers``.
"""
from typing import List, Tuple

_VIDEO_BUNDLE_PREFIXES = ("/assets/videos/", "/marketing/oracle-ai-site/assets/videos/")


def _is_video_bundle_path(path: str) -> bool:
    """SEC-111: exact-prefix match for the 4 self-contained marketing-site
    animation bundles. The previous `"/assets/videos/" in path` substring test
    matched ANY path containing that string anywhere, including
    "/app/assets/videos/x.html" (confirmed live, returns the SPA's catch-all
    page) — handing the CSP's 'unsafe-eval'/blob: exemption and SAMEORIGIN
    framing to a path the attacker chooses, not just the 4 real bundle files.
    Also rejects a nested path under the prefix (no legitimate bundle is
    nested), closing a theoretical traversal variant too."""
    if not path.endswith(".html"):
        return False
    for prefix in _VIDEO_BUNDLE_PREFIXES:
        if path.startswith(prefix) and "/" not in path[len(prefix):]:
            return True
    return False


def security_headers_for(path: str, https: bool) -> Tuple[List[Tuple[str, str]], List[Tuple[str, str]]]:
    """Return (headers to set, headers to set only if absent) for a response to ``path``."""
    force: List[Tuple[str, str]] = [("X-Content-Type-Options", "nosniff")]
    default: List[Tuple[str, str]] = []
    if path.startswith("/auth/"):
        # Sign-in / token / key responses must never be stored by a browser or proxy cache.
        default.append(("Cache-Control", "no-store"))
    # assets/videos/*.html are self-contained animation bundles embedded via
    # <iframe> inside the marketing site's own pages. A blanket DENY blocks the
    # browser from framing them at all, even same-origin -- SAMEORIGIN keeps
    # every other route exactly as locked down as before.
    is_video_bundle = _is_video_bundle_path(path)
    force.append(("X-Frame-Options", "SAMEORIGIN" if is_video_bundle else "DENY"))
    # Disabled, not enabled (SEC-118): the legacy browser XSS auditor this header
    # triggers has itself been used as an attack vector (e.g. IE/old Safari's
    # auditor could be abused to suppress legitimate scripts), and no current
    # browser still implements it -- current OWASP guidance is "0", not "1".
    force.append(("X-XSS-Protection", "0"))
    force.append(("Referrer-Policy", "strict-origin-when-cross-origin"))
    force.append(("Permissions-Policy", "geolocation=(), microphone=(), camera=()"))
    # CSP. 'unsafe-inline' for scripts is still required by the SPA's inline
    # on*= handlers; what this stops is loading script from any other origin and
    # sending data out anywhere except the origins below (Google Fonts, plus
    # infobeans.ai for the footer logo and the contact form). Swagger/ReDoc pull
    # their UI from a CDN, so the API docs pages are left without a CSP.
    if not path.startswith(("/api/docs", "/api/redoc")):
        frame_ancestors = "'self'" if is_video_bundle else "'none'"
        # The video bundles decode an embedded payload into a blob: script and
        # compile JSX at load time via `new Function(...)`, so they need blob: and
        # 'unsafe-eval' — scoped to exactly those 4 static pages (accepted risk,
        # decided with the repo owner), never loosened for the rest of the site.
        script_src = (
            "script-src 'self' 'unsafe-inline' 'unsafe-eval' blob:; " if is_video_bundle
            else "script-src 'self' 'unsafe-inline'; "
        )
        force.append(("Content-Security-Policy", (
            "default-src 'self'; "
            + script_src +
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            "img-src 'self' data: blob: https://infobeans.ai; "
            "media-src 'self' data: blob:; "
            "connect-src 'self'; "
            "frame-src 'self' blob:; "
            "object-src 'none'; "
            "base-uri 'self'; "
            "form-action 'self' https://infobeans.ai; "
            f"frame-ancestors {frame_ancestors}"
        )))
    # HSTS only when the request actually arrived over HTTPS (directly or via a
    # TLS-terminating proxy) — sending it on plain-HTTP localhost is useless.
    if https:
        force.append(("Strict-Transport-Security", "max-age=31536000; includeSubDomains"))
    return force, default


class SecurityHeadersMiddleware:
    """Pure ASGI middleware: stamps security_headers_for() onto every HTTP response."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path") or "/"
        req_headers = {k.decode("latin-1").lower(): v.decode("latin-1")
                       for k, v in (scope.get("headers") or [])}
        https = (scope.get("scheme") == "https"
                 or req_headers.get("x-forwarded-proto", "").lower() == "https")
        force, default = security_headers_for(path, https)
        force_names = {n.lower().encode("latin-1") for n, _ in force}
        started = False

        async def _send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                raw = [(k, v) for k, v in (message.get("headers") or []) if k.lower() not in force_names]
                present = {k.lower() for k, _ in raw}
                for name, value in force:
                    raw.append((name.lower().encode("latin-1"), value.encode("latin-1")))
                for name, value in default:
                    if name.lower().encode("latin-1") not in present:
                        raw.append((name.lower().encode("latin-1"), value.encode("latin-1")))
                message = dict(message)
                message["headers"] = raw
            await send(message)

        try:
            await self.app(scope, receive, _send)
        except Exception:
            if not started:
                body = b"Internal Server Error"
                await _send({"type": "http.response.start", "status": 500, "headers": [
                    (b"content-type", b"text/plain; charset=utf-8"),
                    (b"content-length", str(len(body)).encode("latin-1")),
                ]})
                await _send({"type": "http.response.body", "body": body})
            raise
