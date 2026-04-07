"""
Redwood navigation extractor for Oracle Fusion Copilot.

When a retrieved chunk contains Redwood UI navigation paths, this module
extracts them as structured steps and formats them into clear numbered
navigation instructions for the end user.

Used by the query engine when:
  - intent = "navigation"
  - ui_type context = "redwood"
  - retrieved chunks contain navigation path patterns
"""

import json
import logging
import re
from typing import Optional

logger = logging.getLogger(__name__)

# Navigation path separators
_PATH_SEPARATORS = re.compile(r"\s*[>→▶]\s*")

# Patterns that typically precede navigation paths
_NAV_LEAD_PATTERNS = [
    r"navigate\s+to\s*:?\s*(.+)",
    r"go\s+to\s*:?\s*(.+)",
    r"click\s+on\s*:?\s*(.+)",
    r"open\s*:?\s*(.+)",
    r"(home\s*[>→▶].+)",
    r"(springboard\s*[>→▶].+)",
    r"(navigator\s*[>→▶].+)",
    r"menu\s*path\s*:?\s*(.+)",
    r"path\s*:?\s*(.+)",
]

# Common Redwood work area names
_WORK_AREAS = {
    "payables",
    "receivables",
    "general ledger",
    "fixed assets",
    "cash management",
    "procurement",
    "purchasing",
    "inventory management",
    "order management",
    "human resources",
    "payroll",
    "benefits",
    "talent management",
    "projects",
    "expenses",
    "tax",
    "revenue management",
    "budgetary control",
    "financial consolidation",
    "intercompany",
}


def extract_nav_path_from_text(text: str) -> Optional[list[str]]:
    """
    Try to extract a navigation path from a text chunk.
    Returns list of navigation steps or None if not found.
    """
    text_lower = text.lower()

    # Must contain at least one path separator or navigation keyword
    has_separator = bool(_PATH_SEPARATORS.search(text_lower))
    has_nav_word  = any(
        kw in text_lower for kw in
        ["navigate to", "go to", "springboard", "work area", "home >", "home→"]
    )

    if not has_separator and not has_nav_word:
        return None

    # Try each lead pattern
    for pattern in _NAV_LEAD_PATTERNS:
        m = re.search(pattern, text_lower, re.IGNORECASE)
        if m:
            path_str = m.group(1).strip()
            # Stop at sentence boundary
            path_str = re.split(r"[.!\n]", path_str)[0].strip()
            if _PATH_SEPARATORS.search(path_str):
                steps = [s.strip() for s in _PATH_SEPARATORS.split(path_str) if s.strip()]
                if len(steps) >= 2:
                    return steps

    # Fallback: look for any X > Y > Z pattern (2+ levels)
    m = re.search(r"([\w\s]+(?:\s*[>→▶]\s*[\w\s]+){2,})", text_lower)
    if m:
        path_str = m.group(1).strip()
        steps = [s.strip() for s in _PATH_SEPARATORS.split(path_str) if s.strip()]
        if len(steps) >= 2:
            return steps

    return None


def format_navigation_steps(steps: list[str], ui_type: str = "redwood") -> str:
    """
    Format extracted navigation steps as a numbered list.
    Capitalises each step for readability.
    """
    if not steps:
        return ""

    ui_label = "Redwood" if ui_type == "redwood" else "Classic"
    lines    = [f"**{ui_label} Navigation Path:**\n"]
    for i, step in enumerate(steps, 1):
        lines.append(f"{i}. {step.title()}")
    return "\n".join(lines)


def extract_redwood_steps_from_chunks(chunks: list[dict]) -> Optional[str]:
    """
    Scan retrieved chunks for Redwood navigation paths.
    Returns formatted navigation string if found, else None.

    Prioritises chunks with ui_type=redwood metadata and lower distances.
    """
    # Sort: Redwood chunks first, then by distance
    redwood_chunks = [c for c in chunks if c.get("metadata", {}).get("ui_type") == "redwood"]
    other_chunks   = [c for c in chunks if c not in redwood_chunks]
    ordered        = redwood_chunks + other_chunks

    for chunk in ordered:
        text = chunk.get("text", "")

        # If metadata contains pre-extracted navigation JSON (from youtube ingester)
        meta = chunk.get("metadata", {})
        if meta.get("ui_type") == "redwood":
            try:
                nav_data = json.loads(text)
                if isinstance(nav_data, dict) and "navigation_path" in nav_data:
                    raw_path = nav_data["navigation_path"]
                    steps    = [s.strip() for s in _PATH_SEPARATORS.split(raw_path) if s.strip()]
                    if steps:
                        return format_navigation_steps(steps, "redwood")
            except (json.JSONDecodeError, TypeError):
                pass

        # Try free-text extraction
        steps = extract_nav_path_from_text(text)
        if steps:
            return format_navigation_steps(
                steps,
                ui_type=meta.get("ui_type", "classic")
            )

    return None


def is_navigation_query(question: str) -> bool:
    """Quick check: does this question primarily ask for navigation steps?"""
    q = question.lower()
    return any(phrase in q for phrase in [
        "navigate", "where is", "where do i", "how to get to",
        "how do i find", "how do i open", "how do i access",
        "where can i find", "show me the path", "what is the path",
        "menu path", "steps to", "go to",
    ])


def build_navigation_prefix(chunks: list[dict], question: str) -> str:
    """
    If the question is navigation-focused and Redwood steps are found,
    return a structured navigation block to prepend to the LLM answer.
    Otherwise return empty string.
    """
    if not is_navigation_query(question):
        return ""

    nav_str = extract_redwood_steps_from_chunks(chunks)
    if nav_str:
        return nav_str + "\n\n"
    return ""
