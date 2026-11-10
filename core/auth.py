"""
JWT authentication and password hashing for InfoBeans QAVA.
"""
import hashlib
import logging, os, secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Depends, HTTPException, status, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
from passlib.context import CryptContext

logger = logging.getLogger(__name__)

# ── JWT config ────────────────────────────────────────────────────────────────
_raw_secret = os.environ.get("PORTAL_JWT_SECRET", "").strip()
if not _raw_secret:
    if os.environ.get("ENV", "development").lower() == "production":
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

def _encode(user_id: int, email: str, ttl: timedelta, scope: str = "") -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user_id), "email": email, "iat": now, "exp": now + ttl,
               "jti": secrets.token_urlsafe(16)}
    if scope:
        payload["scope"] = scope
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def create_access_token(user_id: int, email: str) -> str:
    return _encode(user_id, email, timedelta(hours=EXPIRE_HOURS))


def create_download_token(user_id: int, email: str) -> str:
    return _encode(user_id, email, timedelta(seconds=DOWNLOAD_TOKEN_SECONDS), SCOPE_DOWNLOAD)


def decode_token(token: str) -> Optional[dict]:
    return _decode_token(token)


def _decode_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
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
    from core.auth_store import is_token_revoked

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

    if await is_token_revoked(payload.get("jti")):
        raise _reject("revoked", _safe_int(payload.get("sub")))

    try:
        user_id = int(payload["sub"])
    except (KeyError, ValueError):
        raise _reject("bad_subject")

    user = await get_user_by_id(user_id)
    if not user:
        raise _reject("unknown_subject", user_id)

    return user
