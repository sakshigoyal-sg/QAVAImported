"""
Regression tests for the data-layer / platform-services review pass
(core/database.py, core/repository.py, core/telemetry, core/prompt_store,
core/evaluation, agent/**).

Every test here failed against the code as it stood before the review, and no
test touches the network, a real LLM, or data/portal.db — each uses a temp DB
(the same isolation pattern as tests/test_regression_suite_lineage.py).

Async tests are marked anyio and request their DB fixture explicitly instead of
through an autouse async fixture: a *sync* test depending on an async autouse
fixture is an error on pytest >= 9.
"""
import asyncio
import json
import sqlite3
import sys
import time
import types
from types import SimpleNamespace

import aiosqlite
import pytest

import core.database as _database
import core.settings as _settings
from core.repository import DatabaseDomain


# ── fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
async def db_env(monkeypatch, tmp_path):
    db_path = tmp_path / "platform_review.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await _database.init_db()
    yield db_path


@pytest.fixture
async def split_identity_env(monkeypatch, tmp_path):
    """Emulates DATABASE_BACKEND_IDENTITY=postgres: the IDENTITY domain reads and
    writes a *different* database than every other domain, so the main database's
    own users / copilot_projects tables stay empty — exactly the situation a SQL
    JOIN across the two domains cannot see through."""
    main_db, identity_db = tmp_path / "main.db", tmp_path / "identity.db"
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    monkeypatch.setattr(_database, "DB_PATH", identity_db)
    await _database.init_db()
    monkeypatch.setattr(_database, "DB_PATH", main_db)
    await _database.init_db()

    real_connection = _database._repo.connection

    def _connection(domain):
        if domain is DatabaseDomain.IDENTITY:
            return aiosqlite.connect(identity_db)
        return real_connection(domain)

    monkeypatch.setattr(_database._repo, "connection", _connection)
    yield main_db, identity_db


def _job(job_id, user_id=None, status="complete", job_type="test_generation", project_id=None, error=None):
    return SimpleNamespace(
        job_id=job_id, job_type=job_type, status=status, progress=100, message="m", error=error,
        created_at=time.time() - 5, params={}, stats={}, output_excel_path=None,
        output_json_path=None, output_word_path=None, output_pdf_path=None, project_id=project_id,
    )


# ── cross-domain SQL (IDENTITY on PostgreSQL) ─────────────────────────────────

@pytest.mark.anyio
async def test_get_all_activity_resolves_users_through_the_identity_domain(split_identity_env):
    user = await _database.create_user("pg.user@example.com", "pguser", "not-a-hash")
    await _database.upsert_job(_job("job-1"), user["id"])
    rows = await _database.get_all_activity()
    # the old INNER JOIN against the main database's (empty) users table returned []
    assert [r["job_id"] for r in rows] == ["job-1"]
    assert rows[0]["user_email"] == "pg.user@example.com"
    assert rows[0]["user_name"] == "pguser"


@pytest.mark.anyio
async def test_get_all_activity_keeps_jobs_whose_user_no_longer_resolves(split_identity_env):
    await _database.upsert_job(_job("orphan-1"), 424242)
    rows = await _database.get_all_activity()
    assert [r["job_id"] for r in rows] == ["orphan-1"]
    assert rows[0]["user_email"] is None


@pytest.mark.anyio
async def test_webhook_source_lifecycle_works_when_projects_live_in_the_identity_domain(split_identity_env):
    user = await _database.create_user("owner@example.com", "owner", "not-a-hash")
    project = await _database.create_project(user["id"], "P1", "Client", [], None, None)

    created = await _database.create_webhook_source("src-pg", project["id"], "custom", "s3cret", user["id"])
    assert created["project_id"] == project["id"]
    got = await _database.get_webhook_source("src-pg")
    assert got is not None and got["secret"] == "s3cret"

    with pytest.raises(ValueError):
        await _database.create_webhook_source("src-ghost", 987654, "custom", "x", user["id"])


@pytest.mark.anyio
async def test_webhook_source_is_unknown_once_its_project_is_gone(split_identity_env):
    _main, identity_db = split_identity_env
    user = await _database.create_user("owner2@example.com", "owner2", "not-a-hash")
    project = await _database.create_project(user["id"], "P2", "Client", [], None, None)
    await _database.create_webhook_source("src-gone", project["id"], "custom", "s3cret", user["id"])
    con = sqlite3.connect(identity_db)
    con.execute("DELETE FROM copilot_projects WHERE id=?", (project["id"],))
    con.commit()
    con.close()
    assert await _database.get_webhook_source("src-gone") is None


# ── approval race ─────────────────────────────────────────────────────────────

@pytest.mark.anyio
async def test_concurrent_approvals_of_one_test_case_serialize_cleanly(db_env):
    results = await asyncio.gather(*[
        _database.create_executable_test_definition(
            1, "tc-race", f"job-{i}", "TC-1", [{"action": "click"}], "UAT", 1,
        )
        for i in range(6)
    ], return_exceptions=True)
    assert not [r for r in results if isinstance(r, Exception)], results
    con = sqlite3.connect(db_env)
    active = con.execute(
        "SELECT COUNT(*) FROM executable_test_definitions WHERE tc_entity_id='tc-race' AND status='ACTIVE'"
    ).fetchone()[0]
    versions = sorted(r[0] for r in con.execute(
        "SELECT version FROM executable_test_definitions WHERE tc_entity_id='tc-race'"))
    con.close()
    assert active == 1
    assert versions == [1, 2, 3, 4, 5, 6]


# ── telemetry ─────────────────────────────────────────────────────────────────

@pytest.mark.anyio
async def test_record_job_complete_is_actually_stored(db_env):
    from core.telemetry import Telemetry
    Telemetry().record_job_complete(
        job_type="e2e_scenario", module="m", provider="p", model="x", duration_ms=1200,
        input_tokens=0, output_tokens=0, quality_score=0.8, user_id=7, project_id="3",
    )
    con = sqlite3.connect(db_env)
    rows = con.execute("SELECT event_type, job_type, cost_usd, quality_score FROM telemetry_events").fetchall()
    con.close()
    # the NOT NULL cost_usd column rejected the explicit None, and the best-effort
    # writer swallowed the error: this used to be []
    assert rows == [("job_complete", "e2e_scenario", 0.0, 0.8)]


async def _seed_dashboard(db_path):
    now = time.time()
    con = sqlite3.connect(db_path)
    ev = ("INSERT INTO telemetry_events (event_type, job_type, project_id, user_id, module, provider, model,"
          " duration_ms, input_tokens, output_tokens, cost_usd, quality_score, error, created_at)"
          " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
    con.executemany(ev, [
        ("llm", "test_generation", "1", 1, "", "anthropic", "m", 1000, 100, 50, 0.10, 0.8, None, now - 60),
        ("llm", "test_generation", "1", 1, "", "anthropic", "m", 3000, 300, 150, 0.30, 0.6, "boom", now - 50),
        ("llm", "impact_analysis", "2", 1, "", "groq", "m", 2000, 200, 100, 0.05, None, None, now - 40),
        ("llm", "", "2", 1, "", "groq", "m", 2000, 0, 0, 0.0, 0.5, None, now - 30),
        ("llm", "test_generation", "1", 1, "", "anthropic", "m", 9999, 9, 9, 99.0, 0.1, None, now - 40 * 86400),
    ])
    jh = ("INSERT INTO job_history (job_id, user_id, job_type, status, progress, message, error, created_at, project_id)"
          " VALUES (?,?,?,?,?,?,?,?,?)")
    con.executemany(jh, [
        ("a", 1, "test_generation", "complete", 100, "", None, now - 100, 1),
        ("b", 1, "test_generation", "failed", 0, "", "Invalid API key (401)", now - 90, 1),
        ("c", 1, "test_generation", "failed", 0, "", "model crashed", now - 80, 1),
        ("d", 1, "impact_analysis", "complete", 100, "", None, now - 70, 2),
        ("e", 1, "impact_analysis", "running", 50, "", None, now - 60, 2),
        ("old", 1, "impact_analysis", "failed", 0, "", "x", now - 40 * 86400, 2),
    ])
    con.commit()
    con.close()


@pytest.mark.anyio
async def test_dashboard_numbers_are_unchanged_by_the_query_consolidation(db_env):
    from core.telemetry import Telemetry
    await _seed_dashboard(db_env)
    d = await Telemetry().get_dashboard(days=7)
    assert d["total_events"] == 4
    assert d["total_cost_usd"] == 0.45
    assert d["total_input_tokens"] == 600 and d["total_output_tokens"] == 300
    assert d["avg_latency_ms"] == 2000
    assert d["cost_by_provider"] == {"anthropic": 0.4, "groq": 0.05}
    assert d["total_jobs"] == 2 and d["total_failed"] == 2 and d["config_errors"] == 1
    assert d["by_feature"] == {
        "test_generation": {"count": 3, "cost_usd": 0.4, "avg_quality": 70},
        "impact_analysis": {"count": 2, "cost_usd": 0.05, "avg_quality": None},
    }
    # platform failures = 2 failed - 1 config error = 1; attempted = 2 complete + 1 = 3
    assert d["error_rate"] == round(1 / 3, 3)
    # (0.7 test_generation + 0.5 unnamed bucket) / 2 -> 60
    assert d["avg_quality_score"] == 60


@pytest.mark.anyio
async def test_dashboard_project_filter_also_scopes_the_job_counts(db_env):
    from core.telemetry import Telemetry
    await _seed_dashboard(db_env)
    d = await Telemetry().get_dashboard(days=7, project_id="2")
    # project 2: telemetry has 2 events; jobs d (complete) and e (running)
    assert d["total_events"] == 2
    assert d["total_jobs"] == 1 and d["total_failed"] == 0
    assert d["by_feature"] == {"impact_analysis": {"count": 2, "cost_usd": 0.05, "avg_quality": None}}


@pytest.mark.anyio
async def test_dashboard_window_queries_use_an_index_not_a_full_scan(db_env):
    con = sqlite3.connect(db_env)
    plans = {
        "telemetry": " ".join(r[3] for r in con.execute(
            "EXPLAIN QUERY PLAN SELECT SUM(cost_usd) FROM telemetry_events WHERE created_at > ?", (0,))),
        "jobs": " ".join(r[3] for r in con.execute(
            "EXPLAIN QUERY PLAN SELECT job_type, COUNT(*) FROM job_history WHERE created_at > ? GROUP BY job_type", (0,))),
        "runs": " ".join(r[3] for r in con.execute(
            "EXPLAIN QUERY PLAN SELECT * FROM test_execution_records t JOIN execution_runs r ON r.run_id = t.run_id "
            "WHERE r.suite_run_id = ?", ("x",))),
    }
    con.close()
    assert "idx_te_created" in plans["telemetry"], plans["telemetry"]
    assert "idx_jh_created" in plans["jobs"], plans["jobs"]
    assert "idx_ter_run" in plans["runs"], plans["runs"]


# ── PromptStore ───────────────────────────────────────────────────────────────

@pytest.mark.anyio
async def test_activating_an_unknown_version_leaves_the_active_one_alone(db_env):
    from core.prompt_store import PromptStore
    ps = PromptStore()
    v1 = ps.create_version("p1", "first template")
    assert ps.activate("p1", v1) is True
    assert ps.activate("p1", "does-not-exist") is False
    # previously the "deactivate everything" UPDATE was committed before the miss,
    # leaving the prompt with no active version at all
    assert ps.get_prompt("p1") == "first template"
    assert [v["is_active"] for v in ps.list_versions("p1")] == [1]
    # an id that exists, but under a different prompt name, must not activate either
    other = ps.create_version("p2", "other")
    assert ps.activate("p1", other) is False
    assert ps.get_prompt("p1") == "first template"


@pytest.mark.anyio
async def test_version_labels_are_unique_under_concurrent_saves(db_env):
    from core.prompt_store import PromptStore
    ps = PromptStore()
    await asyncio.gather(*[asyncio.to_thread(ps.create_version, "p-race", f"t{i}") for i in range(8)])
    labels = sorted(v["version"] for v in ps.list_versions("p-race"))
    assert labels == sorted(f"v{i}" for i in range(1, 9))


@pytest.mark.anyio
async def test_create_version_raises_instead_of_reporting_a_save_that_did_not_happen(db_env, monkeypatch):
    from core.prompt_store import store as _store
    ps = _store.PromptStore()

    class _Boom:
        def __enter__(self):
            raise sqlite3.OperationalError("database is locked")

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(_store, "_db", lambda: _Boom())
    with pytest.raises(_store.PromptStoreError):
        ps.create_version("p3", "template")


@pytest.mark.anyio
async def test_seeding_is_idempotent(db_env):
    from core.prompt_store import store as _store
    first = _store.seed_default_prompts()
    second = _store.seed_default_prompts()
    assert first == len(_store._FALLBACKS) and second == 0
    ps = _store.PromptStore()
    for name in _store._FALLBACKS:
        versions = ps.list_versions(name)
        assert len(versions) == 1 and versions[0]["is_active"] == 1


# ── EvaluationEngine ──────────────────────────────────────────────────────────

def test_unknown_job_type_is_not_scored():
    from core.evaluation import EvaluationEngine
    r = EvaluationEngine().evaluate("video_analysis", {"anything": 1})
    assert r.overall is None and r.scored is False and r.method == "not_evaluated"


def test_failing_evaluator_is_not_scored_and_does_not_leak_the_exception(monkeypatch):
    from core.evaluation import EvaluationEngine
    from core.evaluation import engine as _engine

    def _boom(output, reference):
        raise ValueError("secret internal detail")

    monkeypatch.setitem(_engine._EVALUATORS, "test_generation", _boom)
    r = EvaluationEngine().evaluate("test_generation", {})
    assert r.overall is None and r.method == "failed"
    assert "secret internal detail" not in " ".join(r.notes)


def test_real_evaluators_still_score():
    from core.evaluation import EvaluationEngine
    out = {"test_cases": [{"tc_name": "x", "test_type": "Positive", "test_data": "PO-12345",
                           "steps": [{"action": "Navigator > Procurement"}] * 6}]}
    r = EvaluationEngine().evaluate("test_generation", out)
    assert r.scored and 0.0 < r.overall <= 1.0 and r.method == "rule_based"


def test_unscored_result_never_reaches_kb_confidence_or_telemetry(monkeypatch):
    from core.evaluation import EvaluationEngine
    import core.knowledge_base as _kb

    class _KB:
        def update_confidence(self, *a, **k):
            raise AssertionError("an unscored result must not touch KB confidence")

    monkeypatch.setattr(_kb, "KnowledgeBase", _KB)
    eng = EvaluationEngine()
    eng.update_kb_confidence("kb-1", eng.evaluate("fdd", {"x": 1}))


def test_score_kb_mesh_capability_reports_unscored_output_as_an_error():
    from agent.mesh.protocol import AgentCapability, AgentMessage
    from agent.mesh.quality_mesh_agent import QualityMeshAgent
    reply = QualityMeshAgent().handle(AgentMessage(
        capability=AgentCapability.SCORE_KB, payload={"kb_id": "kb-9", "job_type": "fdd", "output": {}}))
    assert reply.status == "error" and "unchanged" in reply.error


# ── AgentMemory ───────────────────────────────────────────────────────────────

def test_two_memories_in_one_process_do_not_share_state(tmp_path):
    from agent.memory import AgentMemory
    a = AgentMemory(memory_dir=str(tmp_path / "a"))
    a.add_best_practice("practice that belongs to instance a only", "general")
    a.add_fact("a fact only instance a knows", "test", "Finance")
    b = AgentMemory(memory_dir=str(tmp_path / "b"))
    assert not any("instance a only" in p["practice"] for p in b.get_best_practices())
    assert b.get_knowledge_summary()["facts_count"] == 0


def test_loading_an_old_state_file_does_not_alias_the_module_defaults(tmp_path):
    from agent import memory as _memory
    d = tmp_path / "old"
    (d / "projects" / "1").mkdir(parents=True)     # SEC-070: per-project namespace dir
    (d / "projects" / "1" / "agent_state.json").write_text(json.dumps({"oracle_knowledge": {"facts": []}}))  # keys missing
    m = _memory.AgentMemory(memory_dir=str(d), scope="1")
    m.log_improvement("t", "a", "r")
    m.store_config_workbook("wb.xlsx", "Finance", {"k": 1})
    assert _memory._DEFAULT_STATE["improvement_history"] == []
    assert _memory._DEFAULT_STATE["config_workbooks"] == []


def test_quality_trend_is_correct_for_an_odd_number_of_scores(tmp_path):
    from agent.memory import AgentMemory
    m = AgentMemory(memory_dir=str(tmp_path))
    for i in range(5):                                   # five identical scores: nothing changed
        m._state["quality_scores"][f"job{i}"] = {"overall": 70, "timestamp": f"2026-01-0{i + 1}T00:00:00Z"}
    t = m.get_quality_trend()
    assert t["trend"] == "stable" and t["delta"] == 0     # used to read "declining" (older_avg 105)


def test_save_is_atomic_and_leaves_no_temp_files(tmp_path):
    from agent.memory import AgentMemory
    m = AgentMemory(memory_dir=str(tmp_path))
    ns = m.path.parent                                   # SEC-070: namespace directory
    for i in range(5):
        m.add_fact(f"fact number {i}", "t")
    assert sorted(p.name for p in ns.iterdir()) == ["agent_state.json"]
    assert json.loads((ns / "agent_state.json").read_text())["agent_stats"]["kb_entries_added"] == 5


def test_a_failed_write_keeps_the_previous_state_file(tmp_path, monkeypatch):
    from agent import memory as _memory
    m = _memory.AgentMemory(memory_dir=str(tmp_path))
    ns = m.path.parent                                   # SEC-070: namespace directory
    m.add_fact("kept fact", "t")
    monkeypatch.setattr(_memory.json, "dump", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        m.add_fact("lost fact", "t")
    monkeypatch.undo()
    saved = json.loads((ns / "agent_state.json").read_text())
    assert [f["fact"] for f in saved["oracle_knowledge"]["facts"]] == ["kept fact"]
    assert [p.name for p in ns.iterdir()] == ["agent_state.json"]      # temp file cleaned up


def test_an_unreadable_state_file_is_kept_not_overwritten(tmp_path):
    from agent.memory import AgentMemory
    ns = tmp_path / "global"                             # SEC-070: namespace directory
    ns.mkdir()
    (ns / "agent_state.json").write_text("{ this is not json")
    AgentMemory(memory_dir=str(tmp_path))
    names = sorted(p.name for p in ns.iterdir())
    assert "agent_state.json" in names
    aside = [n for n in names if n.startswith("agent_state.corrupt-")]
    assert len(aside) == 1
    assert (ns / aside[0]).read_text() == "{ this is not json"


def test_unbounded_collections_are_capped_on_save(tmp_path, monkeypatch):
    from agent import memory as _memory
    monkeypatch.setattr(_memory, "_MAX_IMPROVEMENTS", 5)
    monkeypatch.setattr(_memory, "_MAX_QUALITY_SCORES", 3)
    m = _memory.AgentMemory(memory_dir=str(tmp_path))
    for i in range(9):
        m.log_improvement("t", f"action {i}", "r")
        m.record_quality_score(f"job{i}", {"overall": 50 + i}, "Finance")
    assert [h["action"] for h in m.get_improvement_history(100)] == [f"action {i}" for i in range(4, 9)]
    assert len(m._state["quality_scores"]) == 3


# ── agent mesh ────────────────────────────────────────────────────────────────

def _mesh_with(*agents):
    from agent.mesh.mesh import AgentMesh
    mesh = AgentMesh()
    for a in agents:
        mesh.register(a)
    return mesh


def _echo_agent(name, cap, reply_value="ok"):
    from agent.mesh.base_agent import MeshAgent

    class _A(MeshAgent):
        NAME = name
        CAPABILITIES = [cap]

        def handle(self, message):
            return message.reply(result=reply_value)

    return _A()


def test_mesh_unknown_target_agent_is_an_error_not_a_silent_reroute():
    from agent.mesh.protocol import AgentCapability, AgentMessage
    mesh = _mesh_with(_echo_agent("real_agent", AgentCapability.HEALTH_CHECK))
    reply = mesh.dispatch(AgentMessage(capability=AgentCapability.HEALTH_CHECK, payload={}, to_agent="typo_agent"))
    assert reply.status == "error" and "typo_agent" in reply.error


def test_mesh_targeted_agent_must_offer_the_capability():
    from agent.mesh.protocol import AgentCapability, AgentMessage
    mesh = _mesh_with(_echo_agent("a1", AgentCapability.HEALTH_CHECK), _echo_agent("a2", AgentCapability.SCORE_KB))
    reply = mesh.dispatch(AgentMessage(capability=AgentCapability.SCORE_KB, payload={}, to_agent="a1"))
    assert reply.status == "error" and "does not offer" in reply.error
    ok = mesh.dispatch(AgentMessage(capability=AgentCapability.SCORE_KB, payload={}, to_agent="a2"))
    assert ok.status == "done" and ok.result == "ok"
    # no to_agent: capability routing is unchanged
    ok2 = mesh.dispatch(AgentMessage(capability=AgentCapability.HEALTH_CHECK, payload={}))
    assert ok2.status == "done"


def test_mesh_dispatch_cycle_is_cut_off_instead_of_recursing_forever():
    from agent.mesh.base_agent import MeshAgent
    from agent.mesh.protocol import AgentCapability, AgentMessage

    class _Loop(MeshAgent):
        NAME = "loop_agent"
        CAPABILITIES = [AgentCapability.PLAN_GOAL]
        calls = 0

        def handle(self, message):
            type(self).calls += 1
            inner = self.send(AgentCapability.PLAN_GOAL, {})
            return message.reply(result={"inner_error": inner.error})

    mesh = _mesh_with(_Loop())
    reply = mesh.dispatch(AgentMessage(capability=AgentCapability.PLAN_GOAL, payload={}))
    from agent.mesh.mesh import MAX_DISPATCH_DEPTH
    assert _Loop.calls == MAX_DISPATCH_DEPTH
    assert reply.status == "done"


def test_mesh_agent_returning_nothing_becomes_an_error_reply():
    from agent.mesh.base_agent import MeshAgent
    from agent.mesh.protocol import AgentCapability, AgentMessage

    class _Silent(MeshAgent):
        NAME = "silent"
        CAPABILITIES = [AgentCapability.ENRICH_KB]

        def handle(self, message):
            return None

    reply = _mesh_with(_Silent()).dispatch(AgentMessage(capability=AgentCapability.ENRICH_KB, payload={}))
    assert reply.status == "error" and "no reply" in reply.error


# ── tool loops, orchestrator, validator ───────────────────────────────────────

class _FakeParent:
    """Stands in for OracleAgent in SubAgentBase tests: scripted LLM + tool executor."""

    def __init__(self, provider, responses, tool_results=None):
        self.provider = provider
        self.model = "fake-model"
        self.memory = SimpleNamespace(record_run=lambda **k: None, log_improvement=lambda **k: None)
        self._responses = list(responses)
        self._tool_results = dict(tool_results or {})
        self.executed = []
        create = lambda **kwargs: self._responses.pop(0)  # noqa: E731
        self._ai_client = SimpleNamespace(
            messages=SimpleNamespace(create=create),
            chat=SimpleNamespace(completions=SimpleNamespace(create=create)),
        )
        parent = self

        class _Exec:
            async def execute(self, name, inp):
                parent.executed.append((name, inp))
                return parent._tool_results.get(name, json.dumps({"ok": True}))

        self._tool_executor = _Exec()


def _anthropic_response(stop_reason, text="", tool_uses=()):
    content = [SimpleNamespace(type="text", text=text)] if text else []
    content += [SimpleNamespace(type="tool_use", name=n, input=i, id=f"tu-{n}") for n, i in tool_uses]
    return SimpleNamespace(stop_reason=stop_reason, content=content)


def _openai_response(finish_reason, content="", tool_calls=()):
    calls = [SimpleNamespace(id=f"tc-{n}", function=SimpleNamespace(name=n, arguments=a)) for n, a in tool_calls]
    msg = SimpleNamespace(content=content, tool_calls=calls or None)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason=finish_reason)])


@pytest.mark.anyio
async def test_truncated_anthropic_reply_is_reported_as_incomplete_with_its_text():
    from agent.sub_agents import MonitoringAgent
    parent = _FakeParent("anthropic", [_anthropic_response("max_tokens", text="partial answer")])
    result = await MonitoringAgent(parent).run("task")
    assert result["status"] == "incomplete" and result["stop_reason"] == "max_tokens"
    assert result["result"] == "partial answer"          # was "max_iterations" with the text dropped


@pytest.mark.anyio
async def test_truncated_openai_reply_is_incomplete_and_its_tool_calls_are_not_executed():
    from agent.sub_agents import MonitoringAgent
    parent = _FakeParent("groq", [_openai_response("length", "cut off", [("get_portal_health", '{"limi')])])
    result = await MonitoringAgent(parent).run("task")
    assert result["status"] == "incomplete" and parent.executed == []


@pytest.mark.anyio
async def test_openai_tool_call_with_invalid_json_arguments_is_not_run_with_empty_arguments():
    from agent.sub_agents import MonitoringAgent
    parent = _FakeParent("groq", [
        _openai_response("tool_calls", "", [("get_all_activity", "{not json")]),
        _openai_response("stop", "done"),
    ])
    result = await MonitoringAgent(parent).run("task")
    assert result["status"] == "complete" and result["tool_calls_made"] == 1
    assert parent.executed == []                         # the tool never ran with {}


@pytest.mark.anyio
async def test_iteration_cap_is_honoured():
    from agent.sub_agents import MonitoringAgent
    loop = [_anthropic_response("tool_use", tool_uses=[("get_portal_health", {})]) for _ in range(40)]
    parent = _FakeParent("anthropic", loop)
    agent = MonitoringAgent(parent)
    agent.MAX_TOOL_ITERATIONS = 4
    result = await agent.run("task")
    assert result["status"] == "max_iterations" and result["iterations"] == 4
    assert len(parent.executed) == 4


def test_tool_result_failed_matches_exactly_the_executor_failure_shapes():
    from agent.sub_agents import tool_result_failed
    assert tool_result_failed("t", json.dumps({"error": "boom", "tool": "t"}))
    assert tool_result_failed("t", json.dumps({"error": "Unknown tool: t"}))
    assert not tool_result_failed("t", json.dumps({"portal": {"error": "x"}, "agent": {}}))
    assert not tool_result_failed("t", json.dumps({"error": "partial", "rows": [1, 2]}))
    assert not tool_result_failed("t", "not json at all")


@pytest.mark.anyio
async def test_validator_does_not_credit_a_tool_that_only_failed():
    from agent.orchestrator_agent import OrchestratorAgent
    from agent.validator_agent import ValidatorAgent
    failing = json.dumps({"error": "portal unreachable", "tool": "get_portal_health"})
    parent = _FakeParent(
        "anthropic",
        [_anthropic_response("tool_use", tool_uses=[("get_portal_health", {}), ("get_all_activity", {}),
                                                    ("analyze_job_quality", {}), ("add_to_knowledge_base", {}),
                                                    ("generate_insights_report", {})]),
         _anthropic_response("end_turn", text="x" * 300)],
        tool_results={"get_portal_health": failing},
    )
    orch = OrchestratorAgent(parent)
    result = await orch.run_with_replan("goal", ValidatorAgent(parent))
    val = result["validation"]
    assert val["checks"]["health_check_done"] is False       # the call errored
    assert val["checks"]["activity_fetched"] is True
    assert any("get_portal_health" in w and "failed" in w for w in val["warnings"])
    assert [e["ok"] for e in result["execution_log"] if e["tool"] == "get_portal_health"] == [False]


@pytest.mark.anyio
async def test_orchestrator_state_does_not_leak_between_goals():
    from agent.orchestrator_agent import OrchestratorAgent
    from agent.validator_agent import ValidatorAgent
    parent = _FakeParent("anthropic", [
        _anthropic_response("tool_use", tool_uses=[("get_portal_health", {})]),
        _anthropic_response("end_turn", text="short"),
        _anthropic_response("end_turn", text="short"),
        _anthropic_response("end_turn", text="short"),
        _anthropic_response("end_turn", text="short"),
        _anthropic_response("end_turn", text="short"),
    ])
    orch = OrchestratorAgent(parent)
    first = await orch.run_with_replan("goal one", ValidatorAgent(parent))
    assert any(e["tool"] == "get_portal_health" for e in first["execution_log"])
    second = await orch.run_with_replan("goal two", ValidatorAgent(parent))
    assert not any(e["tool"] == "get_portal_health" for e in second["execution_log"])


@pytest.mark.anyio
async def test_run_once_records_the_run_exactly_once(tmp_path, monkeypatch):
    from agent import agent as _agent

    class _Portal:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(_agent, "PortalClient", _Portal)
    monkeypatch.setattr(_agent, "KnowledgeIngester", lambda *a, **k: object())
    monkeypatch.setattr(_agent, "ToolExecutor", lambda *a, **k: object())
    monkeypatch.setattr(_agent.anthropic, "Anthropic", lambda **k: object())
    a = _agent.OracleAgent("http://x", "e", "p", "key", memory_dir=str(tmp_path))

    async def _loop():
        return {"status": "complete", "jobs_analysed": 3, "urls_ingested": 2}

    monkeypatch.setattr(a, "_run_tool_loop_anthropic", _loop)
    await a.run_once()
    stats = a.memory.get_stats()
    assert (stats["runs_total"], stats["jobs_analysed"], stats["urls_ingested"]) == (1, 3, 2)


# ── Postgres IDENTITY shim (pure translation + a fake asyncpg connection) ─────

def test_placeholders_inside_string_literals_are_left_alone():
    from core.repository import _translate_placeholders
    assert _translate_placeholders("SELECT * FROM t WHERE a=? AND note LIKE '%why?%' AND b=?") == \
        "SELECT * FROM t WHERE a=$1 AND note LIKE '%why?%' AND b=$2"
    assert _translate_placeholders("SELECT 'it''s ?' , ?") == "SELECT 'it''s ?' , $1"


def test_insert_or_ignore_is_translated_and_insert_or_replace_is_refused():
    from core.repository import _translate_insert_or
    assert _translate_insert_or("INSERT OR IGNORE INTO t (a) VALUES (?)") == \
        "INSERT INTO t (a) VALUES (?) ON CONFLICT DO NOTHING"
    assert _translate_insert_or("INSERT INTO t (a) VALUES (?)") == "INSERT INTO t (a) VALUES (?)"
    with pytest.raises(NotImplementedError):
        _translate_insert_or("INSERT OR REPLACE INTO t (a) VALUES (?)")


def test_returns_rows_detection():
    from core.repository import _returns_rows
    assert _returns_rows("SELECT 1")
    assert _returns_rows("  with x as (select 1) select * from x")
    assert _returns_rows("UPDATE t SET a=1 RETURNING *")
    assert not _returns_rows("UPDATE t SET note='returning customer' WHERE id=1")
    assert not _returns_rows("DELETE FROM t WHERE id=1")


class _FakePGRecord(dict):
    pass


class _FakeAsyncpgConn:
    def __init__(self):
        self.calls = []

    async def fetchrow(self, sql, *params):
        self.calls.append(("fetchrow", sql, params))
        return _FakePGRecord(id=41)

    async def fetch(self, sql, *params):
        self.calls.append(("fetch", sql, params))
        return [_FakePGRecord(id=1), _FakePGRecord(id=2)]

    async def execute(self, sql, *params):
        self.calls.append(("execute", sql, params))
        return "UPDATE 3"


@pytest.mark.anyio
async def test_pg_shim_routes_each_statement_shape_to_the_right_asyncpg_call():
    from core.repository import _PGConn
    fake = _FakeAsyncpgConn()
    conn = _PGConn(fake)

    cur = await conn.execute("INSERT INTO organizations (name, created_at) VALUES (?,?)", ("n", 1.0))
    assert cur.lastrowid == 41 and cur.rowcount == 1
    assert fake.calls[-1][:2] == ("fetchrow", "INSERT INTO organizations (name, created_at) VALUES ($1,$2) RETURNING id")

    cur = await conn.execute("INSERT OR IGNORE INTO organizations (name, created_at) VALUES (?,?)", ("n", 1.0))
    assert fake.calls[-1][1] == ("INSERT INTO organizations (name, created_at) VALUES ($1,$2) "
                                 "ON CONFLICT DO NOTHING RETURNING id")

    async with conn.execute("WITH x AS (SELECT id FROM users WHERE id > ?) SELECT * FROM x", (0,)) as cur:
        assert [r["id"] for r in await cur.fetchall()] == [1, 2]
    assert fake.calls[-1][0] == "fetch"

    cur = await conn.execute("UPDATE users SET role=? WHERE id=? RETURNING id", ("admin", 1))
    assert (await cur.fetchone())["id"] == 1 and cur.rowcount == 2

    cur = await conn.execute("UPDATE users SET role=? WHERE id=?", ("admin", 1))
    assert cur.rowcount == 3 and fake.calls[-1][0] == "execute"

    assert await conn.rollback() is None      # callers' error paths call rollback() like aiosqlite's


def test_pg_dsn_percent_encodes_credentials(monkeypatch):
    from core.repository import PostgresConnectionProvider
    monkeypatch.setenv("POSTGRES_USER", "svc@corp")
    monkeypatch.setenv("POSTGRES_PASSWORD", "p@ss/w:rd#1%")
    monkeypatch.setenv("POSTGRES_HOST", "db.internal")
    monkeypatch.setenv("POSTGRES_PORT", "5433")
    monkeypatch.setenv("POSTGRES_DB", "portal")
    dsn = PostgresConnectionProvider()._dsn()
    assert dsn == "postgresql://svc%40corp:p%40ss%2Fw%3Ard%231%25@db.internal:5433/portal"
    from urllib.parse import urlsplit, unquote
    parts = urlsplit(dsn)
    assert parts.hostname == "db.internal" and parts.port == 5433
    assert unquote(parts.password) == "p@ss/w:rd#1%"


@pytest.mark.anyio
async def test_pg_connect_uses_a_bounded_timeout(monkeypatch):
    seen = {}

    async def _connect(dsn=None, **kwargs):
        seen.update(kwargs, dsn=dsn)

        class _Raw:
            async def close(self):
                seen["closed"] = True

        return _Raw()

    monkeypatch.setitem(sys.modules, "asyncpg", types.SimpleNamespace(connect=_connect))
    monkeypatch.setenv("POSTGRES_PASSWORD", "mock-connection-only")
    monkeypatch.delenv("POSTGRES_CONNECT_TIMEOUT", raising=False)
    from core.repository import PostgresConnectionProvider
    async with PostgresConnectionProvider().connection():
        pass
    assert seen["timeout"] == 10.0 and seen["closed"] is True
    monkeypatch.setenv("POSTGRES_CONNECT_TIMEOUT", "2.5")
    async with PostgresConnectionProvider().connection():
        pass
    assert seen["timeout"] == 2.5


# ── workflow engine ───────────────────────────────────────────────────────────

async def _ok(ctx):
    return {"status": "ok"}


async def _boom(ctx):
    raise RuntimeError("secret detail: /srv/app/data/portal.db password=hunter2")


@pytest.mark.anyio
async def test_a_workflow_made_only_of_placeholder_steps_is_not_reported_complete():
    from orchestration.workflow_engine import WorkflowEngine
    from orchestration.workflow_loader import load_workflow
    result = await WorkflowEngine().run(load_workflow("agent_cycle"), {})
    assert result["status"] == "not_implemented"
    assert set(result["not_implemented_steps"]) == {"monitoring", "quality", "knowledge", "report"}


@pytest.mark.anyio
async def test_real_steps_next_to_placeholders_make_the_workflow_partial():
    from orchestration.workflow_engine import TaskNode, Workflow, WorkflowEngine
    from orchestration.workflow_loader import _noop
    result = await WorkflowEngine().run(Workflow("w", [TaskNode("real", _ok), TaskNode("stub", _noop)]), {})
    assert result["status"] == "partial" and result["not_implemented_steps"] == ["stub"]
    done = await WorkflowEngine().run(Workflow("w", [TaskNode("real", _ok)]), {})
    assert done["status"] == "complete" and "not_implemented_steps" not in done


@pytest.mark.anyio
async def test_a_failing_parallel_task_fails_or_degrades_the_workflow():
    from orchestration.workflow_engine import ParallelNode, TaskNode, Workflow, WorkflowEngine
    hard = Workflow("w", [ParallelNode("p", [TaskNode("fine", _ok), TaskNode("bad", _boom)]), TaskNode("after", _ok)])
    result = await WorkflowEngine().run(hard, {})
    assert result["status"] == "failed" and "after" not in result["steps"]    # was "complete"
    soft = Workflow("w", [ParallelNode("p", [TaskNode("fine", _ok), TaskNode("bad", _boom, on_error="skip")]),
                          TaskNode("after", _ok)])
    result = await WorkflowEngine().run(soft, {})
    assert result["status"] == "partial" and "after" in result["steps"]


@pytest.mark.anyio
async def test_exception_text_never_reaches_the_workflow_result():
    from orchestration.workflow_engine import ParallelNode, TaskNode, Workflow, WorkflowEngine
    wf = Workflow("w", [TaskNode("single", _boom, on_error="skip"),
                        ParallelNode("p", [TaskNode("par", _boom, on_error="skip")])])
    result = await WorkflowEngine().run(wf, {})
    assert "hunter2" not in json.dumps(result) and "portal.db" not in json.dumps(result)
    assert result["steps"]["single"]["status"] == "error"


@pytest.mark.anyio
async def test_health_check_step_ignores_a_request_supplied_portal_url(monkeypatch):
    import httpx
    from orchestration import workflow_loader
    seen = []

    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, **kw):
            seen.append(url)
            return SimpleNamespace(status_code=200)

    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    monkeypatch.setenv("PORTAL_URL", "http://portal.internal:8000/")
    out = await workflow_loader._health_check({"portal_url": "http://169.254.169.254/latest/meta-data"})
    assert out == {"status": "ok", "http_status": 200}
    assert seen == ["http://portal.internal:8000/health"]


# ── log redaction ─────────────────────────────────────────────────────────────

def _record(msg, exc=None):
    import logging
    return logging.LogRecord("t", logging.ERROR, __file__, 1, msg, (), exc)


def test_json_log_formatter_redacts_keys_in_exception_text_and_auth_headers():
    from core.logging_config import _JsonFormatter
    try:
        raise RuntimeError("401 from provider: Authorization: Bearer abc.def.ghi key=sk-proj-AAAABBBBCCCC1234")
    except RuntimeError:
        exc_info = sys.exc_info()
    line = _JsonFormatter().format(_record("call failed for gsk_SECRETSECRET123", exc_info))
    for secret in ("abc.def.ghi", "sk-proj-AAAABBBBCCCC1234", "gsk_SECRETSECRET123"):
        assert secret not in line
    assert "[REDACTED]" in line


def test_development_log_format_is_redacted_too():
    from core.logging_config import _DEV_DATE, _DEV_FORMAT, _DevFormatter
    out = _DevFormatter(_DEV_FORMAT, datefmt=_DEV_DATE).format(
        _record("provider said: key sk-ant-api03-ABCDEF rejected; AIzaSyDUMMYKEY123 invalid"))
    assert "sk-ant-api03-ABCDEF" not in out and "AIzaSyDUMMYKEY123" not in out
    assert "provider said" in out        # the rest of the message is untouched


def test_email_in_a_free_text_log_line_is_masked_not_removed(caplog):
    # G2-16: an email landing in a free-text message (not a structured field) is
    # masked, not scrubbed outright — a log reader can still tell two different
    # accounts apart without the full address being recoverable from the log file.
    from core.logging_config import _JsonFormatter, _redact, _redact_text
    line = _JsonFormatter().format(_record("user j.smith@example.com failed login"))
    assert "j.smith@example.com" not in line
    assert "j***@example.com" in line
    assert "failed login" in line
    # dict values go through the same path as free-text messages
    assert _redact({"actor": "pat@example.com"})["actor"] == "p***@example.com"


def test_ssn_and_card_in_a_free_text_log_line_are_redacted(caplog):
    # G2-16 broadened (2026-11-23): same high-confidence-only shapes as
    # core/data_minimization.py (strict SSN, Luhn-valid card) — never phone
    # numbers/generic numeric ids, which collide with Oracle's own PO/item/
    # assignment-number formats.
    from core.logging_config import _JsonFormatter, _redact_text
    line = _JsonFormatter().format(
        _record("payment failed: card 4111-1111-1111-1111, SSN 123-45-6789"))
    assert "4111-1111-1111-1111" not in line
    assert "123-45-6789" not in line
    assert "[REDACTED_CARD]" in line
    assert "[REDACTED_SSN]" in line
    assert "payment failed" in line
    # An invalid (non-Luhn) card-shaped number is left alone — matches
    # core.data_minimization's deliberate high-confidence-only posture.
    assert _redact_text("order number 4111-1111-1111-1112") == "order number 4111-1111-1111-1112"
    # a key already treated as sensitive is unaffected by the email rule
    assert _redact_text("no email here") == "no email here"


# ── telemetry write failures are visible (once) ───────────────────────────────

def test_first_telemetry_write_failure_is_a_warning_and_repeats_are_debug(monkeypatch, tmp_path, caplog):
    import logging
    from core.telemetry import Telemetry
    from core.telemetry import client as _client
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "no_tables.db")      # telemetry_events does not exist
    _client._seen_write_failures.clear()
    with caplog.at_level(logging.DEBUG, logger="core.telemetry.client"):
        Telemetry().record_error("x", "boom")
        Telemetry().record_error("x", "boom")
    levels = [r.levelname for r in caplog.records if "Telemetry write failed" in r.getMessage()]
    assert levels == ["WARNING", "DEBUG"]


# ── start_server.sh watchdog ──────────────────────────────────────────────────

def _watchdog_dir(tmp_path, fake_python_body):
    """A throw-away install dir: the real script, an empty app.py, and a fake `python3`
    first on PATH (what `source .venv/bin/activate` does for the real venv)."""
    import shutil
    from pathlib import Path
    repo = Path(__file__).resolve().parent.parent
    d = tmp_path / "install"
    (d / ".venv" / "bin").mkdir(parents=True)
    shutil.copy(repo / "start_server.sh", d / "start_server.sh")
    (d / "app.py").write_text("")
    (d / ".venv" / "bin" / "activate").write_text('export PATH="$PWD/.venv/bin:$PATH"\n')
    fake = d / ".venv" / "bin" / "python3"
    fake.write_text('#!/bin/bash\nif [ "$1" = "-c" ]; then exit 0; fi\n' + fake_python_body)
    fake.chmod(0o755)
    return d


@pytest.mark.skipif(sys.platform == "win32", reason="bash watchdog")
def test_watchdog_backs_off_when_the_portal_dies_immediately(tmp_path):
    import re
    import subprocess
    d = _watchdog_dir(tmp_path, "exit 1\n")
    env = {"PATH": "/usr/bin:/bin", "WATCHDOG_MIN_BACKOFF": "1", "WATCHDOG_MAX_BACKOFF": "2",
           "WATCHDOG_HEALTHY_SECONDS": "60"}
    proc = subprocess.Popen(["bash", str(d / "start_server.sh")], cwd=str(d), env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(4.5)
    proc.terminate()
    out, _ = proc.communicate(timeout=10)
    delays = [int(x) for x in re.findall(r"Restarting in (\d+)s", out)]
    assert delays[:3] == [1, 2, 2], out            # was a flat 3 s forever
    assert "Starting portal" in out


@pytest.mark.skipif(sys.platform == "win32", reason="bash watchdog")
def test_stopping_the_watchdog_also_stops_the_portal_it_started(tmp_path):
    import os
    import subprocess
    d = _watchdog_dir(tmp_path, 'echo $$ > "$PWD/child.pid"\nexec sleep 60\n')
    env = {"PATH": "/usr/bin:/bin"}
    proc = subprocess.Popen(["bash", str(d / "start_server.sh")], cwd=str(d), env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    pid_file = d / "child.pid"
    for _ in range(50):
        if pid_file.exists() and pid_file.read_text().strip():
            break
        time.sleep(0.1)
    child_pid = int(pid_file.read_text().strip())
    os.kill(child_pid, 0)                                   # the "portal" is running
    proc.terminate()
    proc.communicate(timeout=10)
    assert proc.returncode == 0
    for _ in range(30):
        try:
            os.kill(child_pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        os.kill(child_pid, 9)
        pytest.fail("the portal process kept running after the watchdog was stopped")


# ── Redis warm-start must not override a newer JSON file ──────────────────────

class _FakeRedis:
    def __init__(self, state=None, raises=False):
        self.state, self.raises, self.pushed = state, raises, []

    def pull_state(self, namespace=None):          # SEC-070: namespaced
        if self.raises:
            raise ConnectionError("redis went away")
        return self.state

    def push_state(self, state, namespace=None):
        self.pushed.append(state)


def _redis_env(monkeypatch, fake):
    from agent import redis_memory as _rm
    monkeypatch.setattr(_rm, "redis_layer", fake)


def test_a_stale_redis_snapshot_does_not_replace_a_newer_json_file(tmp_path, monkeypatch):
    from agent.memory import AgentMemory
    _redis_env(monkeypatch, _FakeRedis())
    m = AgentMemory(memory_dir=str(tmp_path))
    m.add_fact("learned after the snapshot", "t")
    on_disk_stamp = json.loads(m.path.read_text())["_saved_at"]
    stale = {"oracle_knowledge": {"facts": []}, "_saved_at": on_disk_stamp - 3600, "_scope": "global"}
    _redis_env(monkeypatch, _FakeRedis(stale))
    again = AgentMemory(memory_dir=str(tmp_path))
    assert [f["fact"] for f in again._state["oracle_knowledge"]["facts"]] == ["learned after the snapshot"]


def test_a_newer_redis_snapshot_is_used_and_its_missing_keys_are_filled(tmp_path, monkeypatch):
    from agent.memory import AgentMemory
    _redis_env(monkeypatch, _FakeRedis())
    AgentMemory(memory_dir=str(tmp_path)).add_fact("older file fact", "t")
    newer = {"oracle_knowledge": {"facts": [{"fact": "from redis", "source": "r", "module": "general", "added_at": "x"}]},
             "_saved_at": time.time() + 3600, "_scope": "global"}   # SEC-070: snapshots are namespace-stamped
    _redis_env(monkeypatch, _FakeRedis(newer))
    m = AgentMemory(memory_dir=str(tmp_path))
    assert [f["fact"] for f in m._state["oracle_knowledge"]["facts"]] == ["from redis"]
    m.log_improvement("t", "a", "r")                # a key the snapshot did not have: used to be a KeyError
    assert m.get_improvement_history(5)[0]["action"] == "a"


def test_redis_failure_falls_back_to_the_json_file(tmp_path, monkeypatch):
    from agent.memory import AgentMemory
    _redis_env(monkeypatch, _FakeRedis())
    AgentMemory(memory_dir=str(tmp_path)).add_fact("file fact", "t")
    _redis_env(monkeypatch, _FakeRedis(raises=True))
    m = AgentMemory(memory_dir=str(tmp_path))
    assert [f["fact"] for f in m._state["oracle_knowledge"]["facts"]] == ["file fact"]


# ── organisation seeding race ─────────────────────────────────────────────────

@pytest.mark.anyio
async def test_ensure_organization_is_safe_when_several_processes_seed_at_once(db_env):
    ids = await asyncio.gather(*[_database.ensure_organization("Acme Corp  ") for _ in range(8)])
    assert len(set(ids)) == 1                      # one organisation, one id, no UNIQUE-constraint crash
    assert await _database.ensure_organization("Acme Corp") == ids[0]
    other = await _database.ensure_organization("Other Org")
    assert other != ids[0]


# ── prompts that no code reads ────────────────────────────────────────────────

@pytest.mark.anyio
async def test_list_prompts_says_which_prompts_no_code_reads(db_env):
    from core.prompt_store import store as _store
    _store.seed_default_prompts()
    rows = {r["name"]: r for r in _store.PromptStore().list_prompts()}
    assert set(rows) == set(_store._FALLBACKS)
    assert rows["e2e_scenario_system"]["in_use"] is True
    assert rows["test_generation_system"]["in_use"] is False


def test_the_in_use_registry_matches_the_call_sites():
    """If someone wires another prompt into get_prompt() (or removes the e2e one) this
    fails until core.prompt_store.store._PROMPTS_READ_BY_CODE is updated to match."""
    from pathlib import Path
    from core.prompt_store import store as _store
    root = Path(__file__).resolve().parent.parent
    sources = [p for d in ("core", "agent", "app.py", "plugins", "generators", "validation", "orchestration")
               for p in ([root / d] if (root / d).is_file() else (root / d).rglob("*.py"))
               if "prompt_store" not in p.parts]
    text = "\n".join(p.read_text(errors="ignore") for p in sources)
    read_by_code = {name for name in _store._FALLBACKS if f'"{name}"' in text or f"'{name}'" in text}
    assert read_by_code == set(_store._PROMPTS_READ_BY_CODE)
