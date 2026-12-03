"""Scenario-to-test-case coverage matching, extracted from app.py's scenario_coverage_analysis (CR-06).

Pure matching logic: the route loads the test cases and step index, this module scores each scenario.
"""
import re
from typing import Any, Dict, List, Optional, Set

# Semantic match has a relevance floor; below it we treat as no match.
# Tuned for all-MiniLM-L6-v2 paraphrase similarity on short TC names.
SEM_FLOOR = 0.34


def _tokenize(text: str) -> Set[str]:
    return set(w for w in re.sub(r"[^\w\s]", " ", text.lower()).split() if len(w) > 3)


def match_scenarios(scenarios: List[str], all_tcs: List[dict], steps_index: Dict[str, bool],
                    module_filter: str, threshold: int, visible: Optional[list]) -> Dict[str, Any]:
    """Score every scenario against the test cases. Primary: semantic vector search over the KG
    test-case index; fallback: keyword token overlap when the vector index is unavailable.
    Returns {"results", "summary", "not_covered", "partial"} (summary lacks nothing the route returned before)."""
    use_semantic = False
    try:
        from core.tc_semantic_index import semantic_tc_search, get_index_stats, is_ai_based
        use_semantic = get_index_stats().get("indexed_test_cases", 0) > 0
    except Exception:
        use_semantic = False

    def _keyword_match(scenario: str) -> List[dict]:
        s_tokens = _tokenize(scenario)
        scored = []
        for tc in all_tcs:
            tc_tokens = _tokenize(tc["name"])
            if not tc_tokens:
                continue
            overlap = len(s_tokens & tc_tokens) / max(1, len(s_tokens))
            if overlap >= 0.15:
                scored.append({"tc_name": tc["name"], "module": tc["module"],
                               "type": tc["type"], "score": round(overlap, 3),
                               "ai_based": is_ai_based(tc["name"]) if use_semantic else False})
        scored.sort(key=lambda x: -x["score"])
        return scored

    results: List[dict] = []
    total_covered = 0
    total_partial = 0
    ai_matched_total = 0

    for scenario in scenarios:
        if len(scenario.strip()) < 5:
            results.append({"scenario": scenario, "status": "skipped", "tc_count": 0, "matched_tcs": [], "has_steps": False, "ai_count": 0})
            continue

        if use_semantic:
            raw = semantic_tc_search(
                scenario, limit=20,
                module=module_filter if module_filter else None,
                min_similarity=SEM_FLOOR,
                caller_project_id=visible,
            )
            scored = [{
                "tc_name":  r["tc_name"],
                "module":   r["module"],
                "type":     r["type"],
                "score":    r["score"],
                "ai_based": r["ai_based"],
                "has_steps": r["tc_name"].lower() in steps_index,
            } for r in raw]
        else:
            scored = _keyword_match(scenario)
            for s in scored:
                s["has_steps"] = s["tc_name"].lower() in steps_index

        top = scored[:20]
        tc_count = len(top)
        has_steps = any(t.get("has_steps") for t in top[:5])
        ai_count = sum(1 for t in top if t.get("ai_based"))
        ai_matched_total += ai_count

        if tc_count >= threshold:
            status = "covered"; total_covered += 1
        elif tc_count > 0:
            status = "partial"; total_partial += 1
        else:
            status = "not_covered"

        results.append({
            "scenario": scenario,
            "status": status,
            "tc_count": tc_count,
            "matched_tcs": top[:10],
            "has_steps": has_steps,
            "ai_count": ai_count,
        })

    total = len([r for r in results if r.get("status") != "skipped"])
    not_covered_list = [r["scenario"] for r in results if r["status"] == "not_covered"]
    partial_list = [r["scenario"] for r in results if r["status"] == "partial"]
    coverage_pct = round(total_covered / max(1, total) * 100, 1)

    summary = {
        "total_scenarios": len(scenarios),
        "total_tcs_in_kg": len(all_tcs),
        "covered":         total_covered,
        "partial":         total_partial,
        "not_covered":     len(not_covered_list),
        "coverage_pct":    coverage_pct,
        "threshold":       threshold,
        "module_filter":   module_filter or "All modules",
        "match_method":    "semantic_vector" if use_semantic else "keyword",
        "ai_based_matches": ai_matched_total,
    }
    return {"results": results, "summary": summary, "not_covered": not_covered_list, "partial": partial_list}
