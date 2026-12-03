"""The one place the ENV variable is read and validated (CR-08 / CR-48).

Behaviour is unchanged for the values already in use; what is new is that a misspelt value
(for example ``prodution``) stops startup instead of silently turning the production
safeguards off. An unset ENV is still accepted for now, so deploying this cannot break a host
that has not set it yet; the hosts should set ENV=production explicitly.
"""
import logging
import os

logger = logging.getLogger(__name__)

# "" = unset. Anything else not in this set is a configuration mistake.
ALLOWED_ENVS = frozenset({"", "development", "dev", "test", "staging", "production"})
DEV_ENVS = frozenset({"development", "dev", "test"})


class UnknownEnvError(RuntimeError):
    """ENV holds a value this application does not recognise."""


def env_value(default: str = "") -> str:
    """ENV, stripped and lower-cased. ``default`` is used only when ENV is unset or blank."""
    raw = os.environ.get("ENV", "").strip().lower()
    return raw or default


def validate_env() -> str:
    """Refuse an unknown ENV value; warn when it is unset. Returns the normalised value."""
    value = env_value()
    if value not in ALLOWED_ENVS:
        raise UnknownEnvError(
            f"ENV={value!r} is not one of {sorted(v for v in ALLOWED_ENVS if v)}. "
            "A typo here would silently disable the production safeguards."
        )
    if not value:
        logger.warning("ENV is not set: production safeguards are OFF. Set ENV=production on a live host.")
    return value
