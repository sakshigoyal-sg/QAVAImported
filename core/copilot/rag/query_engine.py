"""
RAG query engine for the Oracle Fusion Implementation Copilot.

Main entry point: answer_query()

Pipeline:
  1. Embed the user question
  2. Classify intent (navigation / configuration / concept / best_practice / troubleshooting)
  3. Detect module from question text
  4. Retrieve relevant chunks from ChromaDB (multi-collection, intent-filtered)
  5. Optionally prepend structured Redwood navigation steps
  6. Build role-specific system prompt
  7. Call LLM (provider chosen per request or env default)
  8. Return structured response with sources

Supports: openai (gpt-4o), anthropic (claude-3-5-sonnet), oci (cohere / llama)
"""

import logging
import os
import time
from typing import Optional

logger = logging.getLogger(__name__)

# ── LLM provider defaults ─────────────────────────────────────────────────────
DEFAULT_LLM_PROVIDER = os.environ.get("COPILOT_LLM_PROVIDER", "openai")
DEFAULT_LLM_MODEL    = os.environ.get("COPILOT_LLM_MODEL",    "gpt-4o")
# Per-call provider timeout. The OpenAI/Anthropic SDK defaults are 600 s with 2
# automatic retries, so one hung provider could pin a request thread for ~30 min;
# a chat answer that has not arrived after this long is better reported than awaited.
LLM_TIMEOUT_SECONDS  = float(os.environ.get("COPILOT_LLM_TIMEOUT_SECONDS", "90"))
MAX_CONTEXT_CHUNKS   = 5      # Max chunks to send to LLM (was 8 — saves ~30% retrieval tokens)
MIN_CHUNKS_WARNING   = 2      # Log warning if fewer than this are retrieved

# Role-aware max_tokens: expensive roles (c_suite) need fewer tokens
_ROLE_MAX_TOKENS: dict[str, int] = {
    "c_suite":               600,
    "finance_user":          800,
    "project_manager":       900,
    "functional_consultant": 1100,
    "technical_consultant":  1100,
}
_DEFAULT_MAX_TOKENS = 1000  # fallback


_MODEL_DEFAULTS = {
    "anthropic":   "claude-sonnet-4-5",
    "openai":      "gpt-4o",
    "groq":        "openai/gpt-oss-120b",  # llama-3.3-70b-versatile retired from Groq's catalog (2026-09-27)
    "gemini":      "gemini-2.5-flash",  # gemini-1.5-flash retired (404 as of 2026-09-30)
    "together":    "meta-llama/Llama-3-70b-chat-hf",
    "openrouter":  "openai/gpt-4o-mini",
    "cerebras":    "llama3.1-70b",
    "oci":         "cohere.command-r-plus",
}

_KEY_MAP = {
    "openai":      "OPENAI_API_KEY",
    "anthropic":   "ANTHROPIC_API_KEY",
    "groq":        "GROQ_API_KEY",
    "gemini":      "GOOGLE_API_KEY",
    "together":    "TOGETHER_API_KEY",
    "openrouter":  "OPENROUTER_API_KEY",
    "cerebras":    "CEREBRAS_API_KEY",
    "oci":         "OCI_USER",
}

# Priority order for automatic fallback — fastest/cheapest first
_FALLBACK_ORDER = ["anthropic", "groq", "gemini", "openrouter", "together", "cerebras", "openai", "oci"]


def _has_key(provider: str) -> bool:
    env_key = _KEY_MAP.get(provider, "")
    if not os.environ.get(env_key, "").strip():
        return False
    # PRIV-004: the Copilot answer carries retrieved project/KB context —
    # customer content — so it is subject to the same allow-list as every
    # other customer-content LLM call (unset = every provider, no change).
    from core.enterprise_provider import is_provider_allowed_for_customer_content
    return is_provider_allowed_for_customer_content(provider)


def _is_billing_error(exc: Exception) -> bool:
    """Return True if the exception is a billing / quota / auth error (not a transient failure)."""
    msg = str(exc).lower()
    return any(k in msg for k in [
        "credit balance", "insufficient_quota", "billing", "payment",
        "too low", "rate limit", "quota", "authentication", "invalid_api_key",
        "usage limit",  # Anthropic's spend cap: "You have reached your specified API usage limits"
    ])


def _resolve_provider(requested_provider: str, requested_model: str) -> tuple[str, str]:
    """
    Pick a provider that has an API key configured.
    Falls back in order: requested → anthropic → groq → openai → oci.
    """
    # Try requested first
    if _has_key(requested_provider):
        return requested_provider, requested_model or _MODEL_DEFAULTS.get(requested_provider, "")

    # Auto-fallback
    for fallback in _FALLBACK_ORDER:
        if fallback != requested_provider and _has_key(fallback):
            logger.info("Provider '%s' has no API key — falling back to '%s'", requested_provider, fallback)
            return fallback, _MODEL_DEFAULTS[fallback]

    from core.enterprise_provider import is_provider_allowed_for_customer_content
    if not is_provider_allowed_for_customer_content(requested_provider):
        raise ValueError(
            f"No LLM provider on the approved customer-content allow-list "
            f"(ALLOWED_LLM_PROVIDERS_CUSTOMER_CONTENT) has an API key configured."
        )
    return requested_provider, requested_model or _MODEL_DEFAULTS.get(requested_provider, "")


# ── LLM caller helpers ────────────────────────────────────────────────────────

def _role_max_tokens(system: str, role: str = "") -> int:
    """
    Return role-appropriate max_tokens.
    Uses explicit role name first (reliable); falls back to system prompt scan.
    """
    if role and role in _ROLE_MAX_TOKENS:
        return _ROLE_MAX_TOKENS[role]
    # Fallback: infer from system prompt text (handles callers that don't pass role)
    s = system.lower()
    if "c-suite" in s or "executive briefing" in s:
        return _ROLE_MAX_TOKENS["c_suite"]
    if "end-user" in s or "helping an end-user" in s:
        return _ROLE_MAX_TOKENS["finance_user"]
    if "project manager" in s:
        return _ROLE_MAX_TOKENS["project_manager"]
    if "technical consultant" in s:
        return _ROLE_MAX_TOKENS["technical_consultant"]
    return _ROLE_MAX_TOKENS.get("functional_consultant", _DEFAULT_MAX_TOKENS)


def _call_openai(system: str, user: str, model: str, role: str = "") -> str:
    from openai import OpenAI
    client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY", ""), timeout=LLM_TIMEOUT_SECONDS, max_retries=1)
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system",  "content": system},
            {"role": "user",    "content": user},
        ],
        temperature=0.3,
        max_tokens=_role_max_tokens(system, role),
    )
    return resp.choices[0].message.content.strip()


def _call_anthropic(system: str, user: str, model: str, role: str = "") -> str:
    import anthropic
    client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
                                 timeout=LLM_TIMEOUT_SECONDS, max_retries=1)
    resp = client.messages.create(
        model=model or "claude-sonnet-4-5",
        max_tokens=_role_max_tokens(system, role),
        system=system,
        messages=[{"role": "user", "content": user}],
        temperature=0.3,
    )
    return resp.content[0].text.strip()


def _call_oci(system: str, user: str, model: str, role: str = "") -> str:
    """OCI Generative AI (Cohere / Llama via OCI SDK)."""
    try:
        import oci
        from oci.generative_ai_inference import GenerativeAiInferenceClient
        from oci.generative_ai_inference.models import (
            ChatDetails, UserMessage, SystemMessage,
            GenericChatRequest, OnDemandServingMode,
        )
        config     = oci.config.from_file()
        client_oci = GenerativeAiInferenceClient(config)
        request    = ChatDetails(
            compartment_id=os.environ.get("OCI_COMPARTMENT_ID", ""),
            serving_mode=OnDemandServingMode(model_id=model or "cohere.command-r-plus"),
            chat_request=GenericChatRequest(
                api_format=GenericChatRequest.API_FORMAT_GENERIC,
                messages=[
                    SystemMessage(role="SYSTEM", content=[{"type": "TEXT", "text": system}]),
                    UserMessage(role="USER",   content=[{"type": "TEXT", "text": user}]),
                ],
                max_tokens=_role_max_tokens(system, role),
                temperature=0.3,
            )
        )
        resp = client_oci.chat(request)
        return resp.data.chat_response.choices[0].message.content[0].text.strip()
    except Exception as e:
        raise RuntimeError(f"OCI LLM call failed: {e}") from e


def _call_groq(system: str, user: str, model: str, role: str = "") -> str:
    # Groq's OpenAI-compatible endpoint, same as core/test_generator.py —
    # the separate `groq` SDK isn't in requirements.txt.
    from openai import OpenAI
    client = OpenAI(api_key=os.environ.get("GROQ_API_KEY", ""), base_url="https://api.groq.com/openai/v1",
                    timeout=LLM_TIMEOUT_SECONDS, max_retries=1)
    resp = client.chat.completions.create(
        model=model or "openai/gpt-oss-120b",
        messages=[
            {"role": "system", "content": system},
            {"role": "user",   "content": user},
        ],
        temperature=0.3,
        max_tokens=_role_max_tokens(system, role),
    )
    return resp.choices[0].message.content.strip()


def _call_gemini(system: str, user: str, model: str, role: str = "") -> str:
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=os.environ.get("GOOGLE_API_KEY", ""))
    model_name = model or "gemini-2.5-flash"
    config_kwargs = dict(
        system_instruction=system,
        max_output_tokens=max(_role_max_tokens(system, role), 16000),
    )
    if "2.5" in model_name:
        config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
    resp = client.models.generate_content(
        model=model_name,
        contents=user,
        config=types.GenerateContentConfig(**config_kwargs),
    )
    if resp.text is not None:
        return resp.text.strip()
    for candidate in (resp.candidates or []):
        parts = getattr(getattr(candidate, "content", None), "parts", None) or []
        for part in parts:
            if getattr(part, "text", None):
                return part.text.strip()
    raise RuntimeError("Gemini returned an empty response")


def _call_openrouter(system: str, user: str, model: str, role: str = "") -> str:
    """OpenRouter uses the OpenAI-compatible API."""
    from openai import OpenAI
    client = OpenAI(
        api_key=os.environ.get("OPENROUTER_API_KEY", ""),
        base_url="https://openrouter.ai/api/v1",
        timeout=LLM_TIMEOUT_SECONDS, max_retries=1,
    )
    resp = client.chat.completions.create(
        model=model or "openai/gpt-4o-mini",
        messages=[
            {"role": "system", "content": system},
            {"role": "user",   "content": user},
        ],
        temperature=0.3,
        max_tokens=_role_max_tokens(system, role),
    )
    return resp.choices[0].message.content.strip()


def _call_together(system: str, user: str, model: str, role: str = "") -> str:
    """Together AI uses the OpenAI-compatible API."""
    from openai import OpenAI
    client = OpenAI(
        api_key=os.environ.get("TOGETHER_API_KEY", ""),
        base_url="https://api.together.xyz/v1",
        timeout=LLM_TIMEOUT_SECONDS, max_retries=1,
    )
    resp = client.chat.completions.create(
        model=model or "meta-llama/Llama-3-70b-chat-hf",
        messages=[
            {"role": "system", "content": system},
            {"role": "user",   "content": user},
        ],
        temperature=0.3,
        max_tokens=_role_max_tokens(system, role),
    )
    return resp.choices[0].message.content.strip()


def _call_cerebras(system: str, user: str, model: str, role: str = "") -> str:
    """Cerebras uses the OpenAI-compatible API.

    Review fix: this took (system, user, model) but _call_llm dispatches it with
    a 4th `role` argument and the body reads `role` — so the provider could never
    be used (TypeError on every call, then NameError had it been reached)."""
    from openai import OpenAI
    client = OpenAI(
        api_key=os.environ.get("CEREBRAS_API_KEY", ""),
        base_url="https://api.cerebras.ai/v1",
        timeout=LLM_TIMEOUT_SECONDS, max_retries=1,
    )
    resp = client.chat.completions.create(
        model=model or "llama3.1-70b",
        messages=[
            {"role": "system", "content": system},
            {"role": "user",   "content": user},
        ],
        temperature=0.3,
        max_tokens=_role_max_tokens(system, role),
    )
    return resp.choices[0].message.content.strip()


def _call_llm(system: str, user: str, provider: str, model: str, role: str = "") -> str:
    """Dispatch LLM call to the right provider, with automatic billing-error fallback."""
    def _try(p: str, m: str) -> str:
        if p == "openai":
            return _call_openai(system, user, m or DEFAULT_LLM_MODEL, role)
        if p == "anthropic":
            return _call_anthropic(system, user, m, role)
        if p == "groq":
            return _call_groq(system, user, m, role)
        if p == "gemini":
            return _call_gemini(system, user, m, role)
        if p == "openrouter":
            return _call_openrouter(system, user, m, role)
        if p == "together":
            return _call_together(system, user, m, role)
        if p == "cerebras":
            return _call_cerebras(system, user, m, role)
        if p == "oci":
            return _call_oci(system, user, m, role)
        raise ValueError(f"Unknown LLM provider: {p}")

    # VAPT-021: Copilot answers count against MAX_DAILY_COST_USD like every
    # other model call: refused when the day's spend has reached the cap, and
    # recorded afterwards (estimated from text size).
    from core.cost_tracker import cost_tracker, CostLimitError, DailyBudgetExhausted
    _reason = cost_tracker.budget_exhausted()
    if _reason:
        raise DailyBudgetExhausted(_reason)

    def _record(p: str, m: str, answer: str) -> None:
        try:
            cost_tracker.record_llm_call(
                p, m or "", input_tokens=(len(system or "") + len(user or "")) // 4,
                output_tokens=len(answer or "") // 4, call_purpose="copilot_answer", job_type="copilot")
        except Exception:
            logger.debug("copilot usage not recorded", exc_info=True)

    try:
        _answer = _try(provider, model)
        _record(provider, model, _answer)
        return _answer
    except CostLimitError:
        raise
    except Exception as first_err:
        if not _is_billing_error(first_err):
            raise

        # Billing/quota error — try remaining providers in fallback order
        logger.warning("Provider '%s' billing/quota error — trying fallbacks. Error: %s", provider, first_err)
        for fallback in _FALLBACK_ORDER:
            if fallback == provider or not _has_key(fallback):
                continue
            try:
                logger.info("Copilot: retrying with provider '%s'", fallback)
                result = _try(fallback, _MODEL_DEFAULTS[fallback])
                logger.info("Copilot: fallback to '%s' succeeded", fallback)
                _record(fallback, _MODEL_DEFAULTS[fallback], result)
                return result
            except Exception as fallback_err:
                logger.warning("Fallback provider '%s' also failed: %s", fallback, fallback_err)
                continue

        raise RuntimeError(
            f"All providers exhausted. Original error ({provider}): {first_err}"
        ) from first_err


# ── Module detection (reuse youtube ingester logic) ───────────────────────────

def _detect_module(text: str) -> str:
    """Detect Oracle module from question text."""
    try:
        from core.copilot.ingestion.youtube_ingester import detect_module
        return detect_module(text)
    except Exception:
        return "GENERAL"


def _detect_ui_preference(text: str) -> str:
    """Detect if user is asking about Redwood or Classic UI."""
    text_lower = text.lower()
    if any(kw in text_lower for kw in ["redwood", "new ui", "new interface"]):
        return "redwood"
    if any(kw in text_lower for kw in ["classic", "old ui", "old interface", "adf"]):
        return "classic"
    return "redwood"  # Default: prefer Redwood answers


# ── Redwood specificity extraction ───────────────────────────────────────────

def _extract_redwood_specifics(chunks: list[dict]) -> str:
    """
    Pull Redwood-specific UI details (panel names, button labels, layout notes)
    from chunks tagged ui_type=redwood and return a formatted block that is
    injected into the user prompt so the LLM cites exact UI terms.
    Returns empty string if no Redwood chunks are found.
    """
    redwood_chunks = [
        c for c in chunks
        if c.get("metadata", {}).get("ui_type") == "redwood"
    ]
    if not redwood_chunks:
        return ""

    sections = []
    for c in redwood_chunks[:4]:
        text  = c.get("text", "").strip()
        meta  = c.get("metadata", {})
        title = meta.get("title", "")
        if not text:
            continue
        header = f"[Redwood UI — {title}]" if title else "[Redwood UI]"
        sections.append(f"{header}\n{text[:600]}")

    if not sections:
        return ""

    return (
        "\n\n🔷 REDWOOD UI SPECIFICS — use the exact panel names, button labels, "
        "and layout terms from these excerpts in your answer:\n\n"
        + "\n\n".join(sections)
    )


# ── Source deduplication and formatting ───────────────────────────────────────

def _public_url(url: str) -> str:
    """Only http(s) URLs may be shown as a citation link. Chunks ingested from
    customer uploads used to carry the SERVER-SIDE file path in `url`, which
    then appeared in the answer's Sources list."""
    from core.copilot.rag.role_prompts import public_url
    return public_url(url)


def _build_sources(chunks: list[dict], rag_active: bool = True) -> list[dict]:
    """Extract unique sources from retrieved chunks for citation.

    Review fix (honesty): this used to ALWAYS return at least one entry —
    "Oracle Fusion Knowledge Base (indexed)" when retrieval found nothing, or
    "Oracle Fusion model training knowledge" when it was not run — so an answer
    produced from zero retrieved documents still carried a Sources list that
    read as if it were grounded. It now returns exactly the real provenance of
    the chunks the model was shown, and [] when there is none. Each source
    carries `n`, its position in the numbered context block the model saw
    (role_prompts.format_chunks_as_context uses the same ordering), so
    inline [n] citations in the answer map to the entry listed here.
    `rag_active` is kept for call compatibility and no longer changes the result.
    """
    from core.copilot.rag.role_prompts import source_key
    seen  = set()
    srcs  = []
    for chunk in chunks:
        meta    = chunk.get("metadata", {}) or {}
        key = source_key(chunk)
        if not key:
            continue
        if key in seen:
            continue
        seen.add(key)
        url   = _public_url(meta.get("url", ""))
        title = meta.get("title", "")
        srcs.append({
            "n":        len(srcs) + 1,
            "url":      url,
            "title":    title or (url[:60] if url else "Oracle Fusion Knowledge Base"),
            "module":   meta.get("module", ""),
            "ui_type":  meta.get("ui_type", ""),
            "src_type": meta.get("source_type", ""),
        })

    return srcs[:5]


# Plain bold text + a rule: the portal's chat renderer (_cpRenderMarkdown) has no
# blockquote support, so a leading "> " would show up literally.
_UNGROUNDED_BANNER = (
    "⚠️ **No approved source matched this question.** The answer below is general guidance from "
    "the language model, not taken from the indexed Oracle knowledge base — treat it as unverified "
    "and confirm it in your Oracle environment or Oracle's documentation before relying on it.\n\n---\n\n"
)

_UNGROUNDED_RETRIEVAL_FAILED_BANNER = (
    "⚠️ **The knowledge base could not be searched just now**, so this answer is not backed by any "
    "source. It is general guidance from the language model — treat it as unverified, or try again shortly.\n\n---\n\n"
)


def _append_source_citations(answer: str, sources: list[dict]) -> str:
    """
    Append a 📚 Sources section to the end of the answer text.
    Format: bullet list, one entry per source, [title] — [url] when URL available.
    Renders correctly with _cpRenderMarkdown (links + hr + bullets all supported).
    With no sources nothing is appended — an empty "Sources" list would suggest
    a grounding that does not exist (the ungrounded banner says so instead).
    """
    if not sources:
        return answer
    lines = []
    for s in sources:
        title = s.get("title") or "Oracle Fusion Knowledge Base"
        url   = s.get("url", "")
        tag   = f"**[{s['n']}]** " if s.get("n") else ""
        if url:
            lines.append(f"- 📚 {tag}[{title}]({url})")
        else:
            lines.append(f"- 📚 {tag}{title}")
    return answer.rstrip() + "\n\n---\n**📚 Sources:**\n" + "\n".join(lines)


def _extract_suggestions(raw_answer: str) -> tuple[str, list[str]]:
    """
    Parse and strip the FOLLOW_UP_QUESTIONS block the LLM appends.
    Returns (clean_answer_without_block, [q1, q2, q3]).
    """
    import re
    marker = "FOLLOW_UP_QUESTIONS:"
    idx = raw_answer.rfind(marker)
    if idx == -1:
        return raw_answer, []
    block   = raw_answer[idx + len(marker):]
    clean   = raw_answer[:idx].rstrip()
    questions = re.findall(r'^\d+\.\s+(.+)$', block, re.MULTILINE)
    return clean, [q.strip() for q in questions[:3]]


_SUGGESTIONS_INSTRUCTION = """\n\n---\nAt the very end of your response (after all content), \
append this block with exactly 3 relevant follow-up questions a consultant or user might ask next \
about the same Oracle Fusion topic. Make them specific, actionable, and different from each other.\n\
FOLLOW_UP_QUESTIONS:\n1. [first follow-up question]\n2. [second follow-up question]\n\
3. [third follow-up question]\n"""


# ── Main answer_query function ────────────────────────────────────────────────

def _supplement_with_functional_pack(question: str, chunks: list, module: str, limit: int = 3) -> list:
    """Append verified Core HR pack quotes (core/oracle_functional_pack.py) after the vector hits.

    The pack's chapters are not in the vector store, so vector retrieval alone cannot ground Core HR functional questions
    (retrieval-only benchmark, dev split: 0/5 before this). Hits are verbatim Oracle quotes with URLs, appended AFTER the vector
    results (never displacing them) and only for questions that name Core HR concepts. Off with ENABLE_FUNCTIONAL_PACK=false."""
    if os.environ.get("ENABLE_FUNCTIONAL_PACK", "true").strip().lower() in ("0", "false", "no", "off"):
        return chunks
    try:
        from core.knowledge_service import resolve_module
        from core.oracle_functional_pack import search as pack_search
        _, pillar = resolve_module(module) if module and module != "GENERAL" else (None, None)
        extra = pack_search(question, k=limit, pillar=pillar)
    except Exception as e:  # supplementary: never blocks an answer, but the failure is logged
        logger.warning("Functional pack lookup failed: %s", e)
        return chunks
    return list(chunks) + extra[:limit]


_CORE_HR_NOTICE = ("ℹ️ **Core HR reference not available in this environment.** This answer uses the document index only, "
                   "without the verified Core HR functional reference.\n\n---\n\n")


def capability_notice(question: str, module: str = "") -> str:
    """Plain notice when a capability this question would normally use is unavailable here; empty otherwise. Never raises."""
    try:
        from core.knowledge_assets import capability_status
        from core.knowledge_service import resolve_module
        from core.oracle_functional_pack import is_core_hr_question
        _, pillar = resolve_module(module) if module and module != "GENERAL" else (None, None)
        if is_core_hr_question(question, pillar) and (capability_status("core_hr_grounding") or {}).get("state") != "available":
            return _CORE_HR_NOTICE
    except Exception as e:
        logger.warning("Capability notice check failed: %s", e)
    return ""


_OVERRETRIEVE = 3  # candidates fetched per slot; applicability re-ranking then trims back to n_chunks (never drops on its own)


def _apply_applicability(chunks: list, question: str, module: str, n_chunks: int) -> list:
    """Demote release-mismatched and off-family chunks (never exclude), then trim. Falls back to plain trimming on any error."""
    try:
        from core.copilot.rag.applicability import rerank
        return rerank(chunks, question, module=module if module != "GENERAL" else "", n=n_chunks)
    except Exception as e:  # noqa: BLE001 - re-ranking is an improvement, never a reason to fail retrieval
        logger.warning("applicability re-ranking skipped: %s", e)
        return chunks[:n_chunks]


def answer_query(
    question:       str,
    role:           str   = "functional_consultant",
    project_id:     Optional[int]  = None,
    module_hint:    Optional[str]  = None,
    provider:       str   = DEFAULT_LLM_PROVIDER,
    model:          str   = DEFAULT_LLM_MODEL,
    n_chunks:       int   = MAX_CONTEXT_CHUNKS,
    session_context: Optional[list[dict]] = None,   # prior messages for multi-turn
) -> dict:
    """
    Full RAG pipeline. Returns:
    {
        "answer":        str,          # LLM-generated answer
        "intent":        str,          # classified intent
        "module":        str,          # detected Oracle module
        "ui_type":       str,          # "redwood" or "classic"
        "sources":       list[dict],   # cited sources
        "chunks_used":   int,          # how many chunks were retrieved
        "nav_prefix":    str,          # structured nav steps (if found)
        "provider":      str,          # which LLM was used
        "model":         str,
        "latency_ms":    int,
        "role":          str,
    }
    Raises RuntimeError on unrecoverable errors (no API key etc.).
    """
    from core.copilot.embeddings import embed_single, embeddings_available
    from core.copilot.rag.intent_classifier import classify_intent
    from core.copilot.rag.role_prompts import (
        build_system_prompt, build_user_prompt, format_chunks_as_context
    )
    from core.copilot.rag.navigation_extractor import build_navigation_prefix

    t_start = time.time()

    # Auto-resolve provider: fall back to a provider that has a key configured
    provider, model = _resolve_provider(provider, model)

    # 1. Detect module + UI preference
    module  = module_hint or _detect_module(question)
    ui_type = _detect_ui_preference(question)

    # 2. Classify intent (fast rule-based only when no LLM key for it)
    intent_result = classify_intent(question, use_llm_fallback=False)
    intent        = intent_result["intent"]

    # 3 & 4. Retrieve chunks from vector store (only if embeddings are available)
    chunks     = []
    rag_active = False
    rag_note   = ""
    retrieval_failed = False

    if embeddings_available():
        try:
            from core.copilot.vector_store import search_multi, COLLECTION_CLIENT, EmbeddingMismatchError
            from core.copilot.rag.intent_classifier import intent_to_content_type_filter

            query_embedding     = embed_single(question)
            content_type_filter = intent_to_content_type_filter(intent)
            filters             = {"content_type": content_type_filter} if content_type_filter else None

            chunks = search_multi(
                query_embedding=query_embedding,
                n_results=n_chunks * _OVERRETRIEVE,
                module_filter=module if module != "GENERAL" else None,
                prefer_redwood=(ui_type == "redwood"),
            )

            # Merge project-specific client docs if available. The caller (the
            # /api/copilot/chat route) has already verified project_id against
            # the user's visible projects — this function never accepts an
            # unverified one. No content_type filter here: customer documents
            # carry no Oracle content_type metadata, so applying the intent's
            # filter (as this used to) excluded EVERY client chunk for the four
            # intents that have one.
            if project_id:
                client_col = COLLECTION_CLIENT.format(project_id=project_id)
                try:
                    from core.copilot.vector_store import search
                    client_chunks = search(client_col, query_embedding, n_results=4)
                    for c in client_chunks:
                        c["_source_collection"] = f"client_{project_id}"
                        c["distance"] *= 0.6
                    chunks.extend(client_chunks)
                    chunks.sort(key=lambda x: x["distance"])
                    chunks = chunks[:n_chunks]
                except EmbeddingMismatchError:
                    raise
                except Exception as client_err:
                    logger.warning("Project document search failed for project %s: %s", project_id, client_err)

            chunks = _apply_applicability(chunks, question, module, n_chunks)
            chunks = _supplement_with_functional_pack(question, chunks, module)
            rag_active = True
            if len(chunks) < MIN_CHUNKS_WARNING:
                logger.warning(
                    "Low chunk count (%d) for question: '%s...' (intent=%s, module=%s)",
                    len(chunks), question[:60], intent, module,
                )
        except Exception as emb_err:
            logger.warning("Embedding/vector search failed, using LLM-only mode: %s", emb_err)
            rag_note = "_llm_only"
            retrieval_failed = True  # includes EmbeddingMismatchError (ADR-099): reported, never shown as "no sources"
    else:
        # No OPENAI_API_KEY — run in LLM-only mode using the model's training knowledge
        logger.info("Embeddings unavailable (no OPENAI_API_KEY) — LLM-only mode for copilot")
        rag_note = "_llm_only"

    # 5. Build navigation prefix (only meaningful when RAG found Redwood chunks)
    nav_prefix = build_navigation_prefix(chunks, question) if rag_active else ""

    # 6. Format context
    grounded = bool(rag_active and chunks)
    if grounded:
        context = format_chunks_as_context(chunks)
    else:
        # Nothing was retrieved. Say so to the model in plain terms and forbid
        # the specifics it cannot know — an exact menu path, task or field name
        # invented here is precisely the hallucination this product exists to
        # prevent. (The answer also gets a visible ungrounded banner below.)
        context = (
            "NO APPROVED SOURCE MATCHED THIS QUESTION. Do not present anything as taken from "
            "Oracle documentation or from this knowledge base. You may give brief, general "
            "guidance from your own knowledge, but do NOT state exact navigation paths, task "
            "names, field names, role names or setup values; where those matter say "
            "'verify in your Oracle Fusion environment'."
        )

    # 6b. Cross-feature signal (Phase 4c of the knowledge-layer plan,
    # .claude/plans/crystalline-drifting-sloth.md) — purely additive
    # groundwork: if Release Impact Analyzer already flagged this module as
    # High/Critical severity, surface that alongside the retrieved chunks so
    # Copilot can answer questions spanning what the other three features
    # already grounded (Phases 1-3), without duplicating the RAG stack or
    # touching the existing retrieval path above. Fails silently — this is
    # a supplementary signal, never a required dependency for Copilot to work.
    if module and module != "GENERAL":
        try:
            from core.cross_feature_signals import get_pending_high_severity_changes, format_banner
            _signals = get_pending_high_severity_changes(module)
            _banner = format_banner(_signals)
            if _banner:
                context += f"\n\nCROSS-FEATURE SIGNAL (from Release Impact Analyzer): {_banner}"
        except Exception as e:
            logger.debug("Cross-feature signal lookup unavailable for copilot: %s", e)

    # 7. Build prompts (inject Redwood specifics when available). The mandatory
    # navigation-card format is only requested when there are sources to draw the
    # path from; without any it pushes the model to fabricate a plausible path.
    system_prompt    = build_system_prompt(role=role, module=module, ui_type=ui_type,
                                           intent=intent if grounded else "")
    redwood_block    = _extract_redwood_specifics(chunks) if rag_active else ""
    user_prompt      = build_user_prompt(context=context, question=question)
    if redwood_block:
        user_prompt += redwood_block

    # If session_context exists, include last 2 turns (truncated) to save tokens
    if session_context:
        history_text = "\n".join(
            f"{m['role'].upper()}: {m['content'][:150]}" for m in session_context[-2:]
        )
        user_prompt = f"Prior context:\n{history_text}\n\n{user_prompt}"

    # Append follow-up question request (suggestions come back in the raw answer and are parsed out)
    user_prompt += _SUGGESTIONS_INSTRUCTION

    # 8. LLM call
    try:
        raw_answer = _call_llm(system=system_prompt, user=user_prompt, provider=provider, model=model, role=role)
    except Exception as e:
        from core.cost_tracker import CostLimitError as _CLE
        if isinstance(e, _CLE):
            raise
        logger.error("LLM call failed (provider=%s, model=%s): %s", provider, model, e)
        raise RuntimeError(f"LLM call failed: {e}") from e

    # Extract follow-up suggestions before any further processing
    raw_answer_clean, suggested_questions = _extract_suggestions(raw_answer)

    # Prepend structured navigation if found
    answer = (nav_prefix + raw_answer_clean).strip()
    _cap_notice = capability_notice(question, module)

    # 9. Build sources list and append inline citations to answer. Citations
    # are exactly the provenance of the chunks the model was shown — none are
    # invented when nothing was retrieved; the answer says so instead.
    sources = _build_sources(chunks, rag_active=rag_active)
    answer  = _append_source_citations(answer, sources)
    if grounded:
        grounding_status = "grounded"
    else:
        grounding_status = "retrieval_failed" if retrieval_failed else "no_sources_found"
        answer = (_UNGROUNDED_RETRIEVAL_FAILED_BANNER if retrieval_failed else _UNGROUNDED_BANNER) + answer
    answer = _cap_notice + answer

    latency = int((time.time() - t_start) * 1000)
    logger.info(
        "answer_query: intent=%s module=%s ui=%s chunks=%d latency=%dms provider=%s suggestions=%d",
        intent, module, ui_type, len(chunks), latency, provider, len(suggested_questions),
    )

    return {
        "answer":              answer,
        "intent":              intent,
        "module":              module,
        "ui_type":             ui_type,
        "sources":             sources,
        "chunks_used":         len(chunks),
        "nav_prefix":          nav_prefix,
        "provider":            provider,
        "model":               model,
        "latency_ms":          latency,
        "role":                role,
        "rag_active":          rag_active,
        "grounded":            grounded,
        "grounding_status":    grounding_status,   # grounded | no_sources_found | retrieval_failed
        "capability_notice":   _cap_notice.strip(),
        "suggested_questions": suggested_questions,
    }


# ── Streaming variant ─────────────────────────────────────────────────────────

def answer_query_stream(
    question:    str,
    role:        str = "functional_consultant",
    project_id:  Optional[int] = None,
    module_hint: Optional[str] = None,
    provider:    str = DEFAULT_LLM_PROVIDER,
    model:       str = DEFAULT_LLM_MODEL,
    session_context: Optional[list[dict]] = None,
):
    """
    Generator that yields answer tokens as they stream from the LLM.
    First yields a JSON metadata dict (intent, module, sources), then text tokens.
    Supports OpenAI streaming; falls back to non-streaming for other providers.
    """
    import json as _json

    from core.copilot.embeddings import embed_single
    from core.copilot.vector_store import search_multi
    from core.copilot.rag.intent_classifier import classify_intent
    from core.copilot.rag.role_prompts import (
        build_system_prompt, build_user_prompt, format_chunks_as_context
    )
    from core.copilot.rag.navigation_extractor import build_navigation_prefix

    module        = module_hint or _detect_module(question)
    ui_type       = _detect_ui_preference(question)
    intent_result = classify_intent(question, use_llm_fallback=False)  # fast for streaming
    intent        = intent_result["intent"]
    query_emb     = embed_single(question)

    chunks = search_multi(
        query_embedding=query_emb,
        n_results=MAX_CONTEXT_CHUNKS * _OVERRETRIEVE,
        module_filter=module if module != "GENERAL" else None,
        prefer_redwood=(ui_type == "redwood"),
    )

    chunks        = _apply_applicability(chunks, question, module, MAX_CONTEXT_CHUNKS)
    chunks        = _supplement_with_functional_pack(question, chunks, module)
    nav_prefix    = build_navigation_prefix(chunks, question)
    context       = format_chunks_as_context(chunks)
    system_prompt = build_system_prompt(role=role, module=module, ui_type=ui_type, intent=intent)
    redwood_block = _extract_redwood_specifics(chunks)
    user_prompt   = build_user_prompt(context=context, question=question)
    if redwood_block:
        user_prompt += redwood_block

    if session_context:
        history_text = "\n".join(
            f"{m['role'].upper()}: {m['content']}" for m in session_context[-4:]
        )
        user_prompt = f"Previous conversation:\n{history_text}\n\n{user_prompt}"

    user_prompt += _SUGGESTIONS_INSTRUCTION

    sources = _build_sources(chunks, rag_active=True)

    # Yield metadata block first
    meta = {
        "__meta__": True,
        "intent":   intent,
        "module":   module,
        "ui_type":  ui_type,
        "sources":  sources,
    }
    yield _json.dumps(meta) + "\n"

    _cap_notice = capability_notice(question, module)
    if _cap_notice:
        yield _cap_notice
    # Yield nav prefix if present
    if nav_prefix:
        yield nav_prefix

    # Stream from LLM — collect full text to parse suggestions and append citations
    if provider == "openai":
        from openai import OpenAI
        client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY", ""))
        stream = client.chat.completions.create(
            model=model or DEFAULT_LLM_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user",   "content": user_prompt},
            ],
            temperature=0.3,
            max_tokens=1800,
            stream=True,
        )
        collected = []
        for chunk in stream:
            delta = chunk.choices[0].delta.content
            if delta:
                collected.append(delta)
                yield delta
        # Post-process: strip suggestions block (already streamed, client ignores it),
        # then stream citation block
        full_text = "".join(collected)
        _, _ = _extract_suggestions(full_text)  # parsed by non-streaming path; stream shows raw
    else:
        # Non-streaming fallback — strip suggestions before streaming, then cite
        raw = _call_llm(system=system_prompt, user=user_prompt, provider=provider, model=model)
        clean, _ = _extract_suggestions(raw)
        yield clean

    # Always append source citations at end of stream
    citation_lines = []
    for s in sources:
        title = s.get("title") or "Oracle Fusion Knowledge Base"
        url   = s.get("url", "")
        citation_lines.append(f"- 📚 [{title}]({url})" if url else f"- 📚 {title}")
    yield "\n\n---\n**📚 Sources:**\n" + "\n".join(citation_lines)
