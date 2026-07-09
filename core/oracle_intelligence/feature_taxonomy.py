"""
Feature Taxonomy — canonical Oracle feature IDs shared by release ingestion,
test generation, and impact analysis.

Problem this solves: release-change detection and test-case tagging each used
to describe the same underlying Oracle feature in their own words ("Approval
Rules Enhancement" vs "Approvals" vs "Configurable Approval Workflow"), so
matching a release change to an existing test case was pure semantic-similarity
guesswork. This module gives every feature a stable feature_id
(`<module_slug>::<feature_slug>`) that both sides register against, so the
match becomes a set lookup instead of a similarity threshold.

Persisted to data/feature_taxonomy.json:
{
  "Accounts Payable": [
    {"feature_id": "accounts_payable::invoice_approval_rules",
     "canonical_name": "Invoice Approval Rules",
     "aliases": ["Approval Rules Enhancement", "Configurable Approvals"],
     "first_seen_release": "26B"}
  ]
}
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Dict, List, Optional

_TAXONOMY_FILE = Path(__file__).parent.parent.parent / "data" / "feature_taxonomy.json"
_lock = threading.Lock()

_STOPWORDS = {
    "the", "and", "for", "with", "from", "this", "that", "into", "onto",
    "a", "an", "of", "to", "in", "on", "is", "are", "new", "now", "you",
    "can", "will", "your", "oracle", "feature", "features", "enhancement",
    "enhancements", "update", "updates", "release",
}


def _slugify(text: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return re.sub(r"_+", "_", text)


def _tokens(text: str) -> set:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {w for w in words if len(w) > 2 and w not in _STOPWORDS}


def _overlap_score(a: set, b: set) -> float:
    """Jaccard similarity (intersection / union).

    Was intersection/min(len), which merged genuinely different features that
    share only a generic prefix: 'AI Agentic App: Cost Accounting Close
    Workspace' vs 'AI Agentic App: Warehouse Operations Workspace' scored
    exactly 0.6 on {agentic, app, workspace} alone and collapsed into one
    feature_id, silently corrupting release set-diffs (confirmed in real 26B
    data, plus 'Project Proposal Generation Assistant' absorbed into 'Project
    Change Order Initiation Assistant'). Jaccard penalizes the non-shared
    distinctive tokens — the same true-alias cases still merge ('Invoice
    Approval' vs 'Invoice Approval Rules' = 0.67 ≥ 0.6) while the false
    merges drop well below threshold (warehouse-vs-cost-accounting = 0.375).
    """
    if not a or not b:
        return 0.0
    inter = len(a & b)
    return inter / max(1, len(a | b))


def _containment_score(text_tokens: set, candidate_tokens: set) -> float:
    """Asymmetric: what fraction of candidate_tokens' distinctive vocabulary
    is covered by text_tokens. This is the right metric for match() — a long
    free-text probe (e.g. a test case name + process fields) against a short,
    specific feature name — where Jaccard wrongly sinks a real match below
    threshold. Code-review regression (2026-07-09): _overlap_score's switch
    to Jaccard was correct for register()'s short-name-vs-short-name dedup,
    but match() reuses the same function for a structurally different
    comparison. Worked example: an 8-token probe whose 3 shared words are
    the ENTIRE distinctive vocabulary of a 5-token candidate scored 0.3 under
    Jaccard (3/10, sunk by the probe's other 5 unrelated tokens) — below the
    0.5 default threshold — versus 0.6 (3/5) under containment, correctly
    reflecting that the candidate feature is fully described within the probe.
    """
    if not text_tokens or not candidate_tokens:
        return 0.0
    inter = len(text_tokens & candidate_tokens)
    return inter / len(candidate_tokens)


class FeatureTaxonomy:
    """Loads the taxonomy once per process; writes are locked + atomic."""

    _cache: Optional[Dict[str, list]] = None

    def __init__(self):
        if FeatureTaxonomy._cache is None:
            FeatureTaxonomy._cache = self._load()
        self._data = FeatureTaxonomy._cache

    def _load(self) -> Dict[str, list]:
        if _TAXONOMY_FILE.exists():
            try:
                return json.loads(_TAXONOMY_FILE.read_text())
            except Exception:
                return {}
        return {}

    def _save(self) -> None:
        _TAXONOMY_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _TAXONOMY_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2))
        tmp.replace(_TAXONOMY_FILE)

    def register(self, module: str, feature_name: str, release: str = "") -> str:
        """Return the canonical feature_id for feature_name under module,
        reusing an existing entry (via token-overlap match) when one is
        close enough, otherwise creating a new one."""
        module = (module or "Other").strip()
        feature_name = (feature_name or "").strip()
        if not feature_name:
            return ""

        with _lock:
            entries = self._data.setdefault(module, [])
            name_tokens = _tokens(feature_name)

            best = None
            best_score = 0.0
            for entry in entries:
                candidate_tokens = _tokens(entry["canonical_name"]) | {
                    t for alias in entry.get("aliases", []) for t in _tokens(alias)
                }
                score = _overlap_score(name_tokens, candidate_tokens)
                if score > best_score:
                    best_score = score
                    best = entry

            if best is not None and best_score >= 0.6:
                if feature_name != best["canonical_name"] and feature_name not in best.get("aliases", []):
                    best.setdefault("aliases", []).append(feature_name)
                    self._save()
                return best["feature_id"]

            feature_id = f"{_slugify(module)}::{_slugify(feature_name)}"
            entries.append({
                "feature_id": feature_id,
                "canonical_name": feature_name,
                "aliases": [],
                "first_seen_release": release,
            })
            self._save()
            return feature_id

    def match(self, module: str, text: str, min_score: float = 0.5) -> Optional[str]:
        """Best-effort lookup of an existing feature_id for free text
        (e.g. a test case name/steps or a requirement description).
        Never creates a new entry — returns None if nothing matches well."""
        module = (module or "Other").strip()
        entries = self._data.get(module, [])
        if not entries:
            return None
        text_tokens = _tokens(text or "")
        if not text_tokens:
            return None

        best = None
        best_score = 0.0
        for entry in entries:
            candidate_tokens = _tokens(entry["canonical_name"]) | {
                t for alias in entry.get("aliases", []) for t in _tokens(alias)
            }
            score = _containment_score(text_tokens, candidate_tokens)
            if score > best_score:
                best_score = score
                best = entry

        if best is not None and best_score >= min_score:
            return best["feature_id"]
        return None

    def get_module_features(self, module: str) -> List[dict]:
        return list(self._data.get(module, []))
