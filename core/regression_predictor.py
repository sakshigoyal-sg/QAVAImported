"""
Regression Impact Predictor

For each High/Breaking change in an impact analysis result, finds test cases
in the Knowledge Graph that are at risk of regression — combining:
  1. Graph traversal (KG AFFECTED_BY edges: CHANGE → TEST_CASE)
  2. Semantic keyword matching (module + process terms from KB entries)

No LLM calls. Fully deterministic.

Usage:
    from core.regression_predictor import RegressionPredictor
    report = RegressionPredictor().predict(impact_result, project_id="proj-1")
    print(report["at_risk"])       # [{tc_name, module, risk_score, reason}]
    print(report["coverage_score"]) # 0.0–1.0: how well KB covers impacted areas
"""
import logging
import re
from typing import List, Optional, Dict

logger = logging.getLogger(__name__)


class RegressionPredictor:

    def predict(
        self,
        impact_result: dict,
        project_id: str = "",
        top_n: int = 50,
    ) -> dict:
        """
        Main entry. Returns at_risk and safe TCs with risk scores.
        impact_result is the dict produced by ImpactAnalyzer.
        """
        try:
            from core.knowledge_graph import KnowledgeGraph, EntityType, Relation
            kg = KnowledgeGraph()
        except Exception as e:
            logger.warning("KG unavailable: %s", e)
            return self._empty_report(impact_result)

        impacted_modules = impact_result.get("impacted_modules", [])
        high_modules = [m for m in impacted_modules
                        if m.get("severity") in ("High", "Breaking")]

        at_risk: List[dict] = []
        safe:    List[dict] = []
        seen_ids: set = set()

        # ── Step 1: Graph traversal for each high-severity module ─────────────
        for mod_entry in high_modules:
            mod_name = mod_entry.get("module_name") or mod_entry.get("module", "")
            if not mod_name:
                continue

            # Find module entity in KG
            modules = kg.find_entities(EntityType.MODULE, name_contains=mod_name, limit=5)
            for mod_entity in modules:
                # Find all CHANGE entities BELONGS_TO this module
                changes = kg.traverse(mod_entity["id"], Relation.BELONGS_TO,
                                      direction="incoming", depth=1,
                                      entity_type_filter=EntityType.CHANGE)
                for change in changes:
                    # Find TCs AFFECTED_BY this change
                    tcs = kg.traverse(change["id"], Relation.AFFECTED_BY,
                                      direction="incoming", depth=2,
                                      entity_type_filter=EntityType.TEST_CASE)
                    for tc in tcs:
                        if tc["id"] in seen_ids:
                            continue
                        seen_ids.add(tc["id"])
                        at_risk.append({
                            "tc_id":       tc.get("props", {}).get("tc_id", tc["id"]),
                            "tc_name":     tc["name"],
                            "module":      mod_name,
                            "risk_score":  0.90,
                            "reason":      f"Directly linked to change '{change['name'][:60]}' via graph edge",
                            "source":      "graph_traversal",
                        })

        # ── Step 2: Semantic keyword matching for all impacted modules ─────────
        for mod_entry in impacted_modules:
            mod_name    = mod_entry.get("module_name") or mod_entry.get("module", "")
            severity    = mod_entry.get("severity", "Low")
            description = (mod_entry.get("impact_description") or mod_entry.get("description") or "") + " " + " ".join(mod_entry.get("key_changes", []))

            if not mod_name:
                continue

            # Find KB-sourced TCs for this module via BELONGS_TO edges
            modules = kg.find_entities(EntityType.MODULE, name_contains=mod_name, limit=3)
            for mod_entity in modules:
                tcs = kg.traverse(mod_entity["id"], Relation.BELONGS_TO,
                                  direction="incoming", depth=1,
                                  entity_type_filter=EntityType.TEST_CASE)
                for tc in tcs:
                    if tc["id"] in seen_ids:
                        continue
                    seen_ids.add(tc["id"])

                    semantic_score = self._semantic_match(tc["name"], description)
                    severity_boost = {"High": 0.3, "Medium": 0.15, "Low": 0.0}.get(severity, 0.0)
                    risk_score = min(0.95, 0.4 + semantic_score * 0.35 + severity_boost)

                    if risk_score >= 0.50:
                        at_risk.append({
                            "tc_id":      tc.get("props", {}).get("tc_id", tc["id"]),
                            "tc_name":    tc["name"],
                            "module":     mod_name,
                            "risk_score": round(risk_score, 2),
                            "reason":     f"Module match ({severity} severity) + semantic overlap",
                            "source":     "semantic_match",
                        })
                    else:
                        safe.append({
                            "tc_id":      tc.get("props", {}).get("tc_id", tc["id"]),
                            "tc_name":    tc["name"],
                            "module":     mod_name,
                            "risk_score": round(risk_score, 2),
                        })

        # Sort and cap
        at_risk.sort(key=lambda x: -x["risk_score"])
        at_risk = at_risk[:top_n]
        safe    = safe[:top_n]

        # ── Coverage score ─────────────────────────────────────────────────────
        impacted_mod_names = {(m.get("module_name") or m.get("module") or "").lower() for m in impacted_modules}
        covered_names = {tc["module"].lower() for tc in at_risk}
        coverage_score = len(covered_names & impacted_mod_names) / max(len(impacted_mod_names), 1)

        return {
            "at_risk":        at_risk,
            "safe":           safe,
            "at_risk_count":  len(at_risk),
            "safe_count":     len(safe),
            "coverage_score": round(coverage_score, 3),
            "modules_with_coverage": sorted(covered_names),
            "modules_without_coverage": sorted(impacted_mod_names - covered_names),
            "confidence":     "high" if coverage_score >= 0.5 else "medium" if coverage_score >= 0.2 else "low",
        }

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
        return {
            "at_risk": [], "safe": [],
            "at_risk_count": 0, "safe_count": 0,
            "coverage_score": 0.0,
            "modules_with_coverage": [],
            "modules_without_coverage": [(m.get("module_name") or m.get("module")) for m in impact_result.get("impacted_modules", [])],
            "confidence": "low",
        }
