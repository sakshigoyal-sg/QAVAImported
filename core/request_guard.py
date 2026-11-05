"""
Pre-authentication request guard (pure ASGI middleware).

Why it exists (confirmed 2026-11-04 against the running app):

* FastAPI parses a request body BEFORE it resolves dependencies, so an
  unauthenticated caller could make the server read and spool a multi-hundred-MB
  multipart upload to disk (or buffer an arbitrarily large JSON body in memory)
  before the route ever said 401. A malformed multipart body from a caller with no
  token got "400 There was an error parsing the body", not 401 - proof that parsing
  comes first.
* Nothing capped request bodies at all; uvicorn has no body limit.

What it does, only for body-carrying methods (POST/PUT/PATCH/DELETE):

1. multipart/form-data is accepted only from a caller presenting a valid, unexpired
   portal session JWT - or on the two Studio prefixes that authenticate with their
   own tokens. Anyone else gets 401 before a single body byte is read.
2. Body size ceilings, checked against Content-Length up front and against the bytes
   actually streamed (chunked bodies have no Content-Length):
     - authenticated / own-token multipart   MAX_UPLOAD_BODY_MB  (default 1024)
     - authenticated / own-token other       MAX_JSON_BODY_MB    (default 32)
     - anonymous (login, lead form, webhook) MAX_ANON_BODY_KB    (default 256)

It never authenticates anything: the route's own dependency stays the authority.
The JWT check here is only "is it worth reading this body at all".
"""
from __future__ import annotations

import json
import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

_BODY_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# Callers on these prefixes authenticate with their own tokens (Automation Studio
# recorder / runner agent), not a portal JWT, so they cannot be pre-validated here.
OWN_AUTH_PREFIXES = ("/api/studio/agent/", "/api/studio/recorder/")


def _int_env(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, "") or default))
    except ValueError:
        return default


def _has_valid_session_jwt(headers: dict) -> bool:
    """True for a signature-valid, unexpired portal session token. Download-scoped
    tokens never count: they are GET-only."""
    authz = headers.get(b"authorization", b"").decode("latin-1")
    if authz[:7].lower() != "bearer ":
        return False
    from core.auth import SCOPE_DOWNLOAD, decode_token
    payload = decode_token(authz[7:].strip())
    return bool(payload and payload.get("sub") and payload.get("scope") != SCOPE_DOWNLOAD)


async def _respond(send, status: int, detail: str, extra_headers: Optional[list] = None) -> None:
    body = json.dumps({"detail": detail}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
               (b"x-content-type-options", b"nosniff")] + list(extra_headers or [])
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class RequestGuardMiddleware:
    def __init__(self, app, max_upload_mb: Optional[int] = None, max_json_mb: Optional[int] = None,
                 max_anon_kb: Optional[int] = None):
        self.app = app
        self.max_upload = (max_upload_mb or _int_env("MAX_UPLOAD_BODY_MB", 1024)) * 1024 * 1024
        self.max_json = (max_json_mb or _int_env("MAX_JSON_BODY_MB", 32)) * 1024 * 1024
        self.max_anon = (max_anon_kb or _int_env("MAX_ANON_BODY_KB", 256)) * 1024

    @staticmethod
    def _human(limit: int) -> str:
        return f"{limit // (1024 * 1024)} MB" if limit >= 1024 * 1024 else f"{limit // 1024} KB"

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") not in _BODY_METHODS:
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers") or [])
        multipart = headers.get(b"content-type", b"").split(b";")[0].strip().lower() == b"multipart/form-data"
        own_auth = scope.get("path", "").startswith(OWN_AUTH_PREFIXES)
        authed = _has_valid_session_jwt(headers)

        if multipart and not (authed or own_auth):
            await _respond(send, 401, "Not authenticated",
                           [(b"www-authenticate", b"Bearer")])
            return

        if authed or own_auth:
            limit = self.max_upload if multipart else self.max_json
        else:
            limit = self.max_anon

        declared = headers.get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            await _respond(send, 413, f"Request body too large (limit {self._human(limit)}).")
            return

        received = 0
        overflow = False
        responded = False
        started = False  # the app has already begun its own response

        async def limited_receive():
            nonlocal received, overflow
            if overflow:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body") or b"")
                if received > limit:
                    overflow = True
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message):
            nonlocal responded, started
            if not overflow:
                if message["type"] == "http.response.start":
                    started = True
                await send(message)
                return
            # The app saw a disconnect mid-body and will try to answer with its own
            # error; replace that with one clear 413 and drop everything else.
            if not responded and not started:
                responded = True
                await _respond(send, 413, f"Request body too large (limit {self._human(limit)}).")

        try:
            await self.app(scope, limited_receive, guarded_send)
        finally:
            if overflow and not responded and not started:
                responded = True
                await _respond(send, 413, f"Request body too large (limit {self._human(limit)}).")
