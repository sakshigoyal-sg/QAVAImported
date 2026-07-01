"""
RAG Query Rewriter — generates 3 query variants to improve retrieval recall.

Feature flag: ENABLE_QUERY_REWRITING=true (default: false)

Produces:
  1. Original query (pass-through)
  2. Keyword-expanded variant (Oracle-domain terms injected)
  3. Hypothetical answer variant (HyDE — embed the expected answer shape)

All variants are passed to the hybrid retriever; results are merged + deduped.

Interface: rewrite(query, context) → list[str]  (always >= 1 element)
"""
from __future__ import annotations

import logging
import os
import re

logger = logging.getLogger(__name__)

_ENABLED = os.environ.get("ENABLE_QUERY_REWRITING", "false").lower() in ("1", "true", "yes")

# Oracle domain keyword injections by topic signal
_DOMAIN_EXPANSIONS: dict[str, list[str]] = {
    "oic":          ["Oracle Integration Cloud", "OIC fault handling", "adapter configuration"],
    "p2p":          ["Procure-to-Pay", "purchase order", "AP invoice", "supplier"],
    "o2c":          ["Order-to-Cash", "sales order", "AR receipt", "customer"],
    "hcm":          ["Human Capital Management", "workforce", "payroll", "talent"],
    "scm":          ["Supply Chain Management", "inventory", "warehouse", "logistics"],
    "finance":      ["General Ledger", "Accounts Payable", "Accounts Receivable", "period close"],
    "security":     ["Segregation of Duties", "SoD", "Security Console", "role assignment"],
    "redwood":      ["Redwood UI", "Navigator", "Oracle Fusion UI migration"],
    "test":         ["test case", "test step", "validation", "test scenario"],
    "impact":       ["release impact", "breaking change", "deprecation", "upgrade"],
}


def _keyword_expand(query: str) -> str:
    """Inject Oracle domain terms based on detected topic signals."""
    q_lower = query.lower()
    additions: list[str] = []
    for signal, terms in _DOMAIN_EXPANSIONS.items():
        if signal in q_lower and terms[0].lower() not in q_lower:
            additions.append(terms[0])  # add primary term only to avoid bloat
    if additions:
        return f"{query} ({', '.join(additions)})"
    return query


def _hypothetical_answer(query: str) -> str:
    """
    HyDE: construct a plausible short answer whose embedding is close to
    real relevant chunks — without calling an LLM (keeps this zero-cost).
    """
    # Pattern: "How do I X" → "To X, in Oracle Fusion you navigate to..."
    q = query.strip().rstrip("?")
    if re.search(r"^how (do|can|to)", q, re.I):
        action = re.sub(r"^how (do|can) (i |you )?", "", q, flags=re.I).strip()
        return (
            f"In Oracle Fusion Cloud, to {action}, "
            "navigate via the Navigator menu to the relevant module. "
            "Ensure you have the required role assigned in Security Console."
        )
    if re.search(r"^what is|^what are", q, re.I):
        topic = re.sub(r"^what (is|are) ", "", q, flags=re.I).strip()
        return f"{topic} in Oracle Fusion Cloud refers to the capability that enables..."
    return f"In Oracle Fusion Cloud, {q} is handled through the following process:"


def rewrite(query: str, context: str = "") -> list[str]:
    """
    Return query variants for multi-perspective retrieval.

    Args:
        query:   Original user query
        context: Optional surrounding conversation context

    Returns:
        List of 1–3 query strings (first is always original)
    """
    if not _ENABLED or not query.strip():
        return [query]

    variants = [query]

    expanded = _keyword_expand(query)
    if expanded != query:
        variants.append(expanded)

    hyp = _hypothetical_answer(query)
    if hyp and hyp not in variants:
        variants.append(hyp)

    logger.debug("[QueryRewriter] %d variants: %s", len(variants), [v[:60] for v in variants])
    return variants
