"""
FSCR session loop (core/fscr/session.py) and the provider-neutral turn format
(core/config_platform/tool_llm.py).

The model is a scripted MOCK that plays a session turn by turn; the tool
boundary, the persistence and the outcome rules are real. The FSCR tree is
a small fake in tmp_path; no FSCR script runs.
"""
import json

import pytest

import core.database as _database
import core.settings as _settings
from core.config_platform import store, tool_llm
from core.fscr import session as fs

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "s.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    root = tmp_path / "fscr"
    for rel, text in {
        "AGENTS.md": "agents",
        "router/implementation-router/SKILL.md": '---\nskill_id: "router.implementation-router"\n---\nUse core.data-loader\n',
        "core/data-loader/SKILL.md": '---\nskill_id: "core.data-loader"\n---\n',
        "core/data-loader/scripts/upload_and_initiate.py": "",
        "pillars/erp/payables/SKILL.md": '---\nskill_id: "erp.payables"\n---\n',
    }.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    monkeypatch.setenv("FSCR_ROOT", str(root))
    monkeypatch.setenv("FSCR_TOKEN_ROOT", str(tmp_path / "tokens"))
    await _database.init_db()
    yield


def _script(*turns):
    """MOCK model: returns the given tool calls in order, one per turn."""
    turns = list(turns)
    seen = []

    def llm(system, tools, messages, state):
        seen.append(messages[-1])
        name, args = turns.pop(0)
        return {"stop_reason": "tool_use", "provider": "mock", "model": "mock",
                "content": [{"type": "tool_use", "id": f"t{len(seen)}", "name": name, "input": args}]}
    llm.seen = seen
    return llm


def _run(llm, write_allowed=True, pending=None):
    return fs.run_session(1, 3, "prepare_change", {"request": "x"}, 1, write_allowed=write_allowed,
                          on_side_effect=(pending.append if pending is not None else None), llm=llm)


async def test_routed_side_effect_ends_as_approval_pending_even_if_model_says_completed():
    pending = []
    llm = _script(("read_file", {"path": "router/implementation-router/SKILL.md"}),
                  ("read_file", {"path": "core/data-loader/SKILL.md"}),
                  ("run_script", {"script": "core/data-loader/scripts/upload_and_initiate.py",
                                  "args": ["--approve-upload"]}),
                  ("finish", {"status": "COMPLETED", "summary": "done"}))
    out = _run(llm, pending=pending)
    assert out["status"] == "APPROVAL_PENDING"
    assert out["pending_command"]["operation"] == "DATA_LOAD" and len(pending) == 1
    kinds = [e["kind"] for e in store.list_session_events(1, out["session_id"])]
    assert "side_effect_blocked" in kinds and kinds[-1] == "session_finished"


async def test_refusals_are_returned_to_the_model_and_logged():
    llm = _script(("read_file", {"path": "pillars/erp/payables/SKILL.md"}),
                  ("finish", {"status": "BLOCKED", "summary": "router first"}))
    out = _run(llm)
    assert out["status"] == "BLOCKED"
    refused = llm.seen[1]["content"][0]
    assert refused["is_error"] and "REFUSED by QAVA" in refused["content"]
    assert any(e["kind"] == "tool_refused" for e in store.list_session_events(1, out["session_id"]))


async def test_model_unavailable_is_reported_and_nothing_runs():
    def down(*a):
        raise tool_llm.NoToolProvider("none")
    out = _run(down)
    assert out["status"] == "LLM_UNAVAILABLE" and out["pending_command"] is None


async def test_text_only_end_without_finish_is_failed():
    out = _run(lambda *a: {"stop_reason": "end_turn", "content": [{"type": "text", "text": "I created it."}]})
    assert out["status"] == "FAILED"


async def test_openai_conversion_keeps_tool_round_trips():  # async: pytest 9 rejects a sync test that uses the async autouse fixture
    msgs = [{"role": "user", "content": [{"type": "text", "text": "go"}]},
            {"role": "assistant", "content": [{"type": "text", "text": "reading"},
                                              {"type": "tool_use", "id": "c1", "name": "read_file", "input": {"path": "a"}}]},
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": "body",
                                          "is_error": True}]}]
    out = tool_llm._to_openai("sys", msgs)
    assert out[0] == {"role": "system", "content": "sys"}
    assert out[2]["tool_calls"][0]["function"] == {"name": "read_file", "arguments": json.dumps({"path": "a"})}
    assert out[3] == {"role": "tool", "tool_call_id": "c1", "content": "ERROR: body"}
