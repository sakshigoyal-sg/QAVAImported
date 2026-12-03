"""
Intent classifier for Oracle Fusion Copilot queries.

Classifies each user question into one of five intents:
  navigation      "How do I get to X in Oracle?"
  configuration   "How do I set up / enable / configure X?"
  concept         "What is X?" / "How does X work?"
  best_practice   "What is the best way to...?"
  troubleshooting "Why is X failing / erroring / not working?"

Two-level approach:
  1. Fast rule-based classifier (keyword scoring) — used for most queries.
  2. LLM fallback — only if rule-based confidence is too low (< CONFIDENCE_THRESHOLD).

The intent influences:
  - Which ChromaDB metadata filter to apply (content_type field).
  - How the role prompt frames the answer.
  - Whether Redwood navigation extraction is triggered.
"""

import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

# ── Intent definitions ────────────────────────────────────────────────────────

INTENTS = {
    "navigation",
    "configuration",
    "concept",
    "best_practice",
    "troubleshooting",
}

DEFAULT_INTENT = "concept"

# Confidence threshold below which LLM fallback is used
CONFIDENCE_THRESHOLD = 2

# ── Keyword scoring tables ────────────────────────────────────────────────────

_NAVIGATION_KEYWORDS = [
    "navigate", "navigation", "where is", "where do i", "how to get to",
    "how do i find", "go to", "open the", "access", "menu", "path",
    "springboard", "work area", "panel", "screen", "page", "link",
    "click", "steps to open", "how to open", "where can i find",
    "locate", "find the", "menu path", "path to", "redwood", "classic ui",
    "home >", "dashboard", "steps to", "how to navigate", "how to access",
]

_CONFIGURATION_KEYWORDS = [
    "configure", "configuration", "setup", "set up", "enable", "disable",
    "profile option", "lookup", "flexfield", "value set", "parameter",
    "security role", "data role", "job role", "workflow", "approval",
    "bpm", "notification", "accounting", "subledger", "ledger setup",
    "business unit", "legal entity", "chart of accounts", "segment",
    "tax setup", "bank account", "payment term", "invoice option",
    "how to configure", "how to set", "how to enable", "how to create",
    "create a", "define a", "assign", "map",
]

_CONCEPT_KEYWORDS = [
    "what is", "what are", "explain", "definition", "describe",
    "how does", "how do", "overview", "understand", "meaning",
    "difference between", "compare", "vs", "versus", "purpose of",
    "tell me about", "what does", "why does", "when should",
    "architecture", "model", "structure", "relationship",
]

_BEST_PRACTICE_KEYWORDS = [
    "best practice", "best way", "recommend", "recommendation", "should i",
    "better approach", "optimal", "efficient", "tip", "advice", "guidance",
    "avoid", "common mistake", "pitfall", "approach", "strategy",
    "what is the right", "how should", "what should",
]

_TROUBLESHOOTING_KEYWORDS = [
    "error", "issue", "problem", "not working", "failing", "failed",
    "wrong", "incorrect", "missing", "cannot", "can't", "unable to",
    "rejected", "stuck", "blocked", "validation", "exception",
    "fix", "resolve", "troubleshoot", "debug", "investigate",
    "why is", "why does", "why am i", "getting an error",
]

# ── Rule-based classifier ─────────────────────────────────────────────────────

def _score_intent(text: str) -> dict[str, int]:
    """Return keyword match scores per intent."""
    text_lower = text.lower()
    scores: dict[str, int] = {intent: 0 for intent in INTENTS}

    for kw in _NAVIGATION_KEYWORDS:
        if kw in text_lower:
            scores["navigation"] += 1

    for kw in _CONFIGURATION_KEYWORDS:
        if kw in text_lower:
            scores["configuration"] += 1

    for kw in _CONCEPT_KEYWORDS:
        if kw in text_lower:
            scores["concept"] += 1

    for kw in _BEST_PRACTICE_KEYWORDS:
        if kw in text_lower:
            scores["best_practice"] += 1

    for kw in _TROUBLESHOOTING_KEYWORDS:
        if kw in text_lower:
            scores["troubleshooting"] += 1

    return scores


def classify_rule_based(question: str) -> tuple[str, int]:
    """
    Rule-based intent classification.
    Returns (intent, confidence_score).
    confidence_score = highest keyword match count.
    """
    scores = _score_intent(question)
    best_intent = max(scores, key=scores.get)
    best_score  = scores[best_intent]

    # Tie-break: prefer troubleshooting > configuration > navigation > concept > best_practice
    if best_score == 0:
        return DEFAULT_INTENT, 0

    # Handle ties
    top_score = max(scores.values())
    top_intents = [i for i, s in scores.items() if s == top_score]
    if len(top_intents) > 1:
        priority = ["troubleshooting", "configuration", "navigation", "concept", "best_practice"]
        for p in priority:
            if p in top_intents:
                return p, top_score

    return best_intent, best_score


def _classify_with_llm(question: str, model_provider: str = "openai") -> str:
    """
    LLM-assisted fallback classifier.
    Makes a cheap, low-token call to classify ambiguous questions.
    Returns one of the five intent strings.
    """
    prompt = (
        "Classify the following Oracle Fusion question into exactly one of these intents:\n"
        "navigation, configuration, concept, best_practice, troubleshooting\n\n"
        f"Question: {question}\n\n"
        "Reply with just the single intent word, nothing else."
    )

    try:
        from core.provider_preflight import preflight, record_usage
        preflight(model_provider, "gpt-4o-mini" if model_provider == "openai" else "claude-haiku-3-5", "intent_classification", "", prompt, 10)
        if model_provider == "openai":
            from openai import OpenAI
            client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY", ""))
            resp = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                max_tokens=10,
                temperature=0,
            )
            record_usage("openai", "gpt-4o-mini", resp, "intent_classification")
            raw = resp.choices[0].message.content.strip().lower()
        elif model_provider == "anthropic":
            import anthropic
            client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))
            resp = client.messages.create(
                model="claude-haiku-3-5",
                max_tokens=10,
                messages=[{"role": "user", "content": prompt}],
            )
            record_usage("anthropic", "claude-haiku-3-5", resp, "intent_classification")
            raw = resp.content[0].text.strip().lower()
        else:
            return DEFAULT_INTENT

        # Extract valid intent from response
        for intent in INTENTS:
            if intent in raw:
                return intent
        return DEFAULT_INTENT

    except Exception as e:
        logger.warning("LLM intent classification failed: %s", e)
        return DEFAULT_INTENT


def classify_intent(
    question: str,
    use_llm_fallback: bool = True,
    model_provider: str = "openai",
) -> dict:
    """
    Main entry point. Returns:
      {
        "intent":     str,           # one of INTENTS
        "confidence": int,           # keyword match score
        "method":     "rule"|"llm",  # which classifier was used
      }
    """
    intent, confidence = classify_rule_based(question)

    if confidence < CONFIDENCE_THRESHOLD and use_llm_fallback:
        llm_intent = _classify_with_llm(question, model_provider)
        return {
            "intent":     llm_intent,
            "confidence": confidence,
            "method":     "llm",
        }

    return {
        "intent":     intent,
        "confidence": confidence,
        "method":     "rule",
    }


def intent_to_content_type_filter(intent: str) -> Optional[str]:
    """
    Map intent → ChromaDB content_type metadata filter.
    Returns None if no specific filter should be applied.
    """
    mapping = {
        "navigation":      "navigation",
        "configuration":   "configuration",
        "troubleshooting": "troubleshooting",
        "best_practice":   "best_practice",
        # "concept" is broad — don't filter, return all
    }
    return mapping.get(intent)
