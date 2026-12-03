"""
G1-1 Step 2 — ScopeContext: the single tenant-scope resolution primitive.

Resolves what a request is allowed to see from the AUTHENTICATED USER plus
DB-recorded project visibility (core/database.py::get_project_for_user /
get_visible_projects, via _project_visibility_where's owner/org/super_admin
rule) — never from a caller-supplied project_id taken at face value. A
project_id arriving in a request body, a job's stored params, or a mesh
message payload is a *claim*; ScopeContext.resolve() is what turns a claim
into a verified fact, or raises if it doesn't hold up.

This does not replace core/repository_scope.py::require_scope() (the "a
query forgot to pass any scope at all" guard) — it is the resolver that
produces a legitimate scope value in the first place. Both are meant to be
used together: resolve a ScopeContext at the authorization boundary, then
pass its .project_id into calls that require_scope() guards.

Deliberately a thin wrapper over the existing, already-tested visibility
rule (core/database.py::_project_visibility_where / get_project_for_user /
get_visible_projects — the same logic app.py's _kg_for_user /
_kg_visible_project_ids already used for the Knowledge Graph) rather than a
new membership model. Since G1-1 Step 3 (2026-11-04) that rule is: the
project owner OR an explicit `project_members` row, for every role except
super_admin (who sees everything). Same-org org_admin visibility was removed.

SEC-040 (2026-11-08): a context minted here carries a private marker
(`_VERIFIED`) that core/repository_scope.py::require_project_scope() checks,
so repository functions taking `scope=` can refuse a hand-built context.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional

import core.database as _db
from core.rbac import is_privileged_user

logger = logging.getLogger(__name__)

# SEC-040 (2026-11-08): a ScopeContext is only accepted by
# core/repository_scope.py::require_project_scope() when it was produced by
# resolve_scope() below — i.e. after a real
# get_project_for_user() lookup. The marker is a private module object, so a
# ScopeContext built by hand (e.g. from a raw request int) does not carry it.
# This guards against the accidental case ("I had a project_id, so I wrapped
# it"), not against deliberately hostile in-process code, which could import
# the marker; there is no in-process boundary against that.
_VERIFIED = object()


class ScopeDeniedError(Exception):
    """Raised when a requested project_id does not resolve to one the
    current user may see. Callers at an HTTP boundary should translate this
    to a 403/404 (404 to avoid confirming the project exists at all, matching
    the existing _kg_for_user precedent); callers at a non-HTTP boundary
    (mesh dispatch, workflow context, background-job revalidation) should
    treat it as a hard stop — never widen scope to "ignore the claim and
    proceed unscoped" as a fallback."""


@dataclass(frozen=True)
class ScopeContext:
    """A resolved, verified tenant scope for one operation.

    project_id, when set, is a project this user is CONFIRMED to be able to
    see (owner, same-org admin, or a privileged/super_admin account) — never
    merely "the project_id that was asked for." project_id is None either
    because no specific project was requested (a user-wide operation) or
    because the caller is privileged and the operation isn't pinned to one
    project; is_privileged distinguishes those two cases when it matters.
    """
    user_id: int
    role: str
    org_id: Optional[int]
    is_privileged: bool
    project_id: Optional[str]
    # Set only by resolve_scope(); see _VERIFIED above.
    _verified: object = field(default=None, repr=False, compare=False)

    def requires_project(self, operation: str = "") -> str:
        """Return project_id or raise ScopeDeniedError — for call sites that
        have no legitimate unscoped mode (e.g. per-project embeddings)."""
        if not self.project_id:
            raise ScopeDeniedError(
                f"operation{f' ({operation})' if operation else ''} requires a "
                "verified project scope, none was resolved"
            )
        return self.project_id


async def resolve_scope(
    current_user: dict,
    requested_project_id: Optional[object] = None,
) -> ScopeContext:
    """The one place a request's project claim gets checked against DB-recorded
    visibility. `requested_project_id` is whatever the caller asked to operate
    on (a route param, a stored job.project_id, a mesh payload field) — it is
    NEVER trusted as-is. If it's provided, it must resolve via
    get_project_for_user(); otherwise ScopeDeniedError is raised rather than
    silently dropping to an unscoped context. If it's omitted/blank, the
    returned context simply carries no project (fine for a user-wide list
    operation; callers needing one must call .requires_project())."""
    scope, _project = await _resolve(current_user, requested_project_id)
    return scope


def is_verified_scope(scope: object) -> bool:
    """True only for a ScopeContext minted by resolve_scope()."""
    return isinstance(scope, ScopeContext) and scope._verified is _VERIFIED


async def _resolve(current_user: dict, requested_project_id: Optional[object]):
    is_priv = is_privileged_user(current_user)
    validated_project_id: Optional[str] = None
    project = None
    if requested_project_id is not None and str(requested_project_id).strip():
        try:
            pid_int = int(requested_project_id)
        except (TypeError, ValueError) as _err:
            raise ScopeDeniedError(f"malformed project_id: {requested_project_id!r}") from _err
        project = await _db.get_project_for_user(pid_int, current_user)
        if project is None:
            raise ScopeDeniedError(
                f"project {requested_project_id} is not visible to user {current_user.get('id')}"
            )
        validated_project_id = str(project["id"])
    return ScopeContext(
        user_id=current_user["id"],
        role=current_user.get("role", "user"),
        org_id=current_user.get("org_id"),
        is_privileged=is_priv,
        project_id=validated_project_id,
        _verified=_VERIFIED,
    ), project


async def visible_project_ids(current_user: dict) -> Optional[list]:
    """None = unrestricted (privileged user) — matches the existing
    app.py::_kg_visible_project_ids contract exactly, so that function can
    delegate here instead of duplicating the rule."""
    if is_privileged_user(current_user):
        return None
    return [str(p["id"]) for p in await _db.get_visible_projects(current_user)]


async def revalidate_or_raise(current_user: dict, project_id: Optional[object], operation: str = "") -> None:
    """For a long-running background job: re-check, right before a
    subsequent sensitive read/write, that the job's owning user can still
    see its project — catches revocation that happened after the job
    started. No-op if project_id is falsy (nothing project-scoped to
    re-check). Raises ScopeDeniedError on failure; callers must treat that
    as fatal for the remaining job, not log-and-continue."""
    if not project_id:
        return
    await resolve_scope(current_user, project_id)
