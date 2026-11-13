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


def _is_missing_scope_value(value) -> bool:
    """A scope identifier is "missing" if it's `None`, or a string that's
    empty/whitespace-only. Anything else — including numeric `0`, which is
    falsy but a perfectly legitimate id — counts as provided. Truthiness
    alone (`not value`) is deliberately NOT used: it would reject a real
    `user_id=0`/`project_id=0` as missing, which is exactly the bug an
    earlier version of this function had (see require_scope()'s history —
    first fixed to `is None` only, which then let a blank/whitespace
    string like " " slip through as "provided" since it isn't `None`
    either; this function is the corrected, complete check)."""
    if value is None:
        return True
    if isinstance(value, str) and not value.strip():
        return True
    return False


def require_scope(*, project_id=None, user_id=None, operation: str = "") -> None:
    """Call at the top of any repository-layer operation on tenant-scoped
    data, before running the query. Raises UnscopedRepositoryCallError if
    neither project_id nor user_id is provided — "provided" means not
    missing per _is_missing_scope_value() above: `None` and blank/
    whitespace-only strings count as missing; a legitimate numeric `0`
    identifier counts as provided. A caller with a legitimate global/
    unscoped operation (e.g. looking up a user by email during login, or a
    SYSTEM-domain bootstrap query) should not call this at all, not call it
    with a placeholder value to satisfy it — this function only exists to
    catch the case where scoping was *meant* to happen and didn't, not to
    be worked around."""
    if _is_missing_scope_value(project_id) and _is_missing_scope_value(user_id):
        suffix = f" ({operation})" if operation else ""
        raise UnscopedRepositoryCallError(
            f"repository call{suffix} must be scoped by project_id or "
            "user_id — refusing to run an unscoped query against "
            "tenant-scoped data"
        )


def require_project_scope(scope, project_id=None, *, operation: str = "") -> int:
    """SEC-040 (2026-11-08) — the enforced form of require_scope() for
    project-scoped repository functions.

    `scope` must be a core.scope_context.ScopeContext minted by
    resolve_scope() (i.e. produced by a real
    get_project_for_user() visibility check) and must carry a project. A raw
    int, None, a hand-built ScopeContext, or a privileged context with no
    project resolved is refused with UnscopedRepositoryCallError. When the
    call also names a project (`project_id`), it must equal the scope's
    project — a mismatch is a caller bug, never silently re-scoped.

    Returns the verified project id as an int, for the caller to bind its SQL
    with (`... AND project_id=?`). Record ids that are not in that project
    then simply do not match, so the caller returns None / False and the
    route answers 404.

    Where this is enforced today, and the ratchet that stops new request-path
    callers skipping it, is documented in docs/security/database-isolation-review.md
    and tests/test_repository_scope_enforcement.py.
    """
    from core.scope_context import is_verified_scope  # deferred: scope_context imports core.database

    suffix = f" ({operation})" if operation else ""
    if not is_verified_scope(scope):
        raise UnscopedRepositoryCallError(
            f"repository call{suffix} needs a ScopeContext from resolve_scope(); "
            f"got {type(scope).__name__}"
        )
    if _is_missing_scope_value(scope.project_id):
        raise UnscopedRepositoryCallError(
            f"repository call{suffix} needs a scope with a verified project; this scope has none"
        )
    if project_id is not None and str(project_id).strip() != str(scope.project_id).strip():
        raise UnscopedRepositoryCallError(
            f"repository call{suffix} names project {project_id!r} but the verified scope is project "
            f"{scope.project_id!r}"
        )
    return int(scope.project_id)
