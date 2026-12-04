"""Read-only access to derived testing requirements (data/oracle_knowledge/testing_requirements.json, A2 step 5).

Each requirement is a fixed-template test-design statement tied to one cited Oracle premise (source URL). It is a labelled inference
("derived_test_design_inference"): it says what a test should cover given the cited fact. It is not Oracle guidance, not SME-reviewed,
and an empty result means no qualifying premise, not that nothing needs testing. Controlled dataset: absent in shared environments.
"""
from __future__ import annotations

import json
from typing import Optional

from core import knowledge_assets

LABEL = "derived_test_design_inference"
_PATH = knowledge_assets.resolve_path("data/oracle_knowledge/testing_requirements.json")
_cache: dict = {}


def _load() -> dict:
    if "d" not in _cache:
        try:
            _cache["d"] = json.loads(_PATH.read_text(encoding="utf-8")).get("modules", {})
        except (OSError, ValueError):
            _cache["d"] = {}
    return _cache["d"]


def get_testing_requirements(module: str, canonical_module: str = "", per_type: int = 2, limit: int = 8) -> Optional[dict]:
    """Up to `limit` requirements, at most `per_type` of each type, for the module's pack (and the Core HR pack for Global Human Resources).
    None when the dataset or the module has none."""
    data = _load()
    names = {n.strip().lower() for n in (module, canonical_module) if n}
    reqs: list = []
    for key, items in data.items():
        k = key.lower()
        if k in names or (k.startswith("core hr") and names & {"global human resources", "core hr", "hcm core hr"}):
            reqs += items
    if not reqs:
        return None
    seen: dict = {}
    out = []
    for r in reqs:
        if seen.get(r["type"], 0) < per_type:
            seen[r["type"]] = seen.get(r["type"], 0) + 1
            out.append({"type": r["type"], "requirement": r["requirement"], "source_url": r["source_url"]})
        if len(out) >= limit:
            break
    return {"label": LABEL, "sme_review": "pending", "requirements": out, "available_total": len(reqs)}
