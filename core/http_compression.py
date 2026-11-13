"""Selective gzip for the portal's HTTP responses.

Why: nothing compressed responses, so the SPA's ``portal.js`` (~640 KB), ``style.css``
and every JSON list went over the wire raw - the public event-booth page needed ~6.5 s to
first interaction on a 400 kbps phone connection. Starlette's stock ``GZipMiddleware``
fixes that, but it compresses *every* response over the size threshold, including the
already-compressed Excel / Word / PDF / ZIP downloads this portal produces (wasted CPU, no
size gain) and partial-content (206) responses (which must never be re-encoded).

``SelectiveGZipMiddleware`` compresses only text-like payloads and leaves everything else
byte-for-byte untouched:

* compressed:   ``text/*`` (html, css, js, csv ...), ``application/json`` and ``*+json``,
  ``application/javascript``, ``application/xml`` and ``*+xml`` (incl. SVG), NDJSON
* never:        event streams (Starlette already skips these), responses that already carry
  a ``Content-Encoding`` (e.g. the booth catalogue is pre-gzipped), 206 / ``Content-Range``
  responses, every binary type (xlsx, docx, pdf, zip, png/webp, video, fonts ...), and
  anything under ``/auth/`` (``NEVER_COMPRESS_PREFIXES``): those bodies carry session and
  download tokens, and keeping secrets out of compressed responses closes the
  BREACH-style length side channel by construction (defence in depth: today the
  bearer-token model already denies an attacker the authenticated cross-site requests
  that attack needs)

It subclasses Starlette's responder and only flips the existing "excluded" flag, so the
streaming and size-threshold behaviour is Starlette's own. tests/test_http_compression.py
pins the behaviour so a Starlette upgrade that changes those internals fails loudly.
"""
from __future__ import annotations

from starlette.datastructures import Headers
from starlette.middleware.gzip import GZipMiddleware, GZipResponder, IdentityResponder

_COMPRESSIBLE_EXACT = frozenset({
    "application/json", "application/javascript", "application/x-javascript",
    "application/xml", "application/x-ndjson", "application/manifest+json",
    "image/svg+xml",
})


def is_compressible(content_type: str) -> bool:
    """True for text-like media types worth gzipping; False for binary/unknown."""
    base = (content_type or "").split(";")[0].strip().lower()
    if not base:
        return False
    if base in _COMPRESSIBLE_EXACT:
        return True
    return base.startswith("text/") or base.endswith("+json") or base.endswith("+xml")


class _SelectiveGZipResponder(GZipResponder):
    async def send_with_compression(self, message):
        await super().send_with_compression(message)
        if message["type"] == "http.response.start":
            headers = Headers(raw=message["headers"])
            if (not is_compressible(headers.get("content-type", ""))
                    or message.get("status") == 206 or "content-range" in headers):
                # The base class consults this flag when the first body chunk arrives and
                # then forwards the response completely untouched.
                self.content_type_is_excluded = True


# Responses on these paths carry credentials (session / download tokens) in the body.
NEVER_COMPRESS_PREFIXES = ("/auth/",)


class SelectiveGZipMiddleware(GZipMiddleware):
    """Drop-in for ``GZipMiddleware`` that only compresses compressible content types."""

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if scope.get("path", "").startswith(NEVER_COMPRESS_PREFIXES):
            await IdentityResponder(self.app, self.minimum_size)(scope, receive, send)
            return
        if "gzip" in Headers(scope=scope).get("Accept-Encoding", ""):
            responder = _SelectiveGZipResponder(self.app, self.minimum_size, compresslevel=self.compresslevel)
        else:
            responder = IdentityResponder(self.app, self.minimum_size)
        await responder(scope, receive, send)
