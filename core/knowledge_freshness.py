"""Release-aware freshness and incremental-update decisions for Oracle knowledge records (policy: data/oracle_knowledge/knowledge_classes.json).

Pure functions, no I/O beyond loading the policy. Ingestion or creation dates are deliberately not inputs: a record fetched yesterday from the
26B edition is a 26B record that nobody has verified for 26D. Records are plain dicts with:
  knowledge_class, release (e.g. "26D" or None), applies_to (optional list of releases), content_hash, last_verified (ISO date or None),
  evidence_class, superseded_by (optional id).
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Optional

POLICY = Path(__file__).resolve().parent.parent / "data" / "oracle_knowledge" / "knowledge_classes.json"
_EVIDENCE_RANK = {"unverified": 0, "announcement": 1, "customer_or_sme_confirmation": 2, "inspected_oracle_artifact": 3}


def load_policy() -> dict:
    return json.loads(POLICY.read_text())


def freshness(rec: dict, target_release: str, today: Optional[date] = None, policy: Optional[dict] = None) -> dict:
    """Status is one of: superseded, unknown_class, unverified, evidence_insufficient, release_mismatch, stale, current. First match wins."""
    policy = policy or load_policy()
    today = today or date.today()
    cls = policy["classes"].get(rec.get("knowledge_class", ""))
    if rec.get("superseded_by"):
        return {"status": "superseded", "reason": f"superseded by {rec['superseded_by']}"}
    if not cls:
        return {"status": "unknown_class", "reason": "knowledge_class missing or not in policy"}
    lv = rec.get("last_verified")
    if not lv:
        return {"status": "unverified", "reason": "no last_verified date (ingestion date is not verification)"}
    if _EVIDENCE_RANK.get(rec.get("evidence_class", "unverified"), 0) < _EVIDENCE_RANK[cls["min_evidence"]]:
        return {"status": "evidence_insufficient", "reason": f"class requires {cls['min_evidence']}, record has {rec.get('evidence_class', 'unverified')}"}
    if cls["release_bound"]:
        rel = (rec.get("release") or "").upper()
        applies = {r.upper() for r in rec.get("applies_to", [])} | ({rel} if rel else set())
        if target_release.upper() not in applies:
            return {"status": "release_mismatch", "reason": f"applies to {sorted(applies) or 'no release'}, target is {target_release.upper()}"}
    age = (today - date.fromisoformat(lv)).days
    if age > cls["verification_window_days"]:
        return {"status": "stale", "reason": f"verified {age} days ago, window {cls['verification_window_days']}"}
    return {"status": "current", "reason": f"verified {age} days ago"}


def plan_update(existing: Optional[dict], incoming: dict, policy: Optional[dict] = None) -> dict:
    """Decide what an incoming fetch does to the store. Returns {action, ...}. Never deletes."""
    policy = policy or load_policy()
    cls = policy["classes"].get(incoming.get("knowledge_class", ""), {})
    if existing is None:
        return {"action": "create"}
    same_release = (existing.get("release") or "") == (incoming.get("release") or "")
    if cls.get("release_bound") and not same_release:
        return {"action": "create_new_release_record", "supersede_candidate": existing.get("id"),
                "note": "prior edition kept; mark superseded_by only after the new record is verified"}
    if existing.get("content_hash") == incoming.get("content_hash"):
        return {"action": "reverify_only", "note": "same content: last_verified may be bumped by a verifier, nothing is rewritten"}
    return {"action": "update_in_place_archive_previous", "supersedes_hash": existing.get("content_hash")}
