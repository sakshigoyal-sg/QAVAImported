"""
Conversation routing for the conversational Test-Case Generation chat.

v1 design choice (see plan): rule-based/constrained-JSON intent classification,
not native LLM tool-calling. The action space is small and enumerable, a
classification call is trivially testable, and — critically — it needs exactly
one code path regardless of which provider (Claude primary, OpenAI fallback)
answered, whereas native tool-calling would need two parallel implementations
since Claude's and OpenAI's tool-call formats differ. Native tool-calling
remains the cleaner long-term architecture once usage patterns are known —
this is a "ship the simpler thing first" call, not a permanent one.
"""
from __future__ import annotations

import json
import logging
from typing import Optional

logger = logging.getLogger(__name__)

VALID_ACTIONS = {
    "generate_all",      # generate cases for every FR in the inventory
    "generate_scoped",   # generate cases for one business process (process_id)
    "generate_more",     # add N more cases of a given test_type for one FR (fr_ids)
    "regenerate",        # redo a previous generation with feedback ("too generic")
    "export",            # produce the Excel/Word/JSON download
    "list_inventory",    # just show what was extracted, no generation
    "chat",              # plain conversational reply, no action (e.g. "what's FR-003?")
}

# Word count above which a message is almost certainly pasted document content
# (requirements, meeting notes, an email thread) rather than a short command —
# fast rule-based check, no LLM call, mirrors the two-tier pattern already
# proven in core/copilot/rag/intent_classifier.py (cheap check first, LLM
# fallback only when genuinely ambiguous).
_PASTED_TEXT_WORD_THRESHOLD = 120

_COMMAND_VERBS = [
    "generate", "give me", "make", "create", "add", "regenerate", "redo",
    "export", "download", "show", "list", "what", "who", "why", "how",
    "explain", "more cases", "again",
]


def looks_like_pasted_document(message: str) -> bool:
    """Tier 1, rule-based: a long message with none of the short command verbs
    a real chat instruction would use is almost certainly pasted source
    content, not a command. Bias toward NOT flagging as document text when
    uncertain — the LLM classifier (tier 2) is the fallback for ambiguous
    cases, same allow-when-uncertain bias used by the scope-check design
    elsewhere in this codebase."""
    text = (message or "").strip()
    word_count = len(text.split())
    if word_count < _PASTED_TEXT_WORD_THRESHOLD:
        return False
    lower = text.lower()
    if any(verb in lower[:200] for verb in _COMMAND_VERBS):
        # A command verb near the start of a long message still reads as an
        # instruction ("generate cases for everything below: <pasted text>")
        # — don't misclassify that as pure document content.
        return False
    return True


_ROUTER_SYSTEM_PROMPT = """You are the routing layer for a conversational Oracle Fusion test-case generation assistant. Given the user's message and the current inventory of extracted business processes/functional requirements, decide which single action to take.

Return ONLY this exact JSON structure, no markdown, no explanation:
{
  "action": "generate_all|generate_scoped|generate_more|regenerate|export|list_inventory|chat",
  "process_id": "<BP-xxx id if action is generate_scoped, else null>",
  "fr_ids": ["<FR-xxx id(s)> if action is generate_more or regenerate, else []"],
  "test_type": "<Positive|Validation|Boundary|Security|Reconciliation|Resilience if the user specified one, else null>",
  "count": <integer if the user specified a number of additional cases, else null>,
  "feedback": "<the user's critique/instruction text if action is regenerate, else null>",
  "export_format": "<xlsx|docx|json if action is export, else null>",
  "reply_hint": "<one short sentence you'd say back to the user confirming what you're about to do, or the direct answer if action is chat>"
}

Rules:
- If the user is just asking a question about the inventory or a specific requirement ("what's FR-003 again?"), action is "chat" and reply_hint should contain the actual answer using the inventory data given.
- If the user asks to generate test cases for a NAMED process/requirement (e.g. "test cases for Order-to-Cash") and the inventory is empty, this is still "generate_all" or "generate_scoped" — do NOT default to "chat" just because there's no inventory yet. The system will search its existing validated library for that process, and only asks the user to upload a document if nothing relevant exists anywhere. Only use "chat" for an empty inventory when the user's message does not name any process/requirement to generate for at all (e.g. a bare "hi" or "what can you do?").
- Default export_format to "xlsx" when action is export and the user didn't specify a format.
- Never invent a process_id or fr_id that isn't in the given inventory."""


def _format_inventory_for_prompt(inventory: Optional[dict]) -> str:
    if not inventory:
        return "(no inventory yet — nothing has been extracted in this session)"
    bps = inventory.get("business_processes", [])
    frs = inventory.get("functional_requirements", [])
    lines = [f"Module: {inventory.get('module', 'AUTO')}", f"Business processes ({len(bps)}):"]
    for bp in bps:
        lines.append(f"  {bp.get('id')}: {bp.get('name')}")
    lines.append(f"Functional requirements ({len(frs)}):")
    for fr in frs:
        lines.append(f"  {fr.get('id')} (process {fr.get('process_id')}): {fr.get('description', '')[:100]}")
    return "\n".join(lines)


def classify_intent(client, provider: str, model: str, user_message: str,
                     inventory: Optional[dict], history: Optional[list] = None,
                     allowed_providers: Optional[list] = None) -> dict:
    """Classify a chat turn into one action + params. Never raises — on any
    failure (parse error, provider exhaustion) falls back to a safe "chat"
    action asking the user to rephrase, same fail-open discipline used by
    core/guardrails-adjacent code elsewhere in this session's work."""
    from .test_generator import call_ai, _call_with_provider_fallback, _parse_json_with_recovery

    if looks_like_pasted_document(user_message):
        return {"action": "extract_from_text", "process_id": None, "fr_ids": [], "test_type": None,
                "count": None, "feedback": None, "export_format": None, "reply_hint": None}

    inventory_block = _format_inventory_for_prompt(inventory)
    history_block = ""
    if history:
        recent = history[-6:]
        history_block = "\n\nRecent conversation:\n" + "\n".join(
            f"{h.get('role')}: {h.get('content', '')[:200]}" for h in recent
        )

    user_prompt = f"""Current inventory:
{inventory_block}
{history_block}

User's message: {user_message}

Return the routing JSON now."""

    try:
        raw = _call_with_provider_fallback(
            call_ai, client, provider, model, _ROUTER_SYSTEM_PROMPT, user_prompt,
            max_tokens=300, allow_tight_tpm=True, allowed_providers=allowed_providers,
        )
        result = _parse_json_with_recovery(
            raw, client, provider, model, _ROUTER_SYSTEM_PROMPT, max_tokens=300,
            user_prompt=user_prompt,
        )
    except Exception as e:
        logger.warning(f"[ChatRouter] Intent classification failed, falling back to plain chat: {e}")
        return {"action": "chat", "process_id": None, "fr_ids": [], "test_type": None,
                "count": None, "feedback": None, "export_format": None,
                "reply_hint": "I had trouble understanding that — could you rephrase?"}

    action = result.get("action")
    if action not in VALID_ACTIONS:
        logger.warning(f"[ChatRouter] Unrecognized action '{action}', falling back to chat")
        action = "chat"

    return {
        "action": action,
        "process_id": result.get("process_id"),
        "fr_ids": result.get("fr_ids") or [],
        "test_type": result.get("test_type"),
        "count": result.get("count"),
        "feedback": result.get("feedback"),
        "export_format": result.get("export_format") or "xlsx",
        "reply_hint": result.get("reply_hint"),
    }
