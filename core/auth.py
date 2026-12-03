"""
JWT authentication and password hashing for InfoBeans QAVA.
"""
import hashlib
import logging, os, secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from core.env import env_value
from fastapi import Depends, HTTPException, status, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import jwt
from jwt import PyJWTError
from passlib.context import CryptContext

logger = logging.getLogger(__name__)

# ── JWT config ────────────────────────────────────────────────────────────────
_raw_secret = os.environ.get("PORTAL_JWT_SECRET", "").strip()
if not _raw_secret:
    if env_value("development") == "production":
        raise RuntimeError(
            "PORTAL_JWT_SECRET environment variable is required in production. "
            "Generate one with: python -c \"import secrets; print(secrets.token_hex(32))\""
        )
    _raw_secret = secrets.token_hex(32)
    logger.warning(
        "PORTAL_JWT_SECRET not set — using ephemeral key (development only). "
        "All tokens will be invalidated on server restart. "
        "Set PORTAL_JWT_SECRET env var before deploying to production."
    )

SECRET_KEY    = _raw_secret
ALGORITHM     = "HS256"
# Was a fixed 30 days with no way to revoke. Session tokens now last
# PORTAL_TOKEN_EXPIRE_HOURS (default 12) and carry a jti that /auth/logout
# revokes. Download tokens are a separate, 5-minute, GET-only scope — the
# only kind accepted from a ?token= query string (see get_current_user).
EXPIRE_HOURS  = int(os.environ.get("PORTAL_TOKEN_EXPIRE_HOURS", "12") or 12)
DOWNLOAD_TOKEN_SECONDS = 300
SCOPE_DOWNLOAD = "download"

# ── Password hashing ──────────────────────────────────────────────────────────
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def _pre_hash(plain: str) -> str:
    # bcrypt silently truncates at 72 bytes and raises ValueError on newer passlib.
    # Pre-hashing with SHA-256 produces a fixed 64-char hex string that is always
    # within bcrypt's limit and is more secure for long passwords.
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()


def hash_password(plain: str) -> str:
    return pwd_context.hash(_pre_hash(plain))


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(_pre_hash(plain), hashed)


# Verified against when the email doesn't exist, so an unknown email costs the
# same bcrypt time as a wrong password and response timing can't be used to
# discover which emails are registered.
_DUMMY_HASH = pwd_context.hash(_pre_hash(secrets.token_hex(16)))


def burn_password_check(plain: str) -> None:
    pwd_context.verify(_pre_hash(plain or ""), _DUMMY_HASH)


# ── JWT ───────────────────────────────────────────────────────────────────────

def _encode(user_id: int, email: str, ttl: timedelta, scope: str = "", session_jti: str = "",
            download_path: str = "") -> str:
    now = datetime.now(timezone.utc)
    # "iatf" is the issue time with sub-second precision ("iat" is whole seconds):
    # the "log out all sessions" cut-off (VAPT-016) must separate a token issued
    # just before it from a sign-in a moment later.
    payload = {"sub": str(user_id), "email": email, "iat": now, "iatf": now.timestamp(), "exp": now + ttl,
               "jti": secrets.token_urlsafe(16)}
    if scope:
        payload["scope"] = scope
    if session_jti:
        payload["sj"] = session_jti   # the session a download token was minted from
    if download_path:
        payload["dp"] = download_path  # the one request path a download token opens (SEC-116)
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def create_access_token(user_id: int, email: str) -> str:
    return _encode(user_id, email, timedelta(hours=EXPIRE_HOURS))


def normalize_download_path(path: str) -> str:
    """The request path a download token is bound to (SEC-116): the path part
    only (no query string or fragment), percent-decoded the way the server sees
    it. "" when ``path`` is not a plain same-site absolute path."""
    from urllib.parse import unquote, urlsplit
    raw = (path or "").strip()
    if not raw.startswith("/") or raw.startswith("//") or "\\" in raw or len(raw) > 2048:
        return ""
    try:
        parts = urlsplit(raw)
    except ValueError:
        return ""
    if parts.scheme or parts.netloc:
        return ""
    return unquote(parts.path)


def create_download_token(user_id: int, email: str, session_jti: str = "", path: str = "") -> str:
    """``session_jti`` binds the download token to the session that asked for it,
    so signing out also ends its outstanding download tokens (VAPT-016).
    ``path`` binds it to the one route it was issued for (SEC-116): a token
    with no path, or presented on any other path, is refused."""
    return _encode(user_id, email, timedelta(seconds=DOWNLOAD_TOKEN_SECONDS), SCOPE_DOWNLOAD, session_jti,
                   normalize_download_path(path))


def decode_token(token: str) -> Optional[dict]:
    return _decode_token(token)


def _decode_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except PyJWTError:
        return None


# ── FastAPI dependency ────────────────────────────────────────────────────────

bearer_scheme = HTTPBearer(auto_error=False)

_401 = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Not authenticated",
    headers={"WWW-Authenticate": "Bearer"},
)


def _safe_int(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> dict:
    """
    Validates Bearer token from Authorization header OR ?token= query param.
    The query param is only for browser-initiated file downloads: it must be
    a short-lived download-scoped token (POST /auth/download-token) and the
    request must be a GET. A full session token in a URL would end up in
    server logs and browser history, so it is refused there.
    Returns user dict: {id, email, username}.
    Raises HTTP 401 on failure.
    """
    from core.database import get_user_by_id  # late import to avoid circular
    from core.auth_store import token_rejection_reason

    from_query = False
    token = None
    if credentials and credentials.credentials:
        token = credentials.credentials
    else:
        token = request.query_params.get("token")
        from_query = True

    if not token:
        raise _401

    def _reject(reason: str, user_id: int = 0):
        # VAPT-027: a presented-but-rejected token is a security event. The token
        # itself is never logged — only the reason, route, IP and subject id.
        from core.audit import AuditEvent
        from core.security_events import log_security_event
        log_security_event("token_rejected", request, audit_event=AuditEvent.TOKEN_REJECTED,
                           user_id=user_id, detail=reason)
        return _401

    payload = _decode_token(token)
    if not payload:
        raise _reject("invalid_or_expired")

    is_download = payload.get("scope") == SCOPE_DOWNLOAD
    if from_query and (not is_download or request.method != "GET"):
        raise _reject("session_token_in_url" if not is_download else "download_token_non_get")
    if is_download and not from_query:
        raise _reject("download_token_as_bearer")
    if is_download and (not payload.get("dp") or payload.get("dp") != request.url.path):
        # SEC-116: a download token opens only the path it was issued for.
        raise _reject("download_token_wrong_path")

    try:
        user_id = int(payload["sub"])
    except (KeyError, ValueError) as _err:
        raise _reject("bad_subject") from _err

    try:
        issued_at = float(payload.get("iatf") or payload.get("iat") or 0)
    except (TypeError, ValueError):
        issued_at = 0.0
    why = await token_rejection_reason(payload.get("jti"), payload.get("sj"), user_id, issued_at)
    if why:
        raise _reject(why, user_id)
    request.state.token_jti = payload.get("jti") or ""
    request.state.token_exp = payload.get("exp") or 0

    user = await get_user_by_id(user_id)
    if not user:
        raise _reject("unknown_subject", user_id)

    # Who is calling, for a security event raised later in this request (OPS-011).
    request.state.auth_user = {"id": user.get("id"), "email": user.get("email"), "role": user.get("role")}
    return user
