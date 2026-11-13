"""
Keyed pseudonyms for personal identifiers (PRIV-021, PRIV-022).

A plain SHA-256 of an email or an IPv4 address is reversible by brute force
(2^32 addresses take seconds), so it is still personal data. The helpers here
use HMAC-SHA256 with a server-side key: without the key the value cannot be
reversed or recomputed, and with it the same input always gives the same
pseudonym, so rows about one person can still be correlated (and found again
for a data-subject request).

Keys, in order of preference:

* ``EVENT_IP_HASH_KEY``     — event-lead ``ip_hash``
* ``AUDIT_PSEUDONYM_KEY``   — email pseudonyms in ``audit_log`` and the logs
* fallback for both: a key derived from ``PORTAL_JWT_SECRET`` (domain-separated
  per purpose, so the JWT secret itself is never used directly);
* development only, when none of the above is set: the process's ephemeral JWT
  secret (core/auth.py) — pseudonyms then change at every restart.

Rotating the key (or ``PORTAL_JWT_SECRET`` when it is the fallback) changes
every pseudonym written afterwards; rows written before keep the old value.
Set the dedicated variables in production so a JWT-secret rotation does not
break correlation.
"""
import hashlib
import hmac
import os
from typing import Optional

_EMAIL_PURPOSE = b"qava:audit-email:v1"
_IP_PURPOSE = b"qava:event-lead-ip:v1"


def _base_secret() -> bytes:
    raw = (os.environ.get("PORTAL_JWT_SECRET") or "").strip()
    if raw:
        return raw.encode()
    try:  # development: the ephemeral secret core/auth.py generated for this process
        from core.auth import SECRET_KEY
        return str(SECRET_KEY).encode()
    except Exception:
        return b"qava-development-only-pseudonym-key"


def _key(env_var: str, purpose: bytes) -> bytes:
    explicit = (os.environ.get(env_var) or "").strip()
    if explicit:
        return explicit.encode()
    return hmac.new(_base_secret(), purpose, hashlib.sha256).digest()


def normalise_email(email: Optional[str]) -> str:
    return (email or "").strip().lower()


def email_pseudonym(email: Optional[str]) -> str:
    """16 hex chars, keyed. '' for an empty value. Never reversible without the key."""
    e = normalise_email(email)
    if not e:
        return ""
    return hmac.new(_key("AUDIT_PSEUDONYM_KEY", _EMAIL_PURPOSE), e.encode(), hashlib.sha256).hexdigest()[:16]


def ip_pseudonym(ip: Optional[str]) -> str:
    """Keyed replacement for the old ``sha256(ip)[:16]`` event-lead ip_hash."""
    value = (ip or "").strip()
    if not value:
        return ""
    return hmac.new(_key("EVENT_IP_HASH_KEY", _IP_PURPOSE), value.encode(), hashlib.sha256).hexdigest()[:16]


def actor_ref(user_id: Optional[int] = 0, email: Optional[str] = "") -> str:
    """What a log line may say about who did something: the account id when
    there is one, otherwise a keyed pseudonym of the email, otherwise '-'."""
    if user_id:
        return "user:%s" % user_id
    p = email_pseudonym(email)
    return ("email_hmac:%s" % p) if p else "-"
