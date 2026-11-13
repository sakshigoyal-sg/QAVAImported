"""
A QAVA-hosted FSCR session: an LLM agent that follows FSCR's own workflow,
entered only through router/implementation-router/SKILL.md, acting only through
the tools in core/fscr/session_tools.py.

Why an LLM at all: FSCR's router and skills are instruction documents written
for an agent, with no programmatic entry point (verified at the pinned
commit). Following them faithfully means an agent reads them. What keeps that
safe is not the prompt but the tool boundary: router-first loading, routed
scripts only, reviewed script classes, side effects recorded and never run,
path jail, no auth flags.

Outcomes (fscr_sessions.status):
  COMPLETED         the session finished its objective (read or preview work)
  APPROVAL_PENDING  it reached a side effect; the exact command is recorded
  BLOCKED           FSCR's workflow stopped on a gap or refused input
  FAILED            the session errored or ran out of turns
  LLM_UNAVAILABLE   no model could be reached; nothing ran
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Callable, Dict, List, Optional

from core.config_platform import store, tool_llm
from core.fscr import paths, session_tools as st

logger = logging.getLogger(__name__)

MAX_TURNS = int(os.environ.get("FSCR_SESSION_MAX_TURNS", "40"))

TOOLS = [
    {"name": "read_file", "description": "Read a file in the FSCR checkout or this project's FSCR workspace. "
     "Load router/implementation-router/SKILL.md first; other SKILL.md files load only when a loaded skill "
     "references them.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"],
                      "additionalProperties": False}},
    {"name": "list_dir", "description": "List a directory in the FSCR checkout.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"],
                      "additionalProperties": False}},
    {"name": "write_file", "description": "Write a file inside this project's FSCR workspace only "
     "(paths are relative to the workspace).",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                      "required": ["path", "content"], "additionalProperties": False}},
    {"name": "run_script", "description": "Run a Python script that belongs to a skill you have loaded, with "
     "arguments. cwd is the project workspace. Authentication and --properties are handled for you; never "
     "pass token or login flags. A Fusion side effect is not run: it returns APPROVAL_REQUIRED.",
     "input_schema": {"type": "object", "properties": {"script": {"type": "string"},
                                                       "args": {"type": "array", "items": {"type": "string"}}},
                      "required": ["script"], "additionalProperties": False}},
    {"name": "finish", "description": "End the session with a structured result.",
     "input_schema": {"type": "object", "properties": {
         "status": {"type": "string", "enum": ["COMPLETED", "APPROVAL_PENDING", "BLOCKED"]},
         "summary": {"type": "string"},
         "result": {"type": "object", "description": "Objective-specific structured output, e.g. rows read."}},
         "required": ["status", "summary"], "additionalProperties": False}},
]

QAVA_RULES = """
You are running FSCR inside QAVA for one project workspace (cwd for scripts). Rules that QAVA enforces:
1. Begin by reading router/implementation-router/SKILL.md and follow the workflow it routes you to.
   Load only skills the workflow selects. Never substitute a direct call, browser, or other route.
2. You can never approve anything. When a tool returns APPROVAL_REQUIRED, do not retry, rephrase or
   look for another route: call finish with status APPROVAL_PENDING and describe what is awaiting approval
   (environment, operation, artifact). A human approves in QAVA, and QAVA runs the exact recorded command.
3. Never include the words auto-approve, skip approval or similar in any argument or file.
4. If a required input is missing, a workflow step is missing, or a check fails, record the gap in the
   workspace as FSCR requires and call finish with status BLOCKED and the exact blocker.
5. Report only what tools actually returned. Never state that something exists in Fusion, was created,
   or succeeded unless a script output you received says so.
6. Put the objective's structured output in finish.result (for reads: the exact rows returned).
"""


def _system_prompt(ctx: st.SessionContext) -> str:
    agents = (ctx.fscr_root / "AGENTS.md").read_text(encoding="utf-8", errors="replace")
    return f"{agents}\n\n# QAVA host rules\n{QAVA_RULES}\nWorkspace: project/{paths.workspace_key(ctx.project_id)}"


def _dispatch(ctx: st.SessionContext, name: str, args: Dict[str, Any]):
    if name == "read_file":
        return st.read_file(ctx, args["path"])
    if name == "list_dir":
        return st.list_dir(ctx, args["path"])
    if name == "write_file":
        return st.write_file(ctx, args["path"], args["content"])
    if name == "run_script":
        return st.run_script(ctx, args["script"], list(args.get("args") or []))
    raise st.ToolRefused(f"unknown tool {name}")


def run_session(project_id: int, environment_id: int, purpose: str, objective: dict, started_by: int,
                write_allowed: bool, change_request_id: Optional[int] = None,
                on_side_effect: Optional[Callable[[st.PendingCommand], None]] = None,
                llm: Optional[Callable] = None, runner=None) -> dict:
    """Run one session to completion and persist every event. Returns
    {session_id, status, summary, result, pending_command}."""
    session_id = store.create_session(project_id, environment_id, purpose, objective, started_by,
                                      change_request_id)
    pending: List[st.PendingCommand] = []

    def record(kind, payload):
        store.add_session_event(session_id, kind, payload)

    def side_effect(cmd):
        pending.append(cmd)
        if on_side_effect:
            on_side_effect(cmd)

    ctx = st.SessionContext(project_id=project_id, environment_id=environment_id, write_allowed=write_allowed,
                            record=record, on_side_effect=side_effect, runner=runner)
    ctx.workspace.mkdir(parents=True, exist_ok=True)

    def done(status, summary, result=None):
        out = {"session_id": session_id, "status": status, "summary": summary, "result": result or {},
               "pending_command": pending[-1].to_dict() if pending else None}
        store.finish_session(session_id, status, out)
        record("session_finished", {"status": status, "summary": summary})
        return out

    llm = llm or tool_llm.chat_turn
    llm_state: Dict[str, Any] = {}
    messages: List[dict] = [{"role": "user", "content": [{"type": "text", "text":
                             "Objective (from QAVA, approved plan context):\n" + json.dumps(objective, indent=2)}]}]
    system = _system_prompt(ctx)
    for _turn in range(MAX_TURNS):
        try:
            resp = llm(system, TOOLS, messages, llm_state)
        except Exception as e:
            logger.exception("FSCR session model call failed")
            return done("LLM_UNAVAILABLE" if _turn == 0 else "FAILED", f"model call failed: {type(e).__name__}")
        if _turn == 0:
            record("model", {"provider": resp.get("provider"), "model": resp.get("model")})
        if resp["stop_reason"] == "refusal":
            return done("FAILED", "the model declined the request")
        messages.append({"role": "assistant", "content": resp["content"]})
        tool_uses = [b for b in resp["content"] if b["type"] == "tool_use"]
        if not tool_uses:
            if resp["stop_reason"] == "max_tokens":
                return done("FAILED", "model output was cut off")
            if pending:
                return done("APPROVAL_PENDING", "a side effect is awaiting human approval")
            return done("FAILED", "session ended without calling finish")
        results = []
        for block in tool_uses:
            if block["name"] == "finish":
                status = block["input"].get("status", "BLOCKED")
                if status == "COMPLETED" and pending:
                    status = "APPROVAL_PENDING"  # a recorded side effect cannot be reported as complete
                return done(status, block["input"].get("summary", ""), block["input"].get("result"))
            try:
                out = _dispatch(ctx, block["name"], dict(block["input"] or {}))
                content = out if isinstance(out, str) else json.dumps(out, default=str)
                results.append({"type": "tool_result", "tool_use_id": block["id"], "content": content[:60000]})
            except st.ToolRefused as e:
                record("tool_refused", {"tool": block["name"], "input": block["input"], "reason": str(e)})
                results.append({"type": "tool_result", "tool_use_id": block["id"], "is_error": True,
                                "content": f"REFUSED by QAVA: {e}"})
            except Exception as e:
                logger.exception("FSCR session tool error")
                results.append({"type": "tool_result", "tool_use_id": block["id"], "is_error": True,
                                "content": f"tool error: {type(e).__name__}"})
        messages.append({"role": "user", "content": results})
    return done("FAILED", f"session exceeded {MAX_TURNS} turns")
