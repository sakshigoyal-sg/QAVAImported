"""SEC-070 — AgentMemory project isolation.

Every AgentMemory is opened in one namespace (a project, or the platform-global
one). These tests pin: no cross-namespace reads, JSON vs Redis parity, the
non-destructive legacy migration, the ScopeContext gate for request paths, and the
run_agent.py CLI scope flags.
"""
import asyncio
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from agent import memory as _memory
from agent import redis_memory as _rm
from agent.memory import AgentMemory, MemoryScope, MemoryScopeError

REPO = Path(__file__).resolve().parent.parent


# ── helpers ───────────────────────────────────────────────────────────────────

class _FakeRedisClient:
    """Minimal redis-py stand-in: the three calls _RedisLayer makes."""

    def __init__(self):
        self.data = {}

    def setex(self, key, ttl, value):
        self.data[key] = value

    def get(self, key):
        return self.data.get(key)

    def ttl(self, key):
        return 100


@pytest.fixture
def no_redis(monkeypatch):
    layer = _rm._RedisLayer()          # ENABLE_REDIS unset in tests -> unavailable
    layer._available = False
    layer._client = None
    monkeypatch.setattr(_rm, "redis_layer", layer)
    return layer


@pytest.fixture
def fake_redis(monkeypatch):
    layer = _rm._RedisLayer()
    client = _FakeRedisClient()
    layer._client = client
    layer._available = True
    monkeypatch.setattr(_rm, "redis_layer", layer)
    return client


def _write_project_data(m: AgentMemory, tag: str) -> None:
    m.add_fact(f"secret fact of {tag}", source=f"{tag}.pdf", module="Finance")
    m.add_best_practice(f"practice only {tag} knows", area="Finance")
    m.record_quality_score(f"job-{tag}", {"overall": 42}, module="Finance")
    m.log_improvement(trigger=f"trigger {tag}", action=f"action {tag}", result="ok")
    if not m.scope.is_global:
        m.store_config_workbook(f"{tag}_GL_config.xlsx", "Finance", {"config_items_count": 3})


def _visible(m: AgentMemory, tag: str) -> dict:
    """Everything a reader of this namespace could learn about `tag`."""
    return {
        "facts": [f for f in m.get_facts_for_module("Finance") if tag in f["fact"]],
        "search": [f for f in m.search_knowledge(f"secret fact of {tag}") if tag in f["fact"]],
        "practices": [p for p in m.get_best_practices() if tag in p["practice"]],
        "scores": [s for s in m.get_recent_quality_scores(100) if tag in s["job_id"]],
        "improvements": [i for i in m.get_improvement_history(100) if tag in i["action"]],
        "workbooks": [w for w in m.get_config_workbooks() if tag in w["filename"]],
    }


def _empty(v: dict) -> bool:
    return all(not x for x in v.values())


# ── namespace isolation ───────────────────────────────────────────────────────

def test_cross_project_reads_return_nothing(tmp_path, no_redis):
    p1 = AgentMemory(memory_dir=str(tmp_path), scope="1")
    _write_project_data(p1, "acme")
    p2 = AgentMemory(memory_dir=str(tmp_path), scope="2")
    assert _empty(_visible(p2, "acme"))
    assert p2.get_knowledge_summary()["facts_count"] == 0
    assert p2.get_latest_config() is None
    # and the owner still sees its own data after a reload
    assert all(_visible(AgentMemory(memory_dir=str(tmp_path), scope=1), "acme").values())


def test_global_namespace_is_not_readable_as_a_project_and_vice_versa(tmp_path, no_redis):
    g = AgentMemory(memory_dir=str(tmp_path))                    # default = global
    assert g.scope.is_global and g.scope.namespace == "global"
    _write_project_data(g, "platform")
    p = AgentMemory(memory_dir=str(tmp_path), scope="7")
    assert _empty(_visible(p, "platform"))
    _write_project_data(p, "tenant7")
    g2 = AgentMemory(memory_dir=str(tmp_path), scope="global")
    assert _empty(_visible(g2, "tenant7"))
    assert g2.get_stats()["runs_total"] == g.get_stats()["runs_total"]


def test_namespaces_live_in_separate_files(tmp_path, no_redis):
    AgentMemory(memory_dir=str(tmp_path), scope="3").add_fact("f", "s")
    AgentMemory(memory_dir=str(tmp_path)).add_fact("g", "s")
    assert (tmp_path / "projects" / "3" / "agent_state.json").is_file()
    assert (tmp_path / "global" / "agent_state.json").is_file()
    stamps = {json.loads(p.read_text())["_scope"] for p in tmp_path.rglob("agent_state.json")}
    assert stamps == {"project:3", "global"}


def test_global_namespace_refuses_project_config_workbooks(tmp_path, no_redis):
    g = AgentMemory(memory_dir=str(tmp_path))
    with pytest.raises(MemoryScopeError):
        g.store_config_workbook("Customer_config.xlsx", "Finance", {"k": 1})
    assert g.get_config_workbooks() == []


@pytest.mark.parametrize("bad", ["../1", "0", "-1", "abc", "1/2", "1 OR 1", "", " ", True, 1.5, "01"])
def test_malformed_project_ids_are_rejected(tmp_path, bad):
    with pytest.raises(MemoryScopeError):
        AgentMemory(memory_dir=str(tmp_path), scope=bad)
    assert not (tmp_path / "projects").exists() or not any((tmp_path / "projects").iterdir())


def test_a_file_stamped_for_another_namespace_is_never_loaded(tmp_path, no_redis):
    AgentMemory(memory_dir=str(tmp_path), scope="1").add_fact("project one secret", "s", "Finance")
    (tmp_path / "projects" / "2").mkdir(parents=True)
    src = (tmp_path / "projects" / "1" / "agent_state.json").read_text()
    (tmp_path / "projects" / "2" / "agent_state.json").write_text(src)      # misplaced copy
    p2 = AgentMemory(memory_dir=str(tmp_path), scope="2")
    assert p2.search_knowledge("project one secret") == []
    kept = [p for p in (tmp_path / "projects" / "2").iterdir() if p.name.startswith("agent_state.corrupt-")]
    assert len(kept) == 1 and kept[0].read_text() == src                      # set aside, not deleted


def test_record_run_accepts_kb_entries_added(tmp_path, no_redis):
    m = AgentMemory(memory_dir=str(tmp_path), scope="1")
    before = m.get_stats()["kb_entries_added"]
    m.record_run(kb_entries_added=1)     # agent/tools.py::_tool_ingest_document's call
    assert m.get_stats()["kb_entries_added"] == before + 1


# ── Redis parity ──────────────────────────────────────────────────────────────

def _scenario(memory_dir: str) -> dict:
    p1 = AgentMemory(memory_dir=memory_dir, scope="1")
    _write_project_data(p1, "acme")
    g = AgentMemory(memory_dir=memory_dir)
    _write_project_data(g, "platform")
    out = {}
    for scope in ("1", "2", "global"):
        m = AgentMemory(memory_dir=memory_dir, scope=scope)
        out[scope] = {tag: {k: len(v) for k, v in _visible(m, tag).items()} for tag in ("acme", "platform")}
    return out


def test_json_only_and_redis_backed_memory_return_identical_reads(tmp_path, monkeypatch):
    layer = _rm._RedisLayer()
    monkeypatch.setattr(_rm, "redis_layer", layer)
    json_only = _scenario(str(tmp_path / "json"))

    client = _FakeRedisClient()
    layer._client, layer._available = client, True
    with_redis = _scenario(str(tmp_path / "redis"))

    assert json_only == with_redis
    assert json_only["2"]["acme"] == {k: 0 for k in json_only["2"]["acme"]}
    assert json_only["global"]["acme"] == {k: 0 for k in json_only["global"]["acme"]}
    assert json_only["1"]["platform"] == {k: 0 for k in json_only["1"]["platform"]}
    prefix = _rm._KEY
    # project 2 was only opened (fresh seeded state), never handed project 1's data
    assert set(client.data) == {f"{prefix}:project:1", f"{prefix}:project:2", f"{prefix}:global"}
    assert "acme" not in client.data[f"{prefix}:project:2"]
    assert "acme" not in client.data[f"{prefix}:global"]
    assert prefix not in client.data                       # the old single unscoped key is never written


def test_redis_warm_load_stays_inside_its_namespace(tmp_path, fake_redis):
    AgentMemory(memory_dir=str(tmp_path), scope="1").add_fact("cached project one fact", "s", "Finance")
    (tmp_path / "projects" / "1" / "agent_state.json").unlink()          # JSON gone, Redis copy remains
    assert AgentMemory(memory_dir=str(tmp_path), scope="1").search_knowledge("cached project one fact")
    assert AgentMemory(memory_dir=str(tmp_path), scope="2").search_knowledge("cached project one fact") == []
    assert AgentMemory(memory_dir=str(tmp_path)).search_knowledge("cached project one fact") == []


def test_a_mis_keyed_redis_snapshot_is_ignored(tmp_path, fake_redis):
    AgentMemory(memory_dir=str(tmp_path), scope="1").add_fact("project one secret", "s", "Finance")
    key1, key2 = _rm._RedisLayer.key_for("project:1"), _rm._RedisLayer.key_for("project:2")
    fake_redis.data[key2] = fake_redis.data[key1]                          # wrong key, right-looking data
    assert AgentMemory(memory_dir=str(tmp_path), scope="2").search_knowledge("project one secret") == []


def test_an_unstamped_redis_snapshot_is_ignored(tmp_path, fake_redis):
    fake_redis.data[_rm._RedisLayer.key_for("project:5")] = json.dumps(
        {"oracle_knowledge": {"facts": [{"fact": "unstamped", "source": "s", "module": "Finance"}]},
         "_saved_at": 9e12})
    assert AgentMemory(memory_dir=str(tmp_path), scope="5").search_knowledge("unstamped") == []


@pytest.mark.parametrize("bad", ["", "project:", "project:0", "project:1/../2", "projects:1", "GLOBAL", None, "project:a"])
def test_redis_key_for_rejects_anything_but_a_valid_namespace(bad):
    with pytest.raises(ValueError):
        _rm._RedisLayer.key_for(bad)


def test_redis_layer_has_no_unscoped_accessors():
    assert not hasattr(_rm._RedisLayer, "set_key") and not hasattr(_rm._RedisLayer, "get_key")


# ── legacy migration ──────────────────────────────────────────────────────────

def _legacy_doc() -> dict:
    return {
        "oracle_knowledge": {
            "facts": [{"fact": "customer fact", "source": "acme.pdf", "module": "Finance", "added_at": "x"}],
            "best_practices": [{"practice": "legacy reference practice", "area": "general"}],
            "module_info": {"GL": {"description": "ledger"}},
            "oic_patterns": ["legacy pattern"],
            "fusion_modules": {"P2P": {"description": "legacy p2p"}},
        },
        "quality_scores": {"job-1": {"overall": 50, "timestamp": "t"}},
        "improvement_history": [{"timestamp": "t", "trigger": "x", "action": "acme content", "result": "r"}],
        "config_workbooks": [{"filename": "ACME_config.xlsx", "module": "Finance", "summary": {}}],
        "agent_stats": {"runs_total": 43, "jobs_analysed": 160},
    }


def test_legacy_file_is_kept_byte_for_byte_and_only_reference_data_reaches_global(tmp_path, no_redis):
    legacy = tmp_path / "agent_state.json"
    legacy.write_text(json.dumps(_legacy_doc()))
    digest = hashlib.sha256(legacy.read_bytes()).hexdigest()

    g = AgentMemory(memory_dir=str(tmp_path))
    assert hashlib.sha256(legacy.read_bytes()).hexdigest() == digest       # untouched
    assert [p["practice"] for p in g.get_best_practices()] == ["legacy reference practice"]
    assert g.get_module_context("GL") == {"description": "ledger"}
    assert g.get_stats()["runs_total"] == 43
    # project-derived, unattributed legacy content is NOT promoted to global
    assert g.search_knowledge("customer fact") == []
    assert g.get_recent_quality_scores(10) == []
    assert g.get_improvement_history(10) == []
    assert g._state["_migrated_from_legacy"]["left_in_legacy_file_only"] == {
        "facts": 1, "quality_scores": 1, "improvement_history": 1, "config_workbooks": 1}
    assert g.legacy_unscoped_summary()["config_workbooks"] == 1

    # a project namespace gets nothing from the legacy file
    p = AgentMemory(memory_dir=str(tmp_path), scope="1")
    assert "legacy reference practice" not in [x["practice"] for x in p.get_best_practices()]
    assert p.get_stats()["runs_total"] == 0

    # migration runs once: later global writes are not overwritten by a re-migration
    g.record_run()
    assert AgentMemory(memory_dir=str(tmp_path)).get_stats()["runs_total"] == 44
    assert hashlib.sha256(legacy.read_bytes()).hexdigest() == digest


def test_unreadable_legacy_file_is_left_alone(tmp_path, no_redis):
    legacy = tmp_path / "agent_state.json"
    legacy.write_text("{ not json")
    g = AgentMemory(memory_dir=str(tmp_path))
    assert legacy.read_text() == "{ not json"
    assert g.legacy_unscoped_summary() is None
    assert "_migrated_from_legacy" not in g._state


# ── ScopeContext gate for request / mesh paths ────────────────────────────────

def _ctx(project_id=None, privileged=False):
    from core.scope_context import ScopeContext
    return ScopeContext(user_id=9, role="analyst", org_id=1, is_privileged=privileged, project_id=project_id)


def test_for_scope_context_requires_a_resolved_context(tmp_path):
    from core.scope_context import ScopeDeniedError
    with pytest.raises(ScopeDeniedError):
        AgentMemory.for_scope_context({"project_id": "1"}, memory_dir=str(tmp_path))
    with pytest.raises(ScopeDeniedError):
        AgentMemory.for_scope_context(_ctx(None), memory_dir=str(tmp_path))       # no project, no fallback


def test_for_scope_context_opens_only_the_verified_project(tmp_path, no_redis):
    m = AgentMemory.for_scope_context(_ctx("12"), memory_dir=str(tmp_path))
    assert m.scope == MemoryScope.project("12")


def test_global_namespace_through_scope_context_needs_privilege_and_an_explicit_flag(tmp_path, no_redis):
    from core.scope_context import ScopeDeniedError
    with pytest.raises(ScopeDeniedError):
        AgentMemory.for_scope_context(_ctx("12", privileged=False), memory_dir=str(tmp_path), platform_global=True)
    assert AgentMemory.for_scope_context(_ctx(None, privileged=True), memory_dir=str(tmp_path),
                                         platform_global=True).scope.is_global
    # privileged but no flag -> still needs a project, never silently global
    with pytest.raises(ScopeDeniedError):
        AgentMemory.for_scope_context(_ctx(None, privileged=True), memory_dir=str(tmp_path))


def test_memory_for_user_runs_resolve_scope(tmp_path, no_redis, monkeypatch):
    import core.scope_context as sc
    from core.scope_context import ScopeDeniedError
    seen = []

    async def fake_get_project_for_user(pid, user):
        seen.append(pid)
        return {"id": pid} if pid == 7 else None

    monkeypatch.setattr(sc._db, "get_project_for_user", fake_get_project_for_user)
    user = {"id": 9, "role": "analyst", "email": "someone@example.com"}
    m = asyncio.run(_memory.memory_for_user(user, "7", memory_dir=str(tmp_path)))
    assert m.scope.namespace == "project:7"
    with pytest.raises(ScopeDeniedError):
        asyncio.run(_memory.memory_for_user(user, "8", memory_dir=str(tmp_path)))
    with pytest.raises(ScopeDeniedError):
        asyncio.run(_memory.memory_for_user(user, None, memory_dir=str(tmp_path)))
    assert seen == [7, 8]


def test_no_mesh_agent_or_app_route_reads_agent_memory():
    """Pins the reachability finding: if a mesh agent or app.py starts using
    AgentMemory, it must go through for_scope_context / memory_for_user."""
    offenders = []
    for p in list((REPO / "agent" / "mesh").glob("*.py")) + [REPO / "app.py"]:
        text = p.read_text()
        for needle in ("AgentMemory(", "agent.memory import", "from .memory import", "from ..memory import"):
            if needle in text and "for_scope_context" not in text and "memory_for_user" not in text:
                offenders.append(f"{p.name}: {needle}")
    assert offenders == []


# ── run_agent.py CLI scope flags ──────────────────────────────────────────────

@pytest.fixture
def run_agent_mod(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)          # its import-time log file lands in tmp, not the repo
    monkeypatch.syspath_prepend(str(REPO))
    import importlib
    import run_agent
    return importlib.reload(run_agent)


def _args(**kw):
    import argparse
    base = dict(project=None, platform_global=False, ingest_file=None, ingest_dir=None,
                ingest_text=False, review_config=None)
    base.update(kw)
    return argparse.Namespace(**base)


def test_cli_defaults_to_global_for_operational_commands(run_agent_mod):
    scope, err = run_agent_mod.resolve_memory_scope(_args())
    assert err is None and scope.is_global


def test_cli_project_flag_selects_that_project(run_agent_mod):
    scope, err = run_agent_mod.resolve_memory_scope(_args(project="685"))
    assert err is None and scope.namespace == "project:685"


@pytest.mark.parametrize("cmd", [dict(ingest_file="x.pdf"), dict(ingest_dir="d"),
                                 dict(ingest_text=True), dict(review_config="wb.xlsx")])
def test_cli_customer_content_commands_need_an_explicit_scope(run_agent_mod, cmd):
    scope, err = run_agent_mod.resolve_memory_scope(_args(**cmd))
    assert scope is None and "--project" in err and "--platform-global" in err
    assert run_agent_mod.resolve_memory_scope(_args(platform_global=True, **cmd))[0].is_global
    assert run_agent_mod.resolve_memory_scope(_args(project="3", **cmd))[0].namespace == "project:3"


def test_cli_rejects_conflicting_or_malformed_scope(run_agent_mod):
    assert run_agent_mod.resolve_memory_scope(_args(project="1", platform_global=True))[1]
    assert run_agent_mod.resolve_memory_scope(_args(project="../etc"))[1]


def test_cli_exits_before_doing_anything_without_a_scope(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_")}
    r = subprocess.run([sys.executable, str(REPO / "run_agent.py"), "--ingest-file", "nothing.pdf"],
                       cwd=str(tmp_path), env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 2
    assert "--platform-global" in r.stderr
