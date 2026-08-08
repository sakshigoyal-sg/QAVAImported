"""
Process Map — turns a test-generation job's already-extracted requirements
(business_processes + functional_requirements, from REQUIREMENTS_SCHEMA in
core/test_generator.py) and its generated test_cases into a node/edge graph
for an interactive visual review UI, in the spirit of a process-discovery
diagram — but grounded in what this platform actually knows.

Deliberately NOT a copy of live process-mining tools (e.g. Opkey Discovery
Snapshot): those mine real usage telemetry from a live Fusion instance to
get transition frequencies. We have no such data source. Every field this
module emits traces to a real extracted document field — no invented edges,
no invented frequency percentages. See _build_edges and _node_coverage below
for exactly what's derived vs. what's real.

map_type is fixed at "test_generation" for now. The node/edge shape is kept
generic on purpose so a future Release Impact Analysis view could reuse the
same frontend renderer against a differently-sourced graph — not built yet,
flagged here so the shape doesn't need a rewrite to get there.
"""
from __future__ import annotations


def _coverage_color_bucket(pct: float) -> str:
    """Same thresholds as the Taxonomy Coverage page (static/portal.js
    _lvlColor) — reused here so the two coverage visualizations in the
    portal read consistently instead of inventing a second color scale."""
    if pct >= 80:
        return "green"
    if pct >= 30:
        return "amber"
    return "red"


def _node_coverage(fr_ids: list, frs_by_id: dict, test_cases: list) -> dict:
    """Coverage denominator is each FR's own extracted `test_types_needed`
    list (REQUIREMENTS_SCHEMA field) — never a fabricated "industry
    average" number. A node with no FRs carrying test_types_needed reports
    0% rather than divide-by-zero or a misleading 100%."""
    required_types: set = set()
    for fid in fr_ids:
        fr = frs_by_id.get(fid) or {}
        required_types.update(fr.get("test_types_needed") or [])

    node_tcs = [tc for tc in test_cases if tc.get("requirement_id") in fr_ids]
    by_type: dict = {}
    for tc in node_tcs:
        t = tc.get("test_type") or "Other"
        by_type[t] = by_type.get(t, 0) + 1

    satisfied_types = required_types & set(by_type.keys())
    pct = round(100 * len(satisfied_types) / len(required_types)) if required_types else 0

    return {
        "test_case_count": len(node_tcs),
        "by_type": by_type,
        "required_test_types": sorted(required_types),
        "coverage_pct": pct,
        "coverage_bucket": _coverage_color_bucket(pct),
    }


def _build_edges(bp_order: list) -> list:
    """Edges reflect the order business_processes were extracted in the
    document (bp_order), styled "sequence" (dotted, in the frontend) —
    this is document order, not an observed or asserted process flow.
    Upgraded to "dependency" (solid) only when a later BP's own
    preconditions/business_rules text names an earlier BP by its extracted
    name — i.e. the document itself states the relationship, nothing
    inferred beyond that. No branching or percentages are invented."""
    edges = []
    for i in range(len(bp_order) - 1):
        src, dst = bp_order[i], bp_order[i + 1]
        style = "sequence"
        dst_text = " ".join(
            (dst.get("business_rules") or []) + (dst.get("preconditions") or [])
        ).lower()
        src_name = (src.get("name") or "").lower().strip()
        if src_name and len(src_name) > 3 and src_name in dst_text:
            style = "dependency"
        edges.append({"from": src["id"], "to": dst["id"], "style": style})
    return edges


def build_process_map(requirements: dict, test_cases: list) -> dict:
    """requirements: the job's persisted `analysis` block (REQUIREMENTS_SCHEMA
    shape). test_cases: the job's persisted `test_cases` list. Returns:
    {
      "map_type": "test_generation",
      "nodes": [{"id","name","description","navigation_path","roles",
                 "complexity","priority","fr_ids","fr_count", ...coverage}],
      "edges": [{"from","to","style"}],
      "ungrouped": {node-shaped dict for FRs with no matching business_process},
    }
    Degrades gracefully when business_processes is empty (older/fallback
    extraction path) — every FR becomes its own node instead of an empty map.
    """
    bps = requirements.get("business_processes") or []
    frs = requirements.get("functional_requirements") or []
    frs_by_id = {fr.get("id"): fr for fr in frs if fr.get("id")}
    test_cases = test_cases or []

    if not bps:
        # Fallback path mirrors the synthetic "BP-{idx:03d}" one-node-per-FR
        # grouping already used in core/test_generator.py's own no-BP
        # fallback — same convention, not a new one.
        nodes = []
        for i, fr in enumerate(frs, start=1):
            fid = fr.get("id") or f"FR-{i:03d}"
            cov = _node_coverage([fid], frs_by_id, test_cases)
            nodes.append({
                "id": fid,
                "name": fr.get("description", "")[:80] or fid,
                "description": fr.get("description", ""),
                "navigation_path": "",
                "roles": [],
                "complexity": "",
                "priority": "",
                "fr_ids": [fid],
                "fr_count": 1,
                **cov,
            })
        return {"map_type": "test_generation", "nodes": nodes, "edges": [], "ungrouped": None}

    nodes = []
    covered_fr_ids: set = set()
    for bp in bps:
        bp_id = bp.get("id")
        bp_fr_ids = [fr.get("id") for fr in frs if fr.get("process_id") == bp_id and fr.get("id")]
        covered_fr_ids.update(bp_fr_ids)
        cov = _node_coverage(bp_fr_ids, frs_by_id, test_cases)
        nodes.append({
            "id": bp_id,
            "name": bp.get("name", bp_id),
            "description": bp.get("description", ""),
            "navigation_path": bp.get("navigation_path", ""),
            "roles": bp.get("roles") or [],
            "complexity": bp.get("complexity", ""),
            "priority": bp.get("priority", ""),
            "fr_ids": bp_fr_ids,
            "fr_count": len(bp_fr_ids),
            **cov,
        })

    edges = _build_edges(bps)

    orphan_fr_ids = [fr.get("id") for fr in frs if fr.get("id") and fr.get("id") not in covered_fr_ids]
    ungrouped = None
    if orphan_fr_ids:
        cov = _node_coverage(orphan_fr_ids, frs_by_id, test_cases)
        ungrouped = {
            "id": "UNGROUPED",
            "name": "Ungrouped Requirements",
            "description": "Requirements not tied to a named business process in the source document.",
            "navigation_path": "",
            "roles": [],
            "complexity": "",
            "priority": "",
            "fr_ids": orphan_fr_ids,
            "fr_count": len(orphan_fr_ids),
            **cov,
        }

    return {"map_type": "test_generation", "nodes": nodes, "edges": edges, "ungrouped": ungrouped}
