"""
Cross-Feature Signals — Phase 4b of the knowledge-layer plan
(.claude/plans/crystalline-drifting-sloth.md).

Once Release Impact Analyzer, Config Workbook Reviewer, Test Case Generator,
and FDD Generator all resolve module names against the same
data/entity_registry.json vocabulary (Phases 1-3), a release change flagged
by one feature and a workbook reviewed by another become comparable for the
first time — same module names, no ad hoc string matching required.

This module does ONE thing: given a module (and optionally a release), look
up whether a recent Release Impact Analyzer run flagged that module as
High/Critical severity. No new storage — reuses core/knowledge_base.py's
existing impact_analysis entries (already saved on every completed impact
analysis via KnowledgeBase.save_impact_analysis).

Deliberately narrow: this is a lookup, not a subscription/notification
system, and not a merge of the two features' data models. Consuming
features (e.g. Config Workbook Reviewer) call get_pending_high_severity_changes()
and decide what to do with the result themselves.
"""
from __future__ import annotations

import logging
import time
from typing import Optional

logger = logging.getLogger(__name__)

# Every call re-read and re-parsed the entire impact_analysis KB directory
# from disk (80+ files today, append-only growth) — this is called on every
# Config Workbook Reviewer run and every module-scoped Copilot query, with no
# caching anywhere in the path (code-review finding, 2026-07-09). The KB is
# append-only within a session, so a short TTL cache keyed by the same
# (module, release) lookup this function already does is safe: a fresh impact
# analysis becomes visible to this signal within _CACHE_TTL_SECONDS instead of
# instantly, which is an acceptable tradeoff for a supplementary cross-feature
# hint, not a required dependency.
_CACHE_TTL_SECONDS = 120
_entries_cache: dict = {}  # (lookup_module, release) -> (entries, cached_at)


def get_pending_high_severity_changes(module: str, release: Optional[str] = None, max_results: int = 3) -> list:
    """
    Look up recent Release Impact Analyzer findings for `module` at
    High/Critical severity.

    Returns a list of dicts:
      {"release": str, "severity": str, "description": str, "analyzed_at": str, "kb_id": str}
    Empty list if nothing found, KB unavailable, or module doesn't resolve —
    never raises (this is a supplementary signal, not a required dependency).
    """
    if not module:
        return []
    try:
        from core.knowledge_base import KnowledgeBase
        from core.knowledge_service import resolve_module
    except Exception as e:
        logger.debug("[CrossFeatureSignals] Dependencies unavailable: %s", e)
        return []

    canonical_module, _pillar = resolve_module(module)
    lookup_module = canonical_module or module

    cache_key = (lookup_module, release or "")
    cached = _entries_cache.get(cache_key)
    if cached and (time.time() - cached[1]) < _CACHE_TTL_SECONDS:
        entries = cached[0]
    else:
        try:
            kb = KnowledgeBase()
            entries = kb.retrieve_impact_examples(lookup_module, release or "")
            _entries_cache[cache_key] = (entries, time.time())
        except Exception as e:
            logger.debug("[CrossFeatureSignals] KB lookup failed: %s", e)
            return []

    signals = []
    for entry in entries:
        entry_release = entry.get("meta", {}).get("oracle_release", "")
        if release and entry_release and entry_release.upper() != release.upper():
            continue
        for m in entry.get("impacted_modules", []):
            mod_name = (m.get("module_name") or "").strip()
            if not mod_name:
                continue
            # Compare against both the raw and canonical-resolved module name —
            # the stored finding's module_name is whatever the LLM emitted,
            # which may not itself be canonical.
            resolved_finding_module, _ = resolve_module(mod_name)
            if lookup_module.lower() not in (mod_name.lower(), (resolved_finding_module or "").lower()):
                continue
            if m.get("severity") not in ("High", "Critical"):
                continue
            signals.append({
                "release": entry_release,
                "severity": m.get("severity"),
                "description": m.get("impact_description") or m.get("description") or "",
                "analyzed_at": entry.get("created_at", ""),
                "kb_id": entry.get("kb_id", ""),
            })
            if len(signals) >= max_results:
                return signals
    return signals


def format_banner(signals: list) -> str:
    """Render signals as a short, human-readable banner string. Empty string
    if no signals — callers should skip rendering entirely in that case
    rather than show an empty banner."""
    if not signals:
        return ""
    top = signals[0]
    extra = f" (+{len(signals) - 1} more)" if len(signals) > 1 else ""
    return (
        f"This module has a pending {top['severity']}-severity change flagged by "
        f"Release Impact Analyzer for {top['release'] or 'an unspecified release'}{extra}: "
        f"{top['description'][:150]}"
    )
