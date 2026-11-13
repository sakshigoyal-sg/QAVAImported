"""
Oracle Fusion Redwood Navigation Resolver.

Additive, feature-flagged (ENABLE_NAV_RESOLVER) enrichment layer that sits
upstream of core/test_generator.py's existing chunk-generation call. It does
NOT replace anything in the existing generator — see
.claude/plans/crystalline-drifting-sloth.md for the full architecture.

Retrieval-before-LLM: core/knowledge_service.get_context() is queried first
(same ChromaDB + KG + taxonomy retrieval every other feature uses — no new
vector store, no new ingestion). If no qualifying navigation evidence comes
back, no LLM call is made at all and the resolution is UNVERIFIED — this is
the mechanism that keeps the resolver from ever inventing Oracle Fusion
navigation from the model's general knowledge, which is the whole point of
splitting this out from generation.

Caching: callers should key on (module, business_process, release) and reuse
one resolution across every test case sharing that context within a job.
This module itself is stateless — the cache lives in the caller (test_generator.py).
"""
from __future__ import annotations

import copy
import json
import logging
import re
import time
from typing import Optional

logger = logging.getLogger(__name__)

_MIN_CHUNK_CONFIDENCE_FOR_LLM = 0.35  # below this, evidence is too weak to synthesize from

_VALID_NAV_INTENTS = {"CREATE", "VIEW", "EDIT", "SEARCH", "APPROVE", "SUBMIT", "RUN", "CONFIGURE", "OTHER"}
_VALID_REDWOOD_STATUS = {"VERIFIED", "PARTIAL", "NON_REDWOOD", "CLASSIC", "RELEASE_DEPENDENT", "NOT_VERIFIED"}

_UNVERIFIED_RESULT = {
    "functional_resolution": {},
    "redwood_status": "NOT_VERIFIED",
    "primary_navigation": ["[NOT VERIFIED]"],
    "alternative_navigation": [],
    "navigation_intent": "",
    "role_security": [],
    "prerequisites": [],
    "release_considerations": [],
    "evidence": [],
    "confidence": "UNVERIFIED",
    "unverified_items": ["navigation"],
    "document_navigation_hint": "",
    "navigation_conflict": False,
    "downstream_instructions": [
        "No Oracle navigation evidence was retrieved for this business process. "
        "Do not present any navigation in the generated test case as verified Oracle "
        "navigation — mark it as requiring SME/Oracle documentation verification."
    ],
}

_SYSTEM_PROMPT = """You are resolving Oracle Fusion Cloud Redwood navigation.

Use ONLY the Oracle evidence provided in the context below. Do not use general model
knowledge to invent navigation.

Do not fabricate:
- Page names
- Task names
- Quick Actions
- Work Areas
- Roles
- Privileges
- URLs
- Navigation steps

You may synthesize or normalize terminology only when supported by the supplied evidence.
If the evidence does not support a navigation element, mark it [NOT VERIFIED]. Do not
present inferred or unsupported navigation as verified Oracle navigation. The resulting
navigation must be traceable to the supplied evidence.

Return ONLY a JSON object, no prose, no markdown fences, matching this shape:
{
  "functional_resolution": {"pillar": "", "module": "", "submodule": "", "business_process": "",
                             "business_object": "", "functional_area": "", "task": "",
                             "work_area": "", "redwood_page": ""},
  "redwood_status": "VERIFIED | PARTIAL | NON_REDWOOD | CLASSIC | RELEASE_DEPENDENT | NOT_VERIFIED",
  "primary_navigation": ["step 1", "step 2", "..."],
  "alternative_navigation": [["step 1", "step 2"]],
  "role_security": ["..."],
  "prerequisites": ["..."],
  "release_considerations": ["..."],
  "unverified_items": ["..."]
}
Every element in primary_navigation/alternative_navigation/role_security/prerequisites must
be traceable to the evidence text supplied below — if you cannot trace it, omit it and add
a note to unverified_items instead."""


def _unverified_result(navigation_intent: str, functional_resolution: Optional[dict] = None) -> dict:
    """A fresh UNVERIFIED resolution. ``dict(_UNVERIFIED_RESULT)`` was a SHALLOW
    copy: primary_navigation / downstream_instructions / unverified_items / ...
    are lists and dicts, so every caller received the SAME nested objects as the
    module constant (and each other). One caller appending to
    ``result["unverified_items"]`` permanently changed what every later
    resolution — in every concurrent chunk — returned."""
    result = copy.deepcopy(_UNVERIFIED_RESULT)
    result["navigation_intent"] = navigation_intent
    if functional_resolution is not None:
        result["functional_resolution"] = functional_resolution
    return result


_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")
# Universal UI anchors the model may legitimately name even when a retrieved
# excerpt never spells them out.
_ALWAYS_OK_STEP_WORDS = {"navigator", "home"}


def _evidence_tokens(chunks: list, candidates: list) -> set:
    """Words of the evidence the model was actually shown (each chunk was cut
    at 1200 characters in the prompt) plus the extracted candidate paths."""
    tokens: set = set()
    for c in chunks[:6]:
        tokens |= set(_TOKEN_RE.findall(str(c.get("text", ""))[:1200].lower()))
    for steps in candidates[:5]:
        for s in steps:
            tokens |= set(_TOKEN_RE.findall(str(s).lower()))
    return tokens


def _is_traceable(text: str, evidence_tokens: set) -> bool:
    """True when every word of `text` occurs in the retrieved evidence. This is
    the mechanical check behind the prompt's own rule ("every element must be
    traceable to the evidence text"): a page / task / role name the model wrote
    from general knowledge carries at least one word the evidence never used."""
    words = _TOKEN_RE.findall(str(text).lower())
    return all(w in evidence_tokens or w in _ALWAYS_OK_STEP_WORDS for w in words)


def _str_list(value) -> list:
    """Coerce an LLM field to a list of non-empty strings (it may be null, a
    bare string, or contain non-strings)."""
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if isinstance(v, (str, int, float)) and str(v).strip()]


def _bucket_confidence(has_redwood_chunk: bool, best_chunk_confidence: float, nav_steps_found: bool) -> str:
    """Deterministic confidence bucketing (Steps 9 of the brief, V1: no numeric
    scoring formula, no LLM self-rating) — derived purely from what retrieval
    actually found, not asked of the model."""
    if not nav_steps_found:
        return "UNVERIFIED"
    if has_redwood_chunk and best_chunk_confidence >= 0.75:
        return "HIGH"
    if best_chunk_confidence >= 0.5:
        return "MEDIUM"
    return "LOW"


def _extract_candidates(chunks: list) -> tuple:
    """Returns (candidate_steps, evidence_list, has_redwood_chunk, best_confidence)."""
    from core.copilot.rag.navigation_extractor import extract_nav_path_from_text

    redwood_chunks = [c for c in chunks if (c.get("metadata") or {}).get("ui_type") == "redwood"]
    other_chunks = [c for c in chunks if c not in redwood_chunks]
    ordered = redwood_chunks + other_chunks

    candidates = []
    evidence = []
    best_confidence = 0.0

    for chunk in ordered:
        meta = chunk.get("metadata") or {}
        confidence = 1.0 - min(chunk.get("distance", 0.5), 0.9)
        best_confidence = max(best_confidence, confidence)

        steps = None
        if meta.get("ui_type") == "redwood":
            try:
                nav_data = json.loads(chunk.get("text", ""))
                if isinstance(nav_data, dict) and "navigation_path" in nav_data:
                    steps = [s.strip() for s in re.split(r"\s*[>→▶]\s*", nav_data["navigation_path"]) if s.strip()]
            except (json.JSONDecodeError, TypeError):
                pass
        if not steps:
            steps = extract_nav_path_from_text(chunk.get("text", ""))

        if steps:
            candidates.append(steps)
        if meta.get("url"):
            evidence.append({
                "source_url": meta.get("url", ""),
                "source_title": meta.get("title", meta.get("url", "")),
                "ui_type": meta.get("ui_type", "unknown"),
                "confidence": round(confidence, 2),
            })

    return candidates, evidence, bool(redwood_chunks), best_confidence


def resolve_navigation(
    pillar: str = "",
    module: str = "",
    submodule: str = "",
    business_process: str = "",
    scenario: str = "",
    navigation_intent: str = "OTHER",
    role: str = "",
    release: Optional[str] = None,
) -> dict:
    """Resolve Oracle Fusion Redwood navigation for one (module, business_process)
    context. No argument is mandatory — resolve with whatever is available.

    Retrieval-first: queries core.knowledge_service.get_context (existing
    ChromaDB + KG + taxonomy retrieval, no new infrastructure). If no
    qualifying navigation evidence is found, returns UNVERIFIED without
    making an LLM call at all (the no-evidence rule)."""
    if navigation_intent not in _VALID_NAV_INTENTS:
        navigation_intent = "OTHER"

    query = " ".join(p for p in [business_process, scenario, submodule] if p).strip() or module
    if not query:
        return _unverified_result(navigation_intent)

    try:
        from core.knowledge_service import get_context
        ctx = get_context(feature="nav_resolution", module=module, query=query, release=release, n_chunks=6)
        chunks = ctx.chunks or []
    except Exception as exc:
        logger.warning("[NavResolver] get_context failed for module=%s: %s", module, exc)
        chunks = []

    candidates, evidence, has_redwood_chunk, best_confidence = _extract_candidates(chunks)

    if not candidates:
        return _unverified_result(navigation_intent, {
            "pillar": pillar, "module": module, "submodule": submodule,
            "business_process": business_process, "business_object": "",
            "functional_area": "", "task": "", "work_area": "", "redwood_page": "",
        })

    # Qualifying evidence exists — make the one grounded synthesis call.
    return _synthesize_with_evidence(
        pillar, module, submodule, business_process, scenario, navigation_intent,
        role, release, chunks, candidates, evidence, has_redwood_chunk, best_confidence,
    )


def _downstream_instructions_for(confidence: str) -> list:
    if confidence in ("HIGH", "MEDIUM"):
        return ["Use the navigation above as authoritative. Do not invent, modify, or "
                "substitute Classic navigation for it."]
    if confidence == "LOW":
        return ["Navigation confidence is LOW — present it in the test case but flag it as "
                "requiring verification before execution."]
    return ["No Oracle navigation evidence sufficiently supports this business process. "
            "Do not present any navigation in the generated test case as verified Oracle "
            "navigation — mark it as requiring SME/Oracle documentation verification."]


def _synthesize_with_evidence(
    pillar, module, submodule, business_process, scenario, navigation_intent,
    role, release, chunks, candidates, evidence, has_redwood_chunk, best_confidence,
) -> dict:
    from core.test_generator import call_ai, create_ai_client, _call_with_provider_fallback
    from core.enterprise_provider import get_enterprise_providers

    providers = get_enterprise_providers()
    if not providers:
        logger.warning("[NavResolver] No AI provider configured — returning candidate paths unsynthesized")
        return _fallback_without_synthesis(
            pillar, module, submodule, business_process, navigation_intent,
            candidates, evidence, has_redwood_chunk, best_confidence,
        )
    provider, api_key, model = providers[0]

    evidence_block = "\n\n".join(
        f"[Evidence {i+1}] (ui_type={c.get('metadata', {}).get('ui_type', 'unknown')}, "
        f"url={c.get('metadata', {}).get('url', 'unknown')})\n{c.get('text', '')[:1200]}"
        for i, c in enumerate(chunks[:6])
    )
    candidate_block = "\n".join(
        f"- {' > '.join(steps)}" for steps in candidates[:5]
    )

    user_prompt = f"""Pillar: {pillar or '[not provided]'}
Module: {module or '[not provided]'}
Submodule: {submodule or '[not provided]'}
Business Process: {business_process or '[not provided]'}
Business Scenario: {scenario or '[not provided]'}
Navigation Intent: {navigation_intent}
User Role: {role or '[not provided]'}
Oracle Fusion Release: {release or '[not provided]'}

Candidate navigation paths extracted from evidence (verify/normalize, do not replace with invented ones):
{candidate_block}

Oracle evidence chunks:
{evidence_block}"""

    try:
        from core.test_generator import _parse_json_text, _strip_json_fences
        client = create_ai_client(provider, api_key)
        raw = _call_with_provider_fallback(
            call_ai, client, provider, model, _SYSTEM_PROMPT, user_prompt,
            max_tokens=2000, allow_tight_tpm=True, call_purpose="nav_resolution",
        )
        parsed, _truncated = _parse_json_text(_strip_json_fences(raw or ""))
        if not isinstance(parsed, dict):
            # json.loads happily returns a list/str; the .get() calls below
            # sat OUTSIDE this try and raised AttributeError straight through
            # the resolver into test generation.
            raise ValueError(f"expected a JSON object, got {type(parsed).__name__}")
    except Exception as exc:
        logger.warning("[NavResolver] Synthesis call failed for module=%s: %s", module, exc)
        return _fallback_without_synthesis(
            pillar, module, submodule, business_process, navigation_intent,
            candidates, evidence, has_redwood_chunk, best_confidence,
        )

    # ── Normalise types, then mechanically verify against the evidence ──────
    evidence_tokens = _evidence_tokens(chunks, candidates)
    primary_raw = _str_list(parsed.get("primary_navigation"))
    untraceable = [s for s in primary_raw if not _is_traceable(s, evidence_tokens)]
    unverified_items = _str_list(parsed.get("unverified_items"))
    if untraceable:
        # The model wrote page/task names the retrieved evidence never
        # mentions — exactly what the system prompt forbids. Do not present a
        # navigation path with invented steps (or a path with gaps where they
        # were removed): fall back to the evidence's own extracted candidate,
        # at most LOW confidence, and say what was discarded.
        logger.warning("[NavResolver] Discarded synthesized navigation with steps not in the evidence: %s", untraceable)
        fallback = _fallback_without_synthesis(
            pillar, module, submodule, business_process, navigation_intent,
            candidates, evidence, has_redwood_chunk, best_confidence,
        )
        fallback["unverified_items"] = unverified_items + [
            "Model-proposed navigation step(s) not found in the retrieved Oracle evidence were discarded: "
            + "; ".join(untraceable)
        ]
        fallback["confidence"] = "LOW"
        fallback["downstream_instructions"] = _downstream_instructions_for("LOW")
        return fallback

    nav_steps_found = bool(primary_raw)
    confidence = _bucket_confidence(has_redwood_chunk, best_confidence, nav_steps_found)

    default_resolution = {
        "pillar": pillar, "module": module, "submodule": submodule,
        "business_process": business_process, "business_object": "",
        "functional_area": "", "task": "", "work_area": "", "redwood_page": "",
    }
    fr_raw = parsed.get("functional_resolution")
    functional_resolution = (
        {k: (str(v) if v is not None else "") for k, v in fr_raw.items()}
        if isinstance(fr_raw, dict) and fr_raw else default_resolution
    )
    primary_navigation = primary_raw or ["[NOT VERIFIED]"]

    alternatives = []
    for alt in parsed.get("alternative_navigation") or []:
        steps = _str_list(alt)
        if steps and all(_is_traceable(s, evidence_tokens) for s in steps):
            alternatives.append(steps)

    roles, dropped_roles = [], []
    for role_item in _str_list(parsed.get("role_security")):
        (roles if _is_traceable(role_item, evidence_tokens) else dropped_roles).append(role_item)
    if dropped_roles:
        unverified_items.append(
            "Role/privilege name(s) not found in the retrieved Oracle evidence were discarded: "
            + "; ".join(dropped_roles)
        )

    redwood_status = str(parsed.get("redwood_status") or "NOT_VERIFIED").strip().upper()
    if redwood_status not in _VALID_REDWOOD_STATUS:
        redwood_status = "NOT_VERIFIED"

    if confidence in ("HIGH", "MEDIUM"):
        _persist_verified_path(module, functional_resolution, primary_navigation, evidence, confidence, release)

    return {
        "functional_resolution": functional_resolution,
        "redwood_status": redwood_status,
        "primary_navigation": primary_navigation,
        "alternative_navigation": alternatives,
        "navigation_intent": navigation_intent,
        "role_security": roles,
        "prerequisites": _str_list(parsed.get("prerequisites")),
        "release_considerations": _str_list(parsed.get("release_considerations")),
        "evidence": evidence,
        "confidence": confidence,
        "unverified_items": unverified_items,
        "document_navigation_hint": "",
        "navigation_conflict": False,
        "downstream_instructions": _downstream_instructions_for(confidence),
    }


def _persist_verified_path(module: str, functional_resolution: dict, primary_navigation: list,
                            evidence: list, confidence: str, release: Optional[str]) -> None:
    """Persist a HIGH/MEDIUM-confidence resolution into oracle_navigation_paths
    (analysis/portal_knowledge_architecture_assessment.md §6) so a repeat query
    for the same work_area/task/page gets an exact-lookup hit instead of a
    fresh retrieval-plus-LLM-synthesis round trip. Never persists LOW/
    UNVERIFIED — those are exactly the resolutions this table must not treat
    as verified fact. Best-effort: a failure here must never break navigation
    resolution itself (see release_knowledge.upsert_navigation_path_sync's
    own docstring)."""
    work_area = functional_resolution.get("work_area", "")
    task = functional_resolution.get("task", "")
    page = functional_resolution.get("redwood_page", "")
    if not (work_area or task or page):
        return  # nothing structured enough to persist as an exact-lookup path
    try:
        from core.release_knowledge import upsert_navigation_path_sync
        source_url = evidence[0].get("source_url", "") if evidence else ""
        upsert_navigation_path_sync(
            module=module or functional_resolution.get("module", ""),
            work_area=work_area, task=task, page=page,
            action=functional_resolution.get("functional_area", ""),
            redwood_equivalent=" > ".join(primary_navigation),
            source_url=source_url, confidence=confidence,
            release_introduced=release or "",
        )
    except Exception as exc:
        logger.warning("[NavResolver] path persistence failed (non-fatal): %s", exc)


def _fallback_without_synthesis(
    pillar, module, submodule, business_process, navigation_intent,
    candidates, evidence, has_redwood_chunk, best_confidence,
) -> dict:
    """No LLM provider available, or the synthesis call failed — still return
    the raw extracted candidate (never silently drop real evidence), but at
    LOW confidence since it hasn't been verified/normalized against evidence."""
    confidence = _bucket_confidence(has_redwood_chunk, best_confidence, True)
    confidence = "LOW" if confidence == "HIGH" else confidence  # unsynthesized never HIGH
    return {
        "functional_resolution": {
            "pillar": pillar, "module": module, "submodule": submodule,
            "business_process": business_process, "business_object": "",
            "functional_area": "", "task": "", "work_area": "", "redwood_page": "",
        },
        "redwood_status": "PARTIAL",
        "primary_navigation": list(candidates[0]) if candidates else ["[NOT VERIFIED]"],
        "alternative_navigation": [list(c) for c in candidates[1:3]],
        "navigation_intent": navigation_intent,
        "role_security": [],
        "prerequisites": [],
        "release_considerations": [],
        "evidence": evidence,
        "confidence": confidence,
        "unverified_items": ["synthesis unavailable — raw extracted candidate only"],
        "document_navigation_hint": "",
        "navigation_conflict": False,
        "downstream_instructions": [
            "Navigation was extracted from evidence but not LLM-synthesized/verified — "
            "flag as requiring verification before execution."
        ],
    }
