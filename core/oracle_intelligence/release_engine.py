"""
Oracle Release Intelligence Engine

Provides:
  - compare_releases(v1, v2): diff two Oracle release entries in the KB/KG
  - score_upgrade_complexity(from_rel, to_rel, active_modules): readiness hint
  - get_release_timeline(): ordered release history from KG

Uses:
  - KnowledgeGraph (RELEASE + CHANGE entities)
  - KB impact_analysis entries for each release
  - Shared Services: ModelRouter, PromptStore, Telemetry (no direct LLM calls)
"""
import logging
import re
from pathlib import Path
from typing import List, Optional, Dict

from core.knowledge_graph import KnowledgeGraph, EntityType, Relation
from core.oracle_intelligence.release_delta import ReleaseDelta, ModuleDelta

logger = logging.getLogger(__name__)

# Known Oracle Cloud release ordering (oldest → newest)
RELEASE_ORDER = [
    "21A", "21B", "21C", "21D",
    "22A", "22B", "22C", "22D",
    "23A", "23B", "23C", "23D",
    "24A", "24B", "24C", "24D",
    "25A", "25B", "25C", "25D",
    "26A", "26B", "26C", "26D",
]


# VAPT-034: a release code reaches a file name (data/release_features/<code>.json)
# straight from a query string. Only YY + quarter letter is ever valid.
_RELEASE_CODE_RE = re.compile(r"^\d{2}[A-D]$")
_RELEASE_FEATURES_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "release_features"


def validate_release_code(code: str) -> str:
    """Normalised Oracle release code (e.g. "26c" -> "26C"); ValueError for
    anything else, so a caller can never build a path from untrusted text."""
    normalised = (code or "").strip().upper()
    if not _RELEASE_CODE_RE.match(normalised):
        raise ValueError(f"Not a recognised Oracle release code: {code!r} (expected e.g. 26C)")
    return normalised


class OracleReleaseIntelligence:
    """
    Structural release comparison from KB entries and the Knowledge Graph.
    Zero LLM calls — analysis is deterministic and instant.
    """

    def __init__(self, visible_project_ids: Optional[list] = ()):
        """VAPT-006: `visible_project_ids` follows
        core.scope_context.visible_project_ids(current_user) — a list for a
        tenant user (only that user's projects' KB entries/test cases plus
        shared global/infobeans content), None for a privileged caller
        (unrestricted, the app.py::_kg_for_user convention). The default, an
        empty tuple, fails closed to shared content only."""
        self._visible_project_ids = (
            None if visible_project_ids is None
            else [str(p).strip() for p in visible_project_ids if str(p).strip()]
        )
        self._kg = (KnowledgeGraph() if self._visible_project_ids is None
                    else KnowledgeGraph(visible_project_ids=self._visible_project_ids))

    # ── Public API ─────────────────────────────────────────────────────────────

    def compare_releases(self, from_release: str, to_release: str) -> ReleaseDelta:
        """
        Diff two Oracle releases. Prefers a deterministic structural diff
        (data/release_features/{release}.json, built once at ingestion time by
        release_ingester._extract_structured_features) over re-interpreting
        release-notes prose with an LLM on every comparison — structural data
        is set-diffed by feature_id, so results are stable across repeated runs
        and precise enough to map straight to existing test cases. Falls back
        to the original KB impact_analysis text-diff for any module/release
        pair where structural data hasn't been ingested yet.

        Raises ValueError for a malformed release code (VAPT-034).
        """
        from_release = validate_release_code(from_release)
        to_release = validate_release_code(to_release)
        from_data = self._load_release_data(from_release)
        to_data   = self._load_release_data(to_release)
        struct_from = self._load_structural_features(from_release)
        struct_to   = self._load_structural_features(to_release)

        def _mod_name(m):
            return m.get("module_name") or m.get("module") or ""

        from_modules = {_mod_name(m): m for m in from_data.get("impacted_modules", []) if _mod_name(m)}
        to_modules   = {_mod_name(m): m for m in to_data.get("impacted_modules", [])   if _mod_name(m)}
        regression_by_module = self._index_regression_by_module(to_data.get("regression_test_areas", []))

        deltas: List[ModuleDelta] = []

        # Modules that changed between releases
        all_modules = set(from_modules) | set(to_modules)
        for mod_name in sorted(all_modules):
            old = from_modules.get(mod_name, {})
            new = to_modules.get(mod_name, {})

            if not new:
                continue  # module dropped from new release — skip

            changes = []
            if old.get("severity") != new.get("severity") and old:
                changes.append(f"Severity changed: {old.get('severity', '?')} → {new.get('severity', '?')}")
            if new.get("key_changes"):
                changes.extend(new["key_changes"][:3])
            elif new.get("impact_description"):
                changes.append(new["impact_description"][:120])
            elif new.get("description"):
                changes.append(new["description"][:120])

            new_features = new.get("new_features", new.get("affected_features", []))
            deprecations = new.get("deprecations", []) + [
                f"Replaced by: {new.get('replaced_by')}"
                for _ in [1] if new.get("replaced_by")
            ]
            desc_text = new.get("impact_description", new.get("description", ""))
            ai_features = new.get("ai_features", []) or [
                feat.strip() for feat in desc_text.split(".")
                if any(kw in feat.lower() for kw in ["ai ", "agent", "machine learning", "anomaly", "predict", "automat"])
            ][:3]

            struct_result = self._structural_module_diff(mod_name, struct_from, struct_to)
            feature_ids: List[str] = []
            if struct_result:
                # Structural data exists for this module — it's the ground truth.
                new_features = struct_result["new_feature_names"] or new_features
                deprecations = struct_result["deprecated_feature_names"] or deprecations
                if struct_result["changed_descriptions"]:
                    changes = struct_result["changed_descriptions"] + changes
                feature_ids = struct_result["feature_ids"]

            deltas.append(ModuleDelta(
                module=mod_name,
                pillar=new.get("pillar", ""),
                changes=changes,
                severity=new.get("severity", "Medium"),
                new_features=new_features,
                deprecations=deprecations,
                ai_features=ai_features,
                impact_description=desc_text,
                opt_in_required=bool(new.get("opt_in_required", False)) or bool(struct_result and struct_result["opt_in_required"]),
                testing_recommendation=self._derive_testing_recommendation(
                    mod_name, changes, regression_by_module
                ),
                feature_ids=feature_ids,
                **self._existing_tests_for(mod_name, feature_ids),
            ))

        # New modules in to_release not in from_release
        for mod_name in set(to_modules) - set(from_modules):
            m = to_modules[mod_name]
            new_mod_changes = ["New module introduced in this release"]
            struct_result = self._structural_module_diff(mod_name, {}, struct_to)
            feature_ids = struct_result["feature_ids"] if struct_result else []
            deltas.append(ModuleDelta(
                module=mod_name,
                pillar=m.get("pillar", ""),
                changes=new_mod_changes,
                severity=m.get("severity", "Medium"),
                new_features=m.get("new_features", m.get("affected_features", [])),
                impact_description=m.get("impact_description", m.get("description", "")),
                opt_in_required=bool(m.get("opt_in_required", False)),
                testing_recommendation=self._derive_testing_recommendation(
                    mod_name, new_mod_changes, regression_by_module
                ),
                feature_ids=feature_ids,
                **self._existing_tests_for(mod_name, feature_ids),
            ))

        # AI agents
        from_ai = set(a.get("agent_name", a) if isinstance(a, dict) else a
                      for a in from_data.get("ai_capabilities", []))
        to_ai   = set(a.get("agent_name", a) if isinstance(a, dict) else a
                      for a in to_data.get("ai_capabilities", []))
        new_ai_agents = sorted(to_ai - from_ai)

        # Deprecated features
        deprecated = sorted(
            set(d for m in to_modules.values() for d in m.get("deprecations", []))
        )

        # Breaking changes (High severity changes) — previously just
        # "{module}: {first change fragment}", often a single truncated
        # sentence with no explanation of why it breaks anything or what to
        # do about it. Now includes the why (impact) and the what-to-do
        # (testing recommendation) so the line stands on its own.
        breaking = []
        for d in deltas:
            if d.severity != "High" or not d.changes:
                continue
            line = f"{d.module}: {d.changes[0]}"
            if d.impact_description and d.impact_description not in d.changes[0]:
                line += f" — Impact: {d.impact_description[:200]}"
            if d.testing_recommendation:
                line += f" — Test: {d.testing_recommendation[:200]}"
            breaking.append(line)

        complexity = self._score_complexity(deltas, breaking, new_ai_agents)

        return ReleaseDelta(
            from_release=from_release,
            to_release=to_release,
            modules=deltas,
            new_ai_agents=new_ai_agents,
            deprecated=deprecated,
            breaking_changes=breaking,
            upgrade_complexity=complexity,
            summary=self._build_summary(deltas, new_ai_agents, breaking, from_release, to_release),
        )

    def score_upgrade_complexity(
        self,
        from_release: str,
        to_release: str,
        active_modules: List[str],
    ) -> dict:
        """
        Score how complex upgrading from_release→to_release will be for a given
        set of active modules. Returns score 0–100 and per-module risk.
        """
        delta = self.compare_releases(from_release, to_release)

        active_set = {m.lower() for m in active_modules}
        module_risks = {}
        total_score = 0.0

        for md in delta.modules:
            if md.module.lower() not in active_set and active_modules:
                continue  # not active in this project
            risk = {"severity": md.severity, "changes": len(md.changes), "risk_score": 0}
            base = {"High": 30, "Medium": 15, "Low": 5}.get(md.severity, 10)
            risk["risk_score"] = min(100, base + len(md.changes) * 5 + len(md.deprecations) * 10)
            module_risks[md.module] = risk
            total_score += risk["risk_score"]

        # Normalize
        if module_risks:
            avg_risk = total_score / len(module_risks)
        else:
            avg_risk = 20.0

        complexity_label = (
            "Critical" if avg_risk >= 60 else
            "High"     if avg_risk >= 40 else
            "Medium"   if avg_risk >= 20 else
            "Low"
        )

        hops = self._release_hops(from_release, to_release)

        return {
            "from_release": from_release,
            "to_release": to_release,
            "complexity": complexity_label,
            "score": round(avg_risk, 1),
            "release_hops": hops,
            "active_modules_assessed": len(module_risks),
            "high_risk_modules": [m for m, r in module_risks.items() if r["risk_score"] >= 30],
            "module_risks": module_risks,
            "new_ai_agents": delta.new_ai_agents,
            "breaking_changes": delta.breaking_changes,
        }

    def get_release_timeline(self) -> List[dict]:
        """Return ordered list of releases found in the Knowledge Graph."""
        releases = self._kg.find_entities(EntityType.RELEASE, limit=50)
        known = {r: i for i, r in enumerate(RELEASE_ORDER)}
        releases.sort(key=lambda r: known.get(r["name"], 999))
        return [{"release": r["name"], "entity_id": r["id"], "props": r.get("props", {})}
                for r in releases]

    # ── Internal helpers ───────────────────────────────────────────────────────

    def _load_release_data(self, release: str) -> dict:
        """
        Load impact_analysis KB entry for a given release.
        Merges data from multiple KB entries if multiple exist for that release.
        """
        # VAPT-006: read through KnowledgeBase.iter_entries() so the caller's
        # scope applies (quarantined entries and other tenants' entries are
        # hidden). This used to glob every tenant's impact_analysis file.
        from core.knowledge_base import KnowledgeBase
        try:
            entries = list(KnowledgeBase().iter_entries(
                "impact_analysis", scope_project_ids=self._visible_project_ids))
        except Exception as exc:
            logger.debug("Could not load impact_analysis KB entries: %s", exc)
            return {}
        entries.sort(key=lambda e: (str(e.get("created_at", "")), str(e.get("kb_id", ""))))

        def _mod_key(m: dict) -> str:
            return (m.get("module_name") or m.get("module") or "").strip()

        merged: dict = {"impacted_modules": [], "ai_capabilities": [], "regression_test_areas": []}
        seen_modules: set = set()
        found = 0
        for entry in entries:
            try:
                entry_release = (entry.get("oracle_version") or
                                 entry.get("meta", {}).get("oracle_release") or "")
                if entry_release.upper() != release.upper():
                    continue
                found += 1
                for m in entry.get("impacted_modules", []):
                    key = _mod_key(m)
                    if not key:
                        continue
                    if key not in seen_modules:
                        seen_modules.add(key)
                        # Normalise: ensure both 'module' and 'module_name' are set
                        norm = dict(m)
                        norm.setdefault("module", key)
                        norm.setdefault("module_name", key)
                        merged["impacted_modules"].append(norm)
                for ai in entry.get("ai_capabilities", []):
                    if ai not in merged["ai_capabilities"]:
                        merged["ai_capabilities"].append(ai)
                # Needed to derive testing_recommendation per module below —
                # the impact analyzer already generates real test scope/rationale
                # per finding, this engine just wasn't reading it.
                merged["regression_test_areas"].extend(entry.get("regression_test_areas", []))
            except Exception as exc:
                logger.debug("Skipping KB entry %s: %s", entry.get("kb_id", "?"), exc)
                continue

        if not found:
            logger.debug("No KB entries found for release %s", release)
        return merged

    def _load_structural_features(self, release: str) -> Dict[str, list]:
        """Load data/release_features/{release}.json — structured feature
        records tagged with taxonomy feature_ids at ingestion time. Empty
        dict if that release hasn't gone through structured extraction yet
        (older releases, or ingestion ran without an ANTHROPIC_API_KEY)."""
        import json

        try:
            code = validate_release_code(release)
        except ValueError:
            logger.warning("Refusing structural-features lookup for malformed release %r", release)
            return {}
        base = _RELEASE_FEATURES_DIR.resolve()
        path = (base / f"{code}.json").resolve()
        if path.parent != base:  # belt and braces: never read outside data/release_features/
            return {}
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text())
            # Tolerate both shapes: the newer {"_meta": ..., "modules": {...}}
            # and the older flat {module: [features]}. If a "modules" key is
            # present, unwrap it; otherwise treat the whole dict as the flat map.
            if isinstance(data, dict) and "modules" in data:
                return data.get("modules", {})
            return data
        except Exception as exc:
            logger.debug("Could not load structural features for %s: %s", release, exc)
            return {}

    def _structural_module_diff(self, module: str, struct_from: Dict[str, list],
                                 struct_to: Dict[str, list]) -> Optional[dict]:
        """Deterministic feature_id set-diff for one module between two
        releases' structural data. Returns None if to_release has no
        structural data for this module (caller should fall back to text-diff)."""
        to_features = struct_to.get(module, [])
        if not to_features:
            return None
        from_ids = {f["feature_id"] for f in struct_from.get(module, [])}
        to_by_id = {f["feature_id"]: f for f in to_features}

        new_ids = set(to_by_id) - from_ids
        # A feature present in both releases but whose description changed —
        # surfaced as a "changed" note rather than silently dropped.
        changed_descriptions = []
        for fid in set(to_by_id) & from_ids:
            old_desc = next((f["description"] for f in struct_from.get(module, [])
                              if f["feature_id"] == fid), "")
            new_desc = to_by_id[fid]["description"]
            if old_desc and new_desc and old_desc != new_desc:
                changed_descriptions.append(f"{to_by_id[fid]['feature_name']}: {new_desc[:150]}")

        deprecated_names = [f["feature_name"] for f in to_features
                             if f.get("change_type") in ("deprecated", "removed")]

        return {
            "feature_ids": sorted(to_by_id),
            "new_feature_names": [to_by_id[fid]["feature_name"] for fid in sorted(new_ids)],
            "deprecated_feature_names": deprecated_names,
            "changed_descriptions": changed_descriptions,
            "opt_in_required": any(f.get("opt_in_required") for f in to_features),
        }

    def _existing_tests_for(self, module: str, feature_ids: List[str]) -> dict:
        """Look up existing test cases tagged with these feature_ids — this is
        what turns 'Module X changed' into 'here are the N existing tests that
        cover it' instead of a narrative recommendation. test_gap=True means
        the feature is known to have changed but no tagged test exists yet."""
        if not feature_ids:
            return {"existing_tests_affected": [], "test_gap": False}
        try:
            from core.kb_scoped_queries import find_tests_by_feature_tags
            rows = find_tests_by_feature_tags(module, feature_ids,
                                              project_ids=self._visible_project_ids)
        except Exception as exc:
            logger.debug("Existing-test lookup failed for %s: %s", module, exc)
            return {"existing_tests_affected": [], "test_gap": False}
        tests = [{"tc_name": r["tc_name"], "kb_entry_id": r["kb_entry_id"]} for r in rows]
        return {"existing_tests_affected": tests, "test_gap": len(tests) == 0}

    def _index_regression_by_module(self, regression_areas: List[dict]) -> Dict[str, List[dict]]:
        """Group regression_test_areas entries by the module they belong to,
        so compare_releases can pull the impact analyzer's own test scope/
        rationale for a module instead of leaving testing_recommendation blank."""
        index: Dict[str, List[dict]] = {}
        for r in regression_areas:
            if not isinstance(r, dict):
                continue  # some older KB entries stored this as a plain string
            keys = {(r.get("module") or "").strip().lower(),
                    (r.get("linked_finding") or "").strip().lower()}
            for key in keys:
                if key:
                    index.setdefault(key, []).append(r)
        return index

    def _derive_testing_recommendation(self, mod_name: str, changes: List[str],
                                        regression_by_module: Dict[str, List[dict]]) -> str:
        """Real test scope/rationale from the impact analyzer when available;
        otherwise a concrete (not generic) fallback built from the actual changes,
        so this is never a blank cell."""
        matches = regression_by_module.get(mod_name.strip().lower(), [])
        if not matches:
            # linked_finding is often a longer descriptive string containing the
            # module name rather than an exact match — check substring too
            matches = [r for key, rs in regression_by_module.items()
                       if mod_name.lower() in key for r in rs]
        if matches:
            parts = []
            for r in matches[:2]:
                scope = r.get("test_scope") or r.get("rationale") or ""
                if scope:
                    parts.append(scope if len(scope) <= 200 else scope[:200] + "…")
            if parts:
                return " | ".join(parts)
        if changes:
            return f"Run regression covering: {'; '.join(changes[:2])}"
        return f"Run standard regression suite for {mod_name} after upgrade."

    def _score_complexity(self, deltas, breaking, new_ai_agents) -> str:
        high_count   = sum(1 for d in deltas if d.severity == "High")
        medium_count = sum(1 for d in deltas if d.severity == "Medium")
        score = high_count * 3 + medium_count * 1 + len(breaking) * 2 + len(new_ai_agents)
        if score >= 15:
            return "Critical"
        if score >= 8:
            return "High"
        if score >= 3:
            return "Medium"
        return "Low"

    def _build_summary(self, deltas, new_ai_agents, breaking, from_rel, to_rel) -> str:
        high = sum(1 for d in deltas if d.severity == "High")
        parts = [f"{len(deltas)} module(s) changed from {from_rel} to {to_rel}"]
        if high:
            parts.append(f"{high} high-severity impact(s)")
        if new_ai_agents:
            parts.append(f"{len(new_ai_agents)} new AI agent(s): {', '.join(new_ai_agents[:3])}")
        if breaking:
            parts.append(f"{len(breaking)} breaking change(s) require test coverage updates")
        return ". ".join(parts) + "."

    def _release_hops(self, from_release: str, to_release: str) -> int:
        try:
            fi = RELEASE_ORDER.index(from_release.upper())
            ti = RELEASE_ORDER.index(to_release.upper())
            return max(0, ti - fi)
        except ValueError:
            return 1
