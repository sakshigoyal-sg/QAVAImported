"""
SEC-040 (2026-11-08) — require_project_scope() and the `scope=` argument on
core/database.py's record-by-id functions.

Three things are pinned here:

1. The primitive: only a ScopeContext minted by core.scope_context.resolve_scope()
   (a real get_project_for_user() check) with a project is accepted. A raw int,
   None, a hand-built ScopeContext, a project-less (e.g. privileged) context, or a
   scope for a different project than the call names is refused loudly.
2. The binding: with `scope=`, a record id that belongs to another project reads
   as None / [] / False, and writes do not touch it.
3. The ratchet: in the route modules (app.py, core/automation_studio/routes.py,
   core/config_platform/routes.py) a call to one of
   core.database.SCOPED_BY_ID_FUNCTIONS must pass a real `scope=` argument,
   unless that exact (module, enclosing function, callee) is on the frozen
   LEGACY_UNSCOPED allow-list below. The allow-list is the current app.py debt
   (each entry is bound to the verified project some other way today, see
   docs/security/database-isolation-review.md); it may only shrink.

Isolated temp DB, no network.
"""
import ast
import inspect
import time
import uuid
from pathlib import Path

import aiosqlite
import pytest

import core.database as _database
import core.settings as _settings
from core.auth import hash_password
from core.database import create_project, create_user_with_role, init_db
from core.repository_scope import UnscopedRepositoryCallError, require_project_scope
from core.scope_context import ScopeContext, is_verified_scope, resolve_scope

pytestmark = pytest.mark.anyio
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
async def _isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "scope_enforcement.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await init_db()
    yield


async def _user(role="project_admin"):
    email = f"{role}-{uuid.uuid4().hex[:8]}@test.local"
    return await create_user_with_role(email, email.split("@")[0], hash_password("Correct-Horse-1"), role)


async def _two_projects():
    a, b = await _user(), await _user()
    pa = await create_project(a["id"], "A", "Client A", ["AP"])
    pb = await create_project(b["id"], "B", "Client B", ["AP"])
    return a, b, pa, pb


# ── 1. the primitive ─────────────────────────────────────────────────────────

async def test_only_a_resolved_scope_with_a_project_is_accepted():
    a, b, pa, pb = await _two_projects()
    scope = await resolve_scope(a, pa["id"])
    assert is_verified_scope(scope)
    assert require_project_scope(scope) == pa["id"]
    assert require_project_scope(scope, pa["id"]) == pa["id"]
    assert require_project_scope(scope, str(pa["id"])) == pa["id"]

    forged = ScopeContext(user_id=a["id"], role="project_admin", org_id=None, is_privileged=False,
                          project_id=str(pb["id"]))
    for bad in (None, pb["id"], str(pb["id"]), {"project_id": pb["id"]}, forged):
        with pytest.raises(UnscopedRepositoryCallError):
            require_project_scope(bad)
    # a scope for A cannot be used for a call that names B
    with pytest.raises(UnscopedRepositoryCallError, match="names project"):
        require_project_scope(scope, pb["id"])
    # a resolved scope with no project (user-wide, or a privileged account's) is not a project scope
    with pytest.raises(UnscopedRepositoryCallError, match="no"):
        require_project_scope(await resolve_scope(a, None))


async def test_resolve_scope_still_refuses_a_project_the_user_cannot_see():
    from core.scope_context import ScopeDeniedError
    a, b, pa, pb = await _two_projects()
    with pytest.raises(ScopeDeniedError):
        await resolve_scope(a, pb["id"])


# ── 2. the binding ───────────────────────────────────────────────────────────

async def _job_row(job_id, user_id, project_id):
    async with aiosqlite.connect(str(_database.DB_PATH)) as c:
        await c.execute("INSERT INTO job_history (job_id, user_id, job_type, status, created_at, project_id) "
                        "VALUES (?,?,?,?,?,?)", (job_id, user_id, "impact_analysis", "complete", time.time(), project_id))
        await c.commit()


async def test_scoped_reads_and_writes_never_cross_projects():
    a, b, pa, pb = await _two_projects()
    sa, sb = await resolve_scope(a, pa["id"]), await resolve_scope(b, pb["id"])

    # job
    await _job_row("job-b", b["id"], pb["id"])
    assert (await _database.get_job_by_id("job-b", scope=sb))["project_id"] == pb["id"]
    assert await _database.get_job_by_id("job-b", scope=sa) is None
    assert (await _database.get_job_by_id("job-b"))["job_id"] == "job-b"          # internal, unscoped form unchanged

    # execution run + steps
    await _database.create_execution_run("run-b", pb["id"], "tc:b", "job-b", "TC-1", "TEST", "26D", "mock_v1", b["id"])
    await _database.create_execution_step("run-b", 1, "click", "Approve", "passed", time.time(), time.time())
    assert (await _database.get_execution_run("run-b", scope=sb))["run_id"] == "run-b"
    assert await _database.get_execution_run("run-b", scope=sa) is None
    assert len(await _database.get_execution_steps("run-b", scope=sb)) == 1
    assert await _database.get_execution_steps("run-b", scope=sa) == []

    # suite members + last run
    d = await _database.create_executable_test_definition(pb["id"], "tc:b", "job-b", "TC-1",
                                                          [{"action": "click", "target": "x"}], "FUSION_TEST", b["id"])
    suite = await _database.create_automation_suite(pb["id"], "B suite", "", "", [d["id"]])
    assert len(await _database.get_suite_member_definitions(suite["id"], scope=sb)) == 1
    assert await _database.get_suite_member_definitions(suite["id"], scope=sa) == []
    assert await _database.set_suite_last_run(suite["id"], "sr-a", scope=sa) is False
    assert (await _database.get_automation_suite(pb["id"], suite["id"])).get("last_run_id") in (None, "")
    assert await _database.set_suite_last_run(suite["id"], "sr-b", scope=sb) is True

    # release cycle + opt-in decisions
    cycle = await _database.create_release_cycle(pb["id"], "26D", "2026-10-01", "2026-11-01")
    await _database.create_opt_in_decision(cycle["id"], pb["id"], "F-1", "Adopt", "fits", b["id"])
    assert (await _database.get_release_cycle_by_id(cycle["id"], scope=sb))["id"] == cycle["id"]
    assert await _database.get_release_cycle_by_id(cycle["id"], scope=sa) is None
    assert await _database.update_release_cycle(cycle["id"], scope=sa, status="ANALYZING") is None
    assert (await _database.get_release_cycle_by_id(cycle["id"]))["status"] == "SETUP"
    assert (await _database.update_release_cycle(cycle["id"], scope=sb, status="ANALYZING"))["status"] == "ANALYZING"
    assert len(await _database.get_opt_in_decisions(cycle["id"], scope=sb)) == 1
    assert await _database.get_opt_in_decisions(cycle["id"], scope=sa) == []

    # membership: a scope for A cannot list, grant or revoke on B
    for call in (_database.list_project_members(pb["id"], scope=sa),
                 _database.add_project_member(pb["id"], a["id"], "analyst", a["id"], scope=sa),
                 _database.remove_project_member(pb["id"], a["id"], a["id"], scope=sa),
                 _database.is_project_member(pb["id"], a["id"], scope=sa)):
        with pytest.raises(UnscopedRepositoryCallError):
            await call
    assert not await _database.is_project_member(pb["id"], a["id"])
    # a request-path grant cannot record a free-text role
    with pytest.raises(ValueError):
        await _database.add_project_member(pb["id"], a["id"], "super_admin", b["id"], scope=sb)
    await _database.add_project_member(pb["id"], a["id"], "viewer", b["id"], scope=sb)
    assert [m["user_id"] for m in await _database.list_project_members(pb["id"], scope=sb)] == [a["id"]]


# ── 3. the ratchet ───────────────────────────────────────────────────────────

ROUTE_MODULES = ("app.py", "core/automation_studio/routes.py", "core/config_platform/routes.py")

# (module, enclosing function, callee) — current request-path calls without scope=.
# Each is bound to the verified project another way today (see the review doc,
# "require_scope enforcement"). Remove an entry when its call site passes scope=.
LEGACY_UNSCOPED = {
    # in-memory/legacy job lookups: owner check or explicit project match follows the read
    ("app.py", "_authorize_job_artifact_read", "get_job_by_id"),
    ("app.py", "get_process_map", "get_job_by_id"),
    ("app.py", "generate_from_process_map", "get_job_by_id"),
    ("app.py", "run_process_map_generate_job", "get_job_by_id"),
    ("app.py", "_load_authorized_completed_impact_job", "get_job_by_id"),
    ("app.py", "copilot_release_assurance", "get_job_by_id"),
    # release-cycle routes: the cycle comes from get_or_create_cycle(verified project_id)
    ("app.py", "release_cycle_current", "get_job_by_id"),
    ("app.py", "release_cycle_reanalyze", "get_job_by_id"),
    ("app.py", "release_cycle_sign_off", "get_job_by_id"),
    ("app.py", "_release_cycle_trigger_auto_analysis", "update_release_cycle"),
    ("app.py", "release_cycle_current", "update_release_cycle"),
    ("app.py", "release_cycle_update_dates", "update_release_cycle"),
    ("app.py", "release_cycle_reanalyze", "update_release_cycle"),
    ("app.py", "release_cycle_sign_off", "update_release_cycle"),
    ("app.py", "release_cycle_get_opt_in_decisions", "get_opt_in_decisions"),
    # execution evidence / suites: explicit project comparison or a project-bound suite lookup precedes it
    ("app.py", "run_execution_job", "get_execution_run"),
    ("app.py", "copilot_execution_run_detail", "get_execution_run"),
    ("app.py", "copilot_execution_run_detail", "get_execution_steps"),
    ("app.py", "copilot_run_automation_suite", "get_suite_member_definitions"),
    ("app.py", "copilot_run_automation_suite", "set_suite_last_run"),
    ("app.py", "copilot_run_automation_suite", "get_release_cycle_by_id"),
    ("app.py", "copilot_run_automation_suite", "update_release_cycle"),
    ("app.py", "copilot_automation_suite_operations", "get_suite_member_definitions"),
}


def _unscoped_calls(relpath: str) -> set:
    tree = ast.parse((ROOT / relpath).read_text())
    targets = set(_database.SCOPED_BY_ID_FUNCTIONS)
    found = set()

    def visit(node, enclosing):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(child, child.name)
                continue
            if isinstance(child, ast.Call):
                f = child.func
                name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
                if name in targets:
                    scoped = any(k.arg == "scope" and not (isinstance(k.value, ast.Constant) and k.value.value is None)
                                 for k in child.keywords)
                    if not scoped:
                        found.add((relpath, enclosing, name))
            visit(child, enclosing)

    visit(tree, "<module>")
    return found


def test_every_listed_function_really_takes_a_keyword_only_scope():
    for name in _database.SCOPED_BY_ID_FUNCTIONS:
        p = inspect.signature(getattr(_database, name)).parameters.get("scope")
        assert p is not None and p.kind is inspect.Parameter.KEYWORD_ONLY, name


def test_route_modules_pass_scope_to_record_by_id_functions():
    found = set()
    for m in ROUTE_MODULES:
        found |= _unscoped_calls(m)
    new = found - LEGACY_UNSCOPED
    assert not new, ("request-path call(s) to a record-by-id repository function without scope=. "
                     "Resolve the project with core.scope_context.resolve_scope() and pass scope=: "
                     f"{sorted(new)}")
    stale = LEGACY_UNSCOPED - found
    assert not stale, f"LEGACY_UNSCOPED entries that no longer exist - remove them (the list only shrinks): {sorted(stale)}"


def test_studio_and_config_platform_routes_have_no_legacy_debt():
    assert not [e for e in LEGACY_UNSCOPED if e[0] != "app.py"]
