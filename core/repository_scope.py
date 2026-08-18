"""
Wave 1 / Packet 1.8 (ADR-045, ADR-054) — tenant-scope enforcement primitive.

Packet 1.1 deliberately deferred operation-level repository interfaces
(an IdentityRepository.get_user(...)-style class per domain) — see ADR-049.
core/repository.py's RepositoryRouter only resolves a raw connection per
DatabaseDomain; it has no visibility into what query a caller runs after
getting one. That means there is, today, no real per-operation "repository
layer" call surface for a scoping check to intercept at — which is exactly
what this packet's own original scope line already anticipated: "does not
retroactively add this to domains not yet migrated through Packet 1.1." No
domain has an operation-level repository yet, so nothing in
core/database.py's existing 64 call sites is touched by this packet (see
ADR-054 for why retrofitting them now was rejected rather than attempted).

What this delivers instead: the enforcement primitive itself —
require_scope() — ready for whichever packet builds the first
operation-level repository (Packet 1.2/1.4) to call at each method's top,
the same "build the reusable contract now, wire it in later" pattern
Packet 1.3 used for core/durable_jobs.py's claim SQL.
"""


class UnscopedRepositoryCallError(RuntimeError):
    """Raised when a repository-layer operation on tenant-scoped data is
    invoked without any project_id or user_id. Deliberately a loud failure,
    not a silent filter — per ADR-045, a caller bug that would otherwise
    return unscoped (i.e. cross-tenant) data must never be masked as if it
    were a legitimate empty result."""


def require_scope(*, project_id=None, user_id=None, operation: str = "") -> None:
    """Call at the top of any repository-layer operation on tenant-scoped
    data, before running the query. Raises UnscopedRepositoryCallError if
    neither project_id nor user_id is provided — a falsy value (None, "",
    0) counts as missing, since none of those are real scope identifiers.
    A caller with a legitimate global/unscoped operation (e.g. looking up a
    user by email during login, or a SYSTEM-domain bootstrap query) should
    not call this at all, not call it with a placeholder value to satisfy
    it — this function only exists to catch the case where scoping was
    *meant* to happen and didn't, not to be worked around."""
    if not project_id and not user_id:
        suffix = f" ({operation})" if operation else ""
        raise UnscopedRepositoryCallError(
            f"repository call{suffix} must be scoped by project_id or "
            "user_id — refusing to run an unscoped query against "
            "tenant-scoped data"
        )
