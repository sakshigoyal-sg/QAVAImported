"""Controlled import of older QAVA test formats into the canonical ``qava.flow/1``.

Supported legacy formats (both stay untouched; this is a read-only copy):

``flow_version``
    The previous Flow Builder (core/automation_flow_engine.py, ADR-066):
    ``automation_flow_versions`` rows with ``steps`` ({action, target, value,
    expected} plus governance fields review_required / source_type /
    confidence / needs_locator_resolution), version-level ``object_refs`` into
    ``automation_objects`` (locators in ``automation_object_locator_versions``
    as {locator_type, locator_value}), ``locator_candidates``,
    ``test_data_refs``, ``environment_binding``, ``preconditions``,
    ``assertions`` ({type, value}) and ``recovery_policy``.

``executable_test``
    Approved automation of a generated test case
    (``executable_test_definitions``): ``steps`` of {step_no, action, target,
    value, expected} in the closed vocabulary of automation/executable_step.py.

Rules
    - Nothing is silently dropped. Every legacy field and step ends up as
      canonical content, a visible "To do" placeholder in the test, or a line
      in the migration report; the complete original is stored with the
      imported test's history (event ``MIGRATED``).
    - The imported test is always a DRAFT. Steps that need review (AI or KB
      sourced, approximated, or missing a usable locator) mark the test
      NEEDS_REVIEW and must be fixed before it can be approved; the Studio's
      approval gates (at least one verification, no placeholders, every
      element resolvable) apply unchanged.
    - Result: MIGRATED (everything mapped), PARTIAL (imported with listed
      gaps), or REJECTED (malformed, empty, or not in this project: nothing is
      written).
    - Re-importing the same legacy version returns the test created the first
      time instead of creating a duplicate.
"""
from __future__ import annotations

import copy
import re
from typing import Any, Dict, List, Optional, Tuple

from core.automation_studio import adapters, store
from core.automation_studio.model import SCHEMA, assertion_count, new_node_id, validate_definition

FORMATS = ("flow_version", "executable_test")

# legacy action -> (canonical action, note or "")
_ACTION_MAP = {
    "navigate": ("navigate", ""),
    "click": ("click", ""),
    "fill": ("fill", ""),
    "select": ("select", ""),
    "wait_for": ("wait_visible", ""),
    "assert_visible": ("assert_visible", ""),
    "assert_text": ("assert_text", ""),
    "assert_value": ("assert_value", ""),
    "capture": ("screenshot", ""),
    "search": ("fill", "legacy 'search' imported as 'Enter text' followed by pressing Enter"),
}
_LOCATOR_TYPES = {"css": "css", "xpath": "xpath", "text": "text", "label": "label", "placeholder": "placeholder",
                  "testid": "test_id", "test_id": "test_id", "data-testid": "test_id", "role": "role"}
_PREFIX_RE = re.compile(r"^(css|xpath|text|label|placeholder|testid|test_id|role|id|name)\s*[=:]\s*(.+)$", re.I | re.S)


class MigrationRejected(ValueError):
    pass


def _locator_from_target(target: str) -> Tuple[Optional[dict], str]:
    """A legacy target string -> one canonical locator, or (None, why).

    Legacy targets were "adapter-interpreted": sometimes a selector, often a
    prose description from a generated test ("Navigate to Payables >
    Invoices"). Only selector-shaped strings are converted; prose is kept as
    the element's description and the step is flagged for a locator."""
    t = (target or "").strip()
    if not t:
        return None, "no target"
    m = _PREFIX_RE.match(t)
    if m:
        kind, val = m.group(1).lower(), m.group(2).strip()
        if kind == "id":
            return {"strategy": "attribute", "value": f"id={val}"}, ""
        if kind == "name":
            return {"strategy": "attribute", "value": f"name={val}"}, ""
        if kind == "role" and "|" in val:
            val = val.replace("|", ":", 1)
        return {"strategy": _LOCATOR_TYPES.get(kind, kind), "value": val}, ""
    if t.startswith("//") or t.startswith("(//"):
        return {"strategy": "xpath", "value": t}, ""
    if re.match(r"^[#.\[][^\s]", t) or re.match(r"^[a-z]+[#.\[][^\s]*$", t, re.I):
        return {"strategy": "css", "value": t}, ""
    return None, "the target is a description, not a locator"


def _legacy_object_candidates(locs: List[dict]) -> Tuple[List[dict], List[str]]:
    out, skipped = [], []
    for l in locs or []:
        if not isinstance(l, dict):
            skipped.append(repr(l)[:80])
            continue
        kind = str(l.get("locator_type") or l.get("type") or "").lower()
        val = str(l.get("locator_value") or l.get("value") or "").strip()
        if not val:
            skipped.append(f"{kind}: (empty)")
            continue
        if kind == "id":
            out.append({"strategy": "attribute", "value": f"id={val}"})
        elif kind == "name":
            out.append({"strategy": "attribute", "value": f"name={val}"})
        elif kind in _LOCATOR_TYPES:
            out.append({"strategy": _LOCATOR_TYPES[kind], "value": val})
        else:
            skipped.append(f"{kind}: {val[:60]}")
    return out, skipped


def _todo(text: str, kind: str = "record") -> dict:
    return {"id": new_node_id(), "type": "comment", "text": text, "todo": kind}


def convert(fmt: str, source: dict, legacy_objects: Optional[Dict[int, dict]] = None,
            application: str = "oracle_fusion") -> Tuple[dict, dict]:
    """Pure conversion: (definition, report). No database access.

    ``legacy_objects``: {legacy object id: {"name", "page", "candidates": [...]}}
    already resolved and project-scoped by the caller."""
    if fmt not in FORMATS:
        raise MigrationRejected(f"Unsupported legacy format {fmt!r}; supported: {', '.join(FORMATS)}")
    raw_steps = source.get("steps")
    if not isinstance(raw_steps, list):
        raise MigrationRejected("The legacy item has no list of steps")
    if not raw_steps:
        raise MigrationRejected("The legacy item has no steps to import")
    report: Dict[str, Any] = {"format": fmt, "steps_total": len(raw_steps), "mapped": [], "needs_locator": [],
                              "approximated": [], "unsupported": [], "not_mapped_fields": [], "review_required": [],
                              "objects_imported": [], "notes": []}
    nodes: List[dict] = []
    # preconditions are not executable: keep them visible at the top
    for p in source.get("preconditions") or []:
        text = p if isinstance(p, str) else (p.get("description") or p.get("text") or str(p)) if isinstance(p, dict) else str(p)
        nodes.append({"id": new_node_id(), "type": "comment", "text": f"Precondition (from the older format): {text}"[:500]})
        report["notes"].append(f"Precondition kept as a comment: {text[:120]}")
    ordered = sorted(raw_steps, key=lambda s: (s.get("step_no") or 0) if isinstance(s, dict) else 0) \
        if fmt == "executable_test" else raw_steps
    usable = 0
    for i, s in enumerate(ordered, start=1):
        if not isinstance(s, dict):
            report["unsupported"].append({"step": i, "reason": f"not a step object ({type(s).__name__})"})
            nodes.append(_todo(f"Step {i} of the older test could not be read and was not imported: {repr(s)[:120]}"))
            continue
        action = str(s.get("action") or "")
        target = str(s.get("target") or "")
        value = "" if s.get("value") is None else str(s.get("value"))
        expected = "" if s.get("expected") is None else str(s.get("expected"))
        prov = {k: s[k] for k in ("source_type", "confidence", "review_required", "needs_locator_resolution",
                                  "kb_ref", "scenario_step_id") if k in s}
        if action not in _ACTION_MAP:
            report["unsupported"].append({"step": i, "action": action, "reason": "action is not in the older vocabulary"})
            nodes.append(_todo(f"Step {i}: '{action}' on '{target[:80]}' has no QAVA equivalent. Rebuild it by recording."))
            continue
        canon, note = _ACTION_MAP[action]
        node: Dict[str, Any] = {"id": new_node_id(), "type": "step", "action": canon}
        if prov:
            node["provenance"] = dict(prov, migrated_from=f"{fmt} step {i}")
        if s.get("review_required") is True or prov.get("source_type") in ("GROUNDED_AI", "KB_REUSE"):
            report["review_required"].append({"step": i, "source_type": prov.get("source_type", ""),
                                              "confidence": prov.get("confidence")})
        if canon == "navigate":
            dest = (value or target).strip()
            if not re.match(r"^(https?://\S+|/\S*|[\w.-]+\.(html?|jsp|aspx?)\S*|\S+/\S*)$", dest):
                # prose such as "Navigate to Payables > Invoices": not an address QAVA can open
                report["needs_locator"].append({"step": i, "target": dest[:160], "reason": "navigation is described, not an address"})
                nodes.append(_todo(f"Step {i} (navigate): '{dest[:160]}'. Record this navigation or enter the page address."))
                report["mapped"].append({"step": i, "from": action, "to": "placeholder"})
                continue
            node["value"] = {"kind": "literal", "value": dest}
            node["description"] = f"Open {dest}"[:200]
        else:
            if canon != "screenshot":
                oid = s.get("object_id") or s.get("object_ref")
                obj = (legacy_objects or {}).get(int(oid)) if isinstance(oid, int) or (isinstance(oid, str) and oid.isdigit()) else None
                if obj and obj.get("candidates"):
                    node["target"] = {"candidates": obj["candidates"], "description": obj["name"]}
                else:
                    loc, why = _locator_from_target(target)
                    node["target"] = {"candidates": [loc] if loc else [], "description": target[:120]}
                    if not loc:
                        report["needs_locator"].append({"step": i, "target": target[:160], "reason": why})
            if canon in ("fill", "select"):
                node["value"] = {"kind": "literal", "value": value}
            elif canon in ("assert_text", "assert_value"):
                node["value"] = {"kind": "literal", "value": value or expected}
                node["match"] = "contains"
            if expected and canon not in ("assert_text", "assert_value"):
                node["description"] = f"{target[:80]} — expected: {expected[:100]}" if target else f"Expected: {expected[:160]}"
        if note:
            report["approximated"].append({"step": i, "note": note})
        nodes.append(node)
        if action == "search":
            nodes.append({"id": new_node_id(), "type": "step", "action": "press_key",
                          "value": {"kind": "literal", "value": "Enter"}, "provenance": {"migrated_from": f"{fmt} step {i}"}})
        report["mapped"].append({"step": i, "from": action, "to": canon})
        usable += 1
    if not usable:
        raise MigrationRejected("None of the steps could be mapped to QAVA actions; nothing was imported")
    # version-level assertions of the older Flow Builder
    for a in source.get("assertions") or []:
        if isinstance(a, dict) and a.get("type") in ("text_present", "text_visible") and str(a.get("value") or "").strip():
            nodes.append({"id": new_node_id(), "type": "step", "action": "assert_visible",
                          "target": {"candidates": [{"strategy": "text", "value": str(a["value"]).strip()}],
                                     "description": f"Text '{str(a['value']).strip()[:60]}'"},
                          "provenance": {"migrated_from": f"{fmt} assertion"}})
            report["approximated"].append({"assertion": a, "note": "page-text check imported as 'Verify visible' of an "
                                                                    "element with exactly this text; review the match"})
        else:
            report["unsupported"].append({"assertion": a, "reason": "assertion type has no QAVA equivalent"})
            nodes.append(_todo(f"Verification from the older format was not imported automatically: {str(a)[:160]}", "verify"))
    for field, label in (("test_data_refs", "test data references"), ("locator_candidates", "version-level locator candidates"),
                         ("recovery_policy", "recovery policy"), ("environment_binding", "environment binding")):
        v = source.get(field)
        if v:
            report["not_mapped_fields"].append({"field": field, "value": v})
            report["notes"].append(
                {"test_data_refs": "Test data references were kept in the history; bind a QAVA data set at run time or in a loop.",
                 "locator_candidates": "Version-level locator candidates were kept in the history (the older format did not tie them to steps).",
                 "recovery_policy": "The recovery policy was kept in the history; use a 'Try with recovery' block if needed.",
                 "environment_binding": "QAVA chooses the environment when a run starts; the older binding was kept in the history."}[field])
    defn = {"schema": SCHEMA, "application": application, "parameters": [], "nodes": nodes,
            "provenance": {"migrated_from": fmt, "legacy_id": source.get("id"), "legacy_version": source.get("version_number") or source.get("version"),
                           "legacy_status": source.get("status"), "legacy_source": source.get("source", "")}}
    meta = adapters.all_action_meta()
    problems = validate_definition(defn, meta)
    report["validation_problems"] = problems
    report["assertions"] = assertion_count(defn, meta)
    if not report["assertions"]:
        report["notes"].append("No verification was found; the test will be reported Not verified until one is added.")
    gaps = report["needs_locator"] or report["unsupported"] or report["approximated"] or report["not_mapped_fields"] or problems
    report["result"] = "PARTIAL" if gaps else "MIGRATED"
    return defn, report


# ── database side ────────────────────────────────────────────────────────────

async def list_sources(project_id: int) -> Dict[str, List[dict]]:
    import core.database as db
    flows = []
    for f in await db.list_automation_flows(project_id):
        versions = await db.list_flow_versions(project_id, f["id"])
        flows.append({"flow_id": f["id"], "name": f["name"], "module": f.get("module", ""),
                      "versions": [{"id": v["id"], "version_number": v["version_number"], "status": v["status"],
                                    "source": v.get("source", ""), "steps": len(v.get("steps") or []),
                                    "imported_test": _already_imported(project_id, "flow_version", v["id"])}
                                   for v in versions]})
    tests = []
    for tc in sorted(await db.get_active_definition_tc_entity_ids(project_id)):
        d = await db.get_active_executable_test_definition(project_id, tc)
        if d:
            tests.append({"id": d["id"], "tc_id": d["tc_id"], "tc_entity_id": tc, "version": d["version"],
                          "steps": len(d.get("steps") or []),
                          "imported_test": _already_imported(project_id, "executable_test", d["id"])})
    return {"flow_versions": flows, "executable_tests": tests}


def _tag(fmt: str, legacy_id: int) -> str:
    return f"migrated:{fmt}:{int(legacy_id)}"


def _already_imported(project_id: int, fmt: str, legacy_id: int) -> Optional[dict]:
    tag = _tag(fmt, legacy_id)
    for t in store.list_tests(project_id, "test"):
        if tag in (t.get("tags") or []):
            return {"id": t["id"], "test_key": t["test_key"], "name": t["name"]}
    return None


async def _load(project_id: int, fmt: str, legacy_id: int) -> Tuple[dict, str, Dict[int, dict]]:
    import core.database as db
    if fmt == "flow_version":
        v = await db.get_flow_version(project_id, legacy_id)
        if not v:
            raise LookupError("Legacy flow version not found in this project")
        flow = await db.get_automation_flow(project_id, v["flow_id"]) or {}
        name = f"{flow.get('name') or 'Flow'} (v{v['version_number']})"
        objs: Dict[int, dict] = {}
        for oid in v.get("object_refs") or []:
            if not isinstance(oid, int):
                continue
            o = await db.get_automation_object(project_id, oid)          # project-scoped
            if not o:
                continue
            cur = await db.get_current_object_locators(project_id, oid)
            cands, skipped = _legacy_object_candidates((cur or {}).get("locator_candidates") or [])
            objs[oid] = {"name": o.get("semantic_name") or f"object {oid}", "page": o.get("oracle_page") or "",
                         "candidates": cands, "skipped": skipped, "module": o.get("oracle_module") or ""}
        return v, name, objs
    if fmt == "executable_test":
        d = await db.get_executable_test_definition_by_id(project_id, legacy_id)
        if not d:
            raise LookupError("Legacy executable test not found in this project")
        return d, f"{d.get('tc_id') or 'Test'} (automated v{d.get('version', 1)})", {}
    raise MigrationRejected(f"Unsupported legacy format {fmt!r}")


async def preview(project_id: int, fmt: str, legacy_id: int) -> dict:
    src, name, objs = await _load(project_id, fmt, legacy_id)
    try:
        defn, report = convert(fmt, src, objs)
    except MigrationRejected as e:
        return {"result": "REJECTED", "reason": str(e), "name": name}
    report["name"] = name
    report["already_imported"] = _already_imported(project_id, fmt, legacy_id)
    report["objects_to_import"] = [{"legacy_id": k, "name": o["name"], "locators": len(o["candidates"]),
                                    "locators_not_mapped": o["skipped"]} for k, o in objs.items()]
    report["definition"] = defn
    return report


async def import_one(project_id: int, user_id: int, fmt: str, legacy_id: int, folder: str = "Migrated") -> dict:
    existing = _already_imported(project_id, fmt, legacy_id)
    if existing:
        return {"result": "ALREADY_IMPORTED", "test": existing}
    src, name, objs = await _load(project_id, fmt, legacy_id)
    original = copy.deepcopy(src)
    defn, report = convert(fmt, src, objs)          # raises MigrationRejected: nothing written
    # legacy repository objects become Studio objects (deduplicated)
    for legacy_oid, o in objs.items():
        if not o["candidates"]:
            report["notes"].append(f"Legacy object '{o['name']}' had no usable locator ({', '.join(o['skipped']) or 'none'}); not imported.")
            continue
        found = store.find_object(project_id, defn["application"], o["page"], o["candidates"])
        sid = found["id"] if found else store.create_object(project_id, user_id, o["name"], o["candidates"], page=o["page"],
                                                            application_type=defn["application"])["id"]
        report["objects_imported"].append({"legacy_id": legacy_oid, "object_id": sid, "name": o["name"], "reused": bool(found)})
        if o["skipped"]:
            report["notes"].append(f"Object '{o['name']}': locators not mapped: {', '.join(o['skipped'])}")
    if objs and not any(isinstance(s, dict) and (s.get("object_id") or s.get("object_ref")) for s in src.get("steps") or []):
        report["notes"].append("The older format linked objects to the flow, not to individual steps. They were added to the "
                               "Object Repository; choose them on the steps that need them.")
    needs_review = bool(report["review_required"] or report["needs_locator"] or report["approximated"] or report["unsupported"])
    t = store.create_test(project_id, user_id, name, defn, folder=folder, origin="migrated",
                          review_status="NEEDS_REVIEW" if needs_review else "HUMAN_AUTHORED",
                          tags=["migrated", _tag(fmt, legacy_id)], change_note=f"Imported from the older {fmt.replace('_', ' ')} format")
    store.log_test_event(project_id, t["id"], user_id, "MIGRATED", {"format": fmt, "legacy_id": legacy_id,
                                                                  "report": {k: v for k, v in report.items() if k != "definition"},
                                                                  "original": original})
    report["test"] = {"id": t["id"], "test_key": t["test_key"], "name": t["name"], "review_status": t.get("review_status")}
    return report
