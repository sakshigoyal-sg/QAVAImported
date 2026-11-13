"""
Configuration Assistant (Phase 2.2): the conversational planning layer.

It reads the customer's design requirements, integration dependencies, the
latest Fusion snapshot and the FSCR capability catalog, and drafts a change
plan. It cannot touch Fusion: every tool is read-only except submit_plan,
which saves a DRAFT change request. Proposing, approving and executing stay
deterministic (core/config_change.py, core/config_execution.py).

ADR-B scopes this narrowly: a project-scoped planning assistant, not a
general Oracle chatbot (the Knowledge Layer non-goal still stands).

Deterministic guards that do not depend on the model:
- submit_plan runs core/config_change.validate_plan and returns its blockers.
- Only operations in core/fscr/registry.EXECUTABLE_OPERATIONS can become an
  executable plan; anything else is returned as MANUAL with FSCR's reason when
  the catalog has one (e.g. procurement approval rules: FSCR's approval
  management skill says not to automate it).
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Callable, Dict, List, Optional

from core import config_change as cc
from core import design_extraction as dx
from core.config_platform import store, tool_llm
from core.fscr import registry

logger = logging.getLogger(__name__)
MAX_TURNS = 12

SYSTEM = """You are QAVA's Oracle Fusion configuration planning assistant for one customer project.
You work like an experienced implementation consultant: you ground every proposal in the customer's
approved design documents and in what currently exists in Fusion.

What you can do: search the project's extracted design requirements and integrations, read the latest
Fusion configuration snapshot, look up what Oracle's FSCR skills cover, and submit a draft change plan.
You cannot change Fusion, approve anything, or run anything.

Rules:
- For every change the user asks for, FIRST call list_fscr_capabilities for it, then say plainly whether it is
  automatable in this phase or MANUAL (with the FSCR reason when given), even if the design documents do not
  cover it yet. Then check the design requirements.
- Describe Fusion's current configuration only from get_snapshot results. If nothing has been read, say
  that nothing has been read yet; never state what exists or does not exist in Fusion otherwise.
- Every value in a plan must cite a requirement id (field_sources) or the user must decide it; never invent
  values. If the user's instruction differs from the approved design, show both and say a recorded,
  authorised decision is needed.
- Requirements with status conflict, assumption or open_question cannot drive a change until decided.
- In this phase only one operation is executable: create an HCM Department (task PER_MANAGE_DEPARTMENT,
  operation CREATE). Anything else is MANUAL: say so plainly, with the FSCR reason if the catalog has one.
- Check the snapshot for an existing record with the same name before proposing a create.
- List dependencies and integrations the change relies on, using their documented status.
- When information is missing, ask one precise question instead of guessing.
- Plan JSON: {"task_code","operation","object","scope","target":{field:value},
  "field_sources":{field:{"requirement_id":id}|{"decision_id":id}},"dependencies":[...],
  "manual_items":[{"text","reason"}]}
- Reply to the user in short plain sentences: what you understood, which documents you used (title, page,
  section), what exists now, what would change, what is automatable and what is manual."""

TOOLS = [
    {"name": "search_requirements", "description": "Search this project's extracted design requirements.",
     "input_schema": {"type": "object", "properties": {"query": {"type": "string"},
                                                       "status": {"type": "string"}},
                      "additionalProperties": False}},
    {"name": "list_integrations", "description": "Integration dependencies consolidated from the documents.",
     "input_schema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "get_snapshot", "description": "Latest Departments snapshot read from Fusion for an environment.",
     "input_schema": {"type": "object", "properties": {"environment_id": {"type": "integer"}},
                      "required": ["environment_id"], "additionalProperties": False}},
    {"name": "list_fscr_capabilities", "description": "Search Oracle FSCR's skill catalog (what exists, and "
     "whether QAVA can execute it in this phase).",
     "input_schema": {"type": "object", "properties": {"query": {"type": "string"}, "pillar": {"type": "string"}},
                      "required": ["query"], "additionalProperties": False}},
    {"name": "submit_plan", "description": "Validate and save a draft change plan for review. Returns blockers.",
     "input_schema": {"type": "object", "properties": {"environment_id": {"type": "integer"},
                                                       "title": {"type": "string"},
                                                       "plan": {"type": "object"}},
                      "required": ["environment_id", "title", "plan"], "additionalProperties": False}},
]


_PILLAR_ALIASES = {"hr": "HCM", "human resources": "HCM", "hcm": "HCM", "finance": "ERP", "financials": "ERP",
                   "erp": "ERP", "procurement": "SCM", "supply chain": "SCM", "scm": "SCM", "cx": "CX"}


def _search_requirements(project_id: int, query: str = "", status: str = "") -> List[dict]:
    from core.design_extraction import STATUSES
    rows = store.list_requirements(project_id, status=status if status in STATUSES else None)
    tokens = [t.rstrip("s") for t in re.split(r"[^a-z0-9]+", (query or "").lower()) if len(t) > 2]
    if tokens:
        hits = [r for r in rows if any(t in (r["text"] + " " + r["quote"] + " " + r["target_object"] + " "
                                             + r["target_field"]).lower() for t in tokens)]
        rows = hits or rows  # a query that matches nothing returns everything rather than a false "none"
    return [{k: r[k] for k in ("id", "kind", "status", "text", "quote", "target_object", "target_field",
                               "expected_value", "scope", "page", "section_path", "document_title",
                               "document_version", "conflict_group")} for r in rows[:40]]


def _capabilities(query: str, pillar: str = "") -> List[dict]:
    out = []
    pillar = _PILLAR_ALIASES.get((pillar or "").strip().lower(), pillar or "")
    entries = registry.search(query, pillar=pillar, limit=12) or registry.search(query, limit=12)
    for e in entries:
        manual_reason = ""
        if "approval-management" in e.path:
            manual_reason = "FSCR's approval management guidance says not to automate it"
        out.append({"skill_id": e.skill_id, "task_code": e.task_code, "task_name": e.task_name or e.name,
                    "pillar": e.pillar, "execution_mode": e.execution_mode,
                    "qava_executable_operations": [op for (t, op) in registry.EXECUTABLE_OPERATIONS
                                                   if t == e.task_code],
                    "manual_reason": manual_reason})
    return out


def _snapshot(project_id: int, environment_id: int) -> Optional[dict]:
    s = store.latest_snapshot(project_id, environment_id, "PER_MANAGE_DEPARTMENT")
    if not s:
        return None
    return {"snapshot_id": s["id"], "captured_at": s["captured_at"], "rows": s["rows"][:200]}


def _submit(project_id: int, user_id: int, environment_id: int, title: str, plan: dict) -> dict:
    if not store.get_connection(project_id, environment_id):
        return {"saved": False, "blockers": ["unknown environment for this project"]}
    snap = store.latest_snapshot(project_id, environment_id, "PER_MANAGE_DEPARTMENT")
    check = cc.validate_plan(project_id, plan, snap)
    req = cc.create_request(project_id, environment_id, title, plan, user_id)
    return {"saved": True, "change_request_id": req["id"], "state": req["state"], **check}


def dispatch(project_id: int, user_id: int, name: str, args: Dict[str, Any], created: List[int]):
    if name == "search_requirements":
        return _search_requirements(project_id, args.get("query", ""), args.get("status", ""))
    if name == "list_integrations":
        return dx.consolidated_integrations(project_id)
    if name == "get_snapshot":
        return _snapshot(project_id, int(args["environment_id"])) or {"rows": None,
                                                                      "note": "no snapshot read yet"}
    if name == "list_fscr_capabilities":
        return _capabilities(args["query"], args.get("pillar", ""))
    if name == "submit_plan":
        out = _submit(project_id, user_id, int(args["environment_id"]), args["title"], args["plan"])
        if out.get("change_request_id"):
            created.append(out["change_request_id"])
        return out
    raise ValueError(f"unknown tool {name}")


def chat(project_id: int, user_id: int, history: List[dict], environment_ids: List[int],
         llm: Optional[Callable] = None) -> dict:
    """history: [{role: user|assistant, text}], last item is the user's message.
    Returns {reply, change_request_ids, tool_calls, provider}."""
    messages = [{"role": h["role"], "content": [{"type": "text", "text": str(h["text"])[:8000]}]}
                for h in history[-20:] if h.get("role") in ("user", "assistant") and h.get("text")]
    if not messages or messages[-1]["role"] != "user":
        raise ValueError("the last message must be from the user")
    system = SYSTEM + f"\nEnvironments connected to this project: {environment_ids or 'none'}."
    llm = llm or tool_llm.chat_turn
    state: Dict[str, Any] = {}
    created: List[int] = []
    calls: List[str] = []
    for _ in range(MAX_TURNS):
        try:
            resp = llm(system, TOOLS, messages, state)
        except Exception as e:
            logger.exception("config assistant model call failed")
            return {"reply": "", "error": f"no model available ({type(e).__name__})", "change_request_ids": created}
        if resp["stop_reason"] == "refusal":
            return {"reply": "", "error": "the model declined this request", "change_request_ids": created}
        messages.append({"role": "assistant", "content": resp["content"]})
        uses = [b for b in resp["content"] if b["type"] == "tool_use"]
        if not uses:
            text = "\n".join(b["text"] for b in resp["content"] if b["type"] == "text").strip()
            return {"reply": text, "change_request_ids": created, "tool_calls": calls,
                    "provider": resp.get("provider"), "model": resp.get("model")}
        results = []
        for b in uses:
            calls.append(b["name"])
            try:
                out = dispatch(project_id, user_id, b["name"], dict(b["input"] or {}), created)
                results.append({"type": "tool_result", "tool_use_id": b["id"],
                                "content": json.dumps(out, default=str)[:50000]})
            except Exception as e:
                results.append({"type": "tool_result", "tool_use_id": b["id"], "is_error": True,
                                "content": f"{type(e).__name__}: {e}"[:500]})
        messages.append({"role": "user", "content": results})
    return {"reply": "I could not finish planning in the allowed steps.", "change_request_ids": created,
            "tool_calls": calls}
