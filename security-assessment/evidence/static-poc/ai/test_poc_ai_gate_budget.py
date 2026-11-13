"""
AI-02 PoC: LLM-reaching POST routes outside the cost/rate gate, and the
matrix test that should catch them cannot see calls made by reference.
AI-03 PoC: tool-calling agents (tool_llm.chat_turn) bypass the per-call
daily-budget check that call_ai enforces.

No app import (the gate regex list is read from app.py's AST), no provider,
no network.
"""
import ast
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]  # repo root (path redacted)


def _gate_patterns():
    tree = ast.parse((REPO / "app.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "_LLM_ROUTE_PATTERNS" for t in node.targets):
            gen = node.value.generators[0].iter  # the tuple of raw strings
            return [re.compile(e.value) for e in gen.elts if isinstance(e, ast.Constant)]
    raise AssertionError("gate list not found")


def _gated(path):
    return any(p.search(path) for p in _gate_patterns())


def test_llm_routes_outside_gate():
    ungated = [
        "/api/studio/projects/7/discovery/run",                          # extract_processes_ai -> chat_turn
        "/api/config-platform/projects/7/snapshots",                     # FSCR agent session (run_session)
        "/api/config-platform/projects/7/change-requests/3/prepare",     # FSCR agent session (run_session)
        "/api/config-platform/projects/7/connections/2/preflight",       # FSCR agent session (run_session)
    ]
    for p in ungated:
        assert not _gated(p), p
    # sanity: a gated one
    assert _gated("/api/config-platform/projects/7/assistant/chat")


def test_discovery_ai_mode_reaches_model(monkeypatch):
    from core.automation_studio import discovery
    import core.config_platform.tool_llm as tl
    calls = []

    def fake_chat_turn(system, tools, messages, state=None, max_tokens=8000):
        calls.append(sum(len(b["text"]) for m in messages for b in m["content"]))
        return {"stop_reason": "tool_use", "content": [
            {"type": "tool_use", "id": "t1", "name": "report_processes", "input": {"processes": []}}]}

    monkeypatch.setattr(tl, "chat_turn", fake_chat_turn)
    # 20 sources x 60,000 chars: no cap on len(body.source_ids) in run_discovery
    sources = [{"id": i, "title": f"doc{i}", "text": "Raise a purchase requisition. " * 2100} for i in range(20)]
    discovery.extract_processes_ai(sources)
    assert calls and calls[0] >= 20 * 60000  # >1.2 MB of prompt in one model call, no gate


def test_matrix_static_walker_misses_by_reference_calls():
    """tests/test_api_authz_matrix.py::_reach only follows ast.Call nodes; the
    discovery route passes discovery.extract_processes_ai to asyncio.to_thread
    and the config routes pass fe.snapshot_departments / _prepare_from_state to
    bg.add_task - neither is a Call of an LLM_MARKERS name."""
    src = (REPO / "core/automation_studio/routes.py").read_text()
    assert "asyncio.to_thread(discovery.extract_processes_ai, sources)" in src
    src2 = (REPO / "core/config_platform/routes.py").read_text()
    assert "bg.add_task(_bg, fe.snapshot_departments" in src2
    assert "bg.add_task(_bg, _prepare_from_state" in src2


def test_tool_llm_bypasses_daily_budget(monkeypatch):
    from core.cost_tracker import cost_tracker, CostLimitError
    import core.test_generator as tg
    import core.config_platform.tool_llm as tl

    monkeypatch.setattr(cost_tracker, "_maybe_reset_day", lambda: None)
    monkeypatch.setattr(cost_tracker, "_daily_cost_usd", 10_000_000.0)

    # call_ai refuses (SEC-080 guard) ...
    monkeypatch.setattr(tg, "_call_ai_impl", lambda *a, **k: "should not run")
    refused = False
    try:
        tg.call_ai(None, "anthropic", "m", "sys", "user", max_tokens=100)
    except CostLimitError:
        refused = True
    assert refused

    # ... but the tool-calling path used by the FSCR session, the Configuration
    # Assistant and Studio discovery runs regardless.
    monkeypatch.setattr(tl, "_candidates", lambda state: [("anthropic", "k-redacted", "m")])
    monkeypatch.setattr(tl, "_anthropic_turn", lambda *a, **k: {"stop_reason": "end_turn",
                                                                "content": [{"type": "text", "text": "ran"}]})
    out = tl.chat_turn("sys", [], [{"role": "user", "content": [{"type": "text", "text": "x"}]}], {})
    assert out["content"][0]["text"] == "ran"
