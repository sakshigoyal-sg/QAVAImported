"""
JWT authentication and password hashing for Oracle Fusion AI Portal.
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
EXPIRE_DAYS   = 30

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


# ── JWT ───────────────────────────────────────────────────────────────────────

def create_access_token(user_id: int, email: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(days=EXPIRE_DAYS)
    payload = {"sub": str(user_id), "email": email, "exp": expire}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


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


async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> dict:
    """
    Validates Bearer token from Authorization header OR ?token= query param
    (the query param is used for browser-initiated file downloads).
    Returns user dict: {id, email, username}.
    Raises HTTP 401 on failure.
    """
    from core.database import get_user_by_id  # late import to avoid circular

    token = None
    if credentials and credentials.credentials:
        token = credentials.credentials
    else:
        # Fallback: ?token= query parameter (for FileResponse downloads)
        token = request.query_params.get("token")

    if not token:
        raise _401

    payload = _decode_token(token)
    if not payload:
        raise _401

    try:
        user_id = int(payload["sub"])
    except (KeyError, ValueError):
        raise _401

    user = await get_user_by_id(user_id)
    if not user:
        raise _401

    return user
