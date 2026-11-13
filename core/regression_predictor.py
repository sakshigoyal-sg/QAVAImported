"""
Regression Impact Predictor

For each High/Breaking change in an impact analysis result, finds test cases
in the Knowledge Graph that are at risk of regression — combining:
  1. Graph traversal (KG AFFECTED_BY edges: CHANGE -> TEST_CASE). No CHANGE
     entities are produced anywhere in this codebase today (confirmed: grep
     for EntityType.CHANGE turns up only a docstring example and a
     release-scoped query in evidence_queries.py) — this step is real,
     structurally scoped code that currently finds nothing in production
     until a future producer starts writing CHANGE entities. Kept, not
     removed, because it's the correct mechanism once that producer exists.
  2. Semantic keyword matching (module + process terms from KB entries) —
     the live path today.

No LLM calls. Fully deterministic.

Wave 3 Packet 1G — `project_id` is now REQUIRED and threaded into every
KnowledgeGraph call (find_entities/traverse), which are themselves
structurally project-scoped (core/knowledge_graph/graph.py's traverse() now
validates the start entity and every traversed entity against
{project_id, ''} at the SQL level, on every hop — not a post-hoc filter).
Calling predict() without a real project_id fails closed to an empty
report rather than performing a global, unscoped read — this closes a real
cross-tenant leak: the KG has no other access-control layer, and this class
is the one production caller of traverse()/find_entities() that used to
ignore project scoping. See docs/DECISIONS.md ADR-085 for the incident this
closes and app.py's regression routes for the authorization layer above
this class (the class itself does not — and must not be trusted to —
authorize; callers must have already proven the caller may see this
project's data before calling predict()).

Usage:
    from core.regression_predictor import RegressionPredictor
    report = RegressionPredictor().predict(impact_result, project_id="123")
    print(report["candidate_tests"])       # [{tc_entity_id, tc_id, tc_name, module, risk_score, reason, source}]
    print(report["module_match_coverage"]) # 0.0-1.0: how well the KB covers impacted modules for THIS project
"""
import logging
import re
from typing import List, Optional, Dict

logger = logging.getLogger(__name__)


class RegressionPredictor:

    def predict(
        self,
        impact_result: dict,
        project_id: str,
        top_n: int = 50,
    ) -> dict:
        """
        Main entry. Returns candidate_tests/lower_priority TCs with risk
        scores, scoped to project_id.

        project_id is required (no default) — the empty-string default this
        signature used to carry was itself the bug (find_entities("")
        applies no WHERE clause at all, i.e. "no project_id" and "global
        unscoped read" were the same code path). A caller that forgets to
        pass one now gets a TypeError at the call site instead of a silent
        cross-tenant read. A falsy project_id at runtime (e.g. a legacy job
        with no project) still fails closed to _empty_report() rather than
        raising, matching this codebase's "validation never crashes"
        convention for downstream consumers (see core/impact_analyzer.py).
        """
        if not project_id:
            logger.warning("RegressionPredictor.predict() called with no project_id — failing closed (empty report), not a global read")
            return self._empty_report(impact_result)

        try:
            from core.knowledge_graph import KnowledgeGraph, EntityType, Relation
            kg = KnowledgeGraph()
        except Exception as e:
            logger.warning("KG unavailable: %s", e)
            return self._empty_report(impact_result)

        impacted_modules = impact_result.get("impacted_modules", [])
        # "Critical" is a severity the model (and the sample fixtures) can emit;
        # it was missing here, so the MOST severe findings got no graph-linked
        # tests and no severity boost below while "High" ones did.
        high_modules = [m for m in impacted_modules
                        if m.get("severity") in ("Critical", "High", "Breaking")]

        candidate_tests: List[dict] = []
        lower_priority:  List[dict] = []
        seen_ids: set = set()

        # -- Step 1: Graph traversal for each high-severity module ---------
        for mod_entry in high_modules:
            mod_name = mod_entry.get("module_name") or mod_entry.get("module", "")
            if not mod_name:
                continue

            # Find module entity in KG, scoped to this project (or a
            # governed global entity) — never another project's copy.
            modules = kg.find_entities(EntityType.MODULE, name_contains=mod_name,
                                        project_id=project_id, limit=5)
            for mod_entity in modules:
                # Find all CHANGE entities BELONGS_TO this module — scoped.
                changes = kg.traverse(mod_entity["id"], Relation.BELONGS_TO,
                                      direction="incoming", depth=1,
                                      entity_type_filter=EntityType.CHANGE,
                                      project_id=project_id)
                for change in changes:
                    # Find TCs AFFECTED_BY this change — scoped.
                    tcs = kg.traverse(change["id"], Relation.AFFECTED_BY,
                                      direction="incoming", depth=2,
                                      entity_type_filter=EntityType.TEST_CASE,
                                      project_id=project_id)
                    for tc in tcs:
                        if tc["id"] in seen_ids:
                            continue
                        seen_ids.add(tc["id"])
                        candidate_tests.append({
                            "tc_entity_id": tc["id"],
                            "tc_id":       tc.get("props", {}).get("tc_id", tc["id"]),
                            "tc_name":     tc["name"],
                            "module":      mod_name,
                            "risk_score":  0.90,
                            "reason":      f"Directly linked to change '{change['name'][:60]}' via graph edge",
                            "source":      "graph_traversal",
                        })

        # -- Step 2: Semantic keyword matching for all impacted modules ----
        # Ranked per finding, then picked round-robin below, so one finding
        # whose Oracle module has hundreds of test cases cannot fill the
        # whole top_n on its own. Several findings can share one module
        # (three Inventory Management agents); each ranks the module's tests
        # against its own change text, and a test is picked at most once.
        step2_candidates: Dict[str, List[dict]] = {}
        step2_lower: Dict[str, List[dict]] = {}
        # Per finding: which Oracle module(s) it resolved to and how many of
        # this project's test cases sit under them, for the review page.
        resolution: Dict[str, dict] = {}
        for mod_entry in impacted_modules:
            mod_name    = mod_entry.get("module_name") or mod_entry.get("module", "")
            severity    = mod_entry.get("severity", "Low")
            key_changes = mod_entry.get("key_changes") or []
            if isinstance(key_changes, str):
                key_changes = [key_changes]
            description = (mod_entry.get("impact_description") or mod_entry.get("description") or "") + " " + " ".join(
                str(k) for k in key_changes if k is not None)

            if not mod_name:
                continue

            res = resolution.setdefault(mod_name, {
                "module": mod_name, "severity": severity, "oracle_modules": [], "project_tests": 0})
            # Find KB-sourced TCs for this module via BELONGS_TO edges — scoped.
            for mod_entity, via in self._kg_modules_for(kg, EntityType.MODULE, mod_entry, project_id):
                tcs = kg.traverse(mod_entity["id"], Relation.BELONGS_TO,
                                  direction="incoming", depth=1,
                                  entity_type_filter=EntityType.TEST_CASE,
                                  project_id=project_id)
                # Test cases linked into a project by script or observation
                # carry their module as a property, often with no BELONGS_TO
                # edge. find_entities_by_prop is exact-project only (never a
                # global row), so this keeps the same tenant boundary.
                tcs = list(tcs) + kg.find_entities_by_prop(
                    EntityType.TEST_CASE, project_id, "module", mod_entity["name"])
                res["oracle_modules"].append({"name": mod_entity["name"], "via": via or "finding name"})
                res["project_tests"] += len({t["id"] for t in tcs})
                local_seen = {e["tc_entity_id"] for e in step2_candidates.get(mod_name, []) + step2_lower.get(mod_name, [])}
                for tc in tcs:
                    if tc["id"] in seen_ids or tc["id"] in local_seen:
                        continue
                    local_seen.add(tc["id"])

                    semantic_score = self._semantic_match(tc["name"], description)
                    severity_boost = {"Critical": 0.3, "High": 0.3, "Medium": 0.15, "Low": 0.0}.get(severity, 0.0)
                    risk_score = min(0.95, 0.4 + semantic_score * 0.35 + severity_boost)

                    entry = {
                        "tc_entity_id": tc["id"],
                        "tc_id":       tc.get("props", {}).get("tc_id", tc["id"]),
                        "tc_name":     tc["name"],
                        "module":      mod_name,
                        "risk_score":  round(risk_score, 2),
                    }
                    if via:
                        entry["matched_module"] = mod_entity["name"]
                    if risk_score >= 0.50:
                        entry["reason"] = (f"Module match via Oracle module '{mod_entity['name']}' from the {via} ({severity} severity) + semantic overlap"
                                           if via else f"Module match ({severity} severity) + semantic overlap")
                        entry["source"] = "semantic_match"
                        step2_candidates.setdefault(mod_name, []).append(entry)
                    else:
                        step2_lower.setdefault(mod_name, []).append(entry)

        # Sort and cap: graph-linked tests first, then a fair round-robin
        # across findings for the semantic matches.
        candidate_tests.sort(key=lambda x: -x["risk_score"])
        candidate_tests = candidate_tests[:top_n]
        candidate_tests += self._round_robin(step2_candidates, seen_ids, top_n - len(candidate_tests))
        candidate_tests.sort(key=lambda x: -x["risk_score"])
        lower_priority += self._round_robin(step2_lower, seen_ids, top_n - len(lower_priority))
        lower_priority = lower_priority[:top_n]

        # -- Module-match coverage -------------------------------------------
        impacted_mod_names = {(m.get("module_name") or m.get("module") or "").lower() for m in impacted_modules}
        covered_names = {tc["module"].lower() for tc in candidate_tests}
        module_match_coverage = len(covered_names & impacted_mod_names) / max(len(impacted_mod_names), 1)

        return {
            "candidate_tests":         candidate_tests,
            "lower_priority":          lower_priority,
            "candidate_tests_count":   len(candidate_tests),
            "lower_priority_count":    len(lower_priority),
            "module_match_coverage":   round(module_match_coverage, 3),
            "modules_with_coverage":   sorted(covered_names),
            "modules_without_coverage": sorted(impacted_mod_names - covered_names),
            "impacted_module_count":  len(impacted_mod_names),
            "modules_with_candidate_tests_count": len(covered_names & impacted_mod_names),
            "confidence": "high" if module_match_coverage >= 0.5 else "medium" if module_match_coverage >= 0.2 else "low",
            "project_scoped": True,
            "module_resolution": [
                {**r, "candidates": sum(1 for c in candidate_tests if c["module"] == r["module"]),
                 "lower_priority": sum(1 for c in lower_priority if c["module"] == r["module"])}
                for r in resolution.values()
            ],
        }

    @staticmethod
    def _round_robin(pools: Dict[str, List[dict]], seen_ids: set, limit: int) -> List[dict]:
        """Highest-risk test of each finding in turn until `limit`, skipping
        a test already picked. Findings take turns in order of their best
        score; ties keep the analysis's own order."""
        if limit <= 0:
            return []
        ranked = {k: sorted(v, key=lambda e: -e["risk_score"]) for k, v in pools.items() if v}
        order = sorted(ranked, key=lambda k: -ranked[k][0]["risk_score"])
        picked: List[dict] = []
        cursors = {k: 0 for k in order}
        while len(picked) < limit and order:
            for k in list(order):
                pool, i = ranked[k], cursors[k]
                while i < len(pool) and pool[i]["tc_entity_id"] in seen_ids:
                    i += 1
                if i >= len(pool):
                    order.remove(k)
                    continue
                seen_ids.add(pool[i]["tc_entity_id"])
                picked.append(pool[i])
                cursors[k] = i + 1
                if len(picked) >= limit:
                    break
        return picked

    @staticmethod
    def _canonical_module_hints(mod_entry: dict) -> List[tuple]:
        """Governed Oracle module names this finding names, with where each
        came from. An analysis labels findings by feature ("Procurement -
        Supplier Qualification Workspace") rather than by module, so the
        full label rarely equals a Knowledge Graph module name. Its
        navigation path and " - " segments usually do ("Navigator >
        Inventory Management > Goods Return"), as does the release feature
        label the evidence step recorded. Only exact canonical names
        or registered aliases from data/oracle_module_registry.json count:
        no substring guessing, and pillar names ("Projects", "Financials")
        are skipped because they would pull in every module of the pillar."""
        try:
            from core.knowledge_service import _load_module_registry
            registry = _load_module_registry()
        except Exception as e:
            logger.warning("Module registry unavailable for regression matching: %s", e)
            return []
        alias_index = registry.get("alias_index", {})
        pillars = {p.lower() for p in registry.get("pillars", [])} | {"financials", "finance", "erp"}
        name = mod_entry.get("module_name") or mod_entry.get("module", "") or ""
        candidates = [(seg, "navigation path") for seg in (mod_entry.get("navigation_path") or "").split(">")[1:]]
        candidates += [(seg, "finding name") for seg in re.split(r"\s+[-–]\s+", name)]
        evidence = mod_entry.get("evidence") if isinstance(mod_entry.get("evidence"), dict) else {}
        candidates += [(seg, "release feature") for seg in str(evidence.get("release_feature_label") or "").split(";")]
        hints, seen = [], set()
        for raw, via in candidates:
            key = raw.strip().lower()
            if not key or key in pillars or key == "setup and maintenance":
                continue
            canonical = alias_index.get(key)
            if canonical and canonical.lower() not in pillars and canonical not in seen:
                seen.add(canonical)
                hints.append((canonical, via))
        return hints

    def _kg_modules_for(self, kg, module_type, mod_entry: dict, project_id: str) -> List[tuple]:
        """(module entity, via) pairs for one finding, project-scoped. The
        finding's own label first (via=None, the original behaviour), then
        any governed module it names, matched on the exact entity name."""
        name = mod_entry.get("module_name") or mod_entry.get("module", "")
        found, ids = [], set()
        for ent in kg.find_entities(module_type, name_contains=name, project_id=project_id, limit=3):
            ids.add(ent["id"])
            found.append((ent, None))
        for canonical, via in self._canonical_module_hints(mod_entry):
            for ent in kg.find_entities(module_type, name_contains=canonical, project_id=project_id, limit=10):
                if ent["id"] not in ids and ent["name"].strip().lower() == canonical.lower():
                    ids.add(ent["id"])
                    found.append((ent, via))
        return found

    def _semantic_match(self, tc_name: str, change_description: str) -> float:
        """Simple term-overlap scoring between TC name and change description."""
        if not tc_name or not change_description:
            return 0.0
        tc_tokens    = set(re.findall(r'\b\w{4,}\b', tc_name.lower()))
        desc_tokens  = set(re.findall(r'\b\w{4,}\b', change_description.lower()))
        if not tc_tokens:
            return 0.0
        overlap = tc_tokens & desc_tokens
        return len(overlap) / len(tc_tokens)

    def _empty_report(self, impact_result: dict) -> dict:
        impacted_mod_names = [(m.get("module_name") or m.get("module")) for m in impact_result.get("impacted_modules", [])]
        return {
            "candidate_tests": [], "lower_priority": [],
            "candidate_tests_count": 0, "lower_priority_count": 0,
            "module_match_coverage": 0.0,
            "modules_with_coverage": [],
            "modules_without_coverage": impacted_mod_names,
            "impacted_module_count": len(impacted_mod_names),
            "modules_with_candidate_tests_count": 0,
            "confidence": "low",
            "project_scoped": False,
        }
