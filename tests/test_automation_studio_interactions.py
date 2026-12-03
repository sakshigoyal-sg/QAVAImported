"""Model, recorder-normaliser and healing rules for the richer interactions (no browser here;
the real-browser proof is tests/test_automation_studio_lab.py)."""
import pytest

from core.automation_studio import model, normalizer
from core.automation_studio import worker as studio_worker


def _step(action, **kw):
    n = {"id": "s1", "type": "step", "action": action}
    n.update(kw)
    return n


def _defn(*nodes):
    return {"schema": "qava.flow/1", "application": "generic_web", "parameters": [], "nodes": list(nodes)}


def _lit(v):
    return {"kind": "literal", "value": v}


TARGET = {"candidates": [{"strategy": "role", "value": "button:Save"}]}


def test_new_actions_validate_and_need_capability_3():
    ok = _defn(
        _step("right_click", target=TARGET),
        dict(_step("scroll", value=_lit("down:600")), id="s2"),
        dict(_step("scroll_into_view", target=TARGET), id="s3"),
        dict(_step("drag_drop", target=TARGET, params={"to": TARGET}), id="s4"),
        dict(_step("download", target=TARGET, params={"filename_contains": "report", "max_mb": 20}, variable="file"), id="s5"),
        dict(_step("handle_dialog", value=_lit("accept:Quarterly"), params={"message_contains": "Delete"}), id="s6"))
    assert model.validate_definition(ok) == []
    assert model.required_capability(ok) == 3 == model.ENGINE_CAPABILITY
    old = _defn(_step("click", target=TARGET))
    assert model.required_capability(old) == 1


@pytest.mark.parametrize("node,fragment", [
    (_step("scroll", value=_lit("sideways")), "scroll takes"),
    (_step("handle_dialog", value=_lit("maybe")), "accept or dismiss"),
    (_step("drag_drop", target=TARGET, params={}), "drop target"),
    (_step("drag_drop", target=TARGET, params={"to": {"candidates": []}}), "drop target"),
    (_step("download", target=TARGET, params={"max_mb": 500}), "between 1 and 200"),
    (_step("download", target=TARGET, params={"filename_contains": 5}), "must be text"),
])
def test_bad_interaction_settings_are_refused_with_a_reason(node, fragment):
    errors = model.validate_definition(_defn(node))
    assert any(fragment in e for e in errors), errors


def test_interaction_descriptions_read_plainly():
    assert model.describe_step(_step("drag_drop", target={"candidates": [{"strategy": "text", "value": "Task A"}]},
                                     params={"to": {"candidates": [{"strategy": "text", "value": "Done column"}]}})) \
        == "Drag Task A onto Done column"


def _ev(seq, type, **kw):
    e = {"seq": seq, "type": type, "url": "https://app.example.test/orders/12", "title": "Orders"}
    e.update(kw)
    return e


def _el(label, tag="button", **kw):
    e = {"tag": tag, "role": tag, "name": label, "label": label, "attributes": {"id": label.lower().replace(" ", "-")}}
    e.update(kw)
    return e


def test_recorder_turns_a_context_menu_into_a_right_click_and_keeps_where_it_was():
    events = [_ev(1, "navigate"), _ev(2, "contextmenu", element=_el("Invoice 1001", "row"))]
    d, _, _ = normalizer.normalize(events, "generic_web", "https://app.example.test")
    step = d["nodes"][-1]
    assert step["action"] == "right_click"
    assert step["page"] == {"path": "/orders/12", "title": "Orders"}


def test_frame_identity_from_the_recorder_is_kept_as_recorded():
    events = [_ev(1, "navigate"), _ev(2, "click", element=_el("Continue"), frame_path="name:outer/title:Payments%20widget")]
    _, specs, _ = normalizer.normalize(events, "generic_web", "https://app.example.test")
    assert specs[0]["frame_path"] == "name:outer/title:Payments%20widget"


def test_closed_shadow_component_is_reported_to_the_recorder_user():
    events = [_ev(1, "navigate"), _ev(2, "click", element=_el("Secret widget", closed_shadow_host=True))]
    _, _, warnings = normalizer.normalize(events, "generic_web", "https://app.example.test")
    assert any("closed shadow root" in w for w in warnings)


def test_healing_can_be_switched_off(monkeypatch):
    added = []
    monkeypatch.setattr(studio_worker.store, "add_healing", lambda pid, data: added.append(data) or {"id": 1})
    rec = {"status": "FAILED", "suggestion": {"candidates": [{"strategy": "role", "value": "button:Save"}], "confidence": 0.9},
           "candidates": [], "node_id": "n"}
    monkeypatch.setenv("STUDIO_HEALING", "off")
    studio_worker.on_step_recorded(1, 1, 1, rec)
    assert added == []
    monkeypatch.setenv("STUDIO_HEALING", "suggest")
    studio_worker.on_step_recorded(1, 1, 1, rec)
    assert len(added) == 1


def test_healing_review_says_why_how_sure_and_whether_data_changes(monkeypatch):
    from core.automation_studio import intelligence
    monkeypatch.setattr(intelligence.store, "objects_used_by", lambda pid: {})
    monkeypatch.setattr(intelligence.store, "get_test", lambda pid, tid: {"id": tid, "test_key": "T1", "name": "t", "state": "DRAFT"})
    node = {"id": "n1", "type": "step", "action": "click", "target": TARGET, "mutating": True}
    monkeypatch.setattr(intelligence.store, "get_version", lambda pid, tid, *a: {"definition": _defn(node)})
    h = {"id": 1, "kind": "locator_rediscovery", "test_id": 7, "node_id": "n1", "run_id": 3, "confidence": 0.9,
         "current": [{"strategy": "role", "value": "button:Save"}], "proposed": [{"strategy": "test_id", "value": "save"}],
         "evidence": {"observed": {"text": "Save"}}}
    rv = intelligence.explain_healing(1, h)
    assert rv["confidence_level"] == "high" and rv["data_changing"] is True and rv["auto_applied"] is False
    assert any("same text" in r for r in rv["reasons"]) and any("close match" in r for r in rv["reasons"])
    h["confidence"] = 0.4
    node["mutating"] = False
    rv = intelligence.explain_healing(1, h)
    assert rv["confidence_level"] == "low" and rv["data_changing"] is False
