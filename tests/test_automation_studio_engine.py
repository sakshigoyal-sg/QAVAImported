"""Automation Studio engine: the mandatory execution quality gates, with a
scripted driver (no browser, no database). The real browser path is covered by
tests/test_automation_studio_e2e.py."""
from typing import Dict, List

import pytest

from core.automation_studio import adapters
from core.automation_studio.engine import Engine, EngineContext, StepOutcome
from core.automation_studio.model import SCHEMA, validate_definition


class ScriptedDriver:
    """Test double. fail_on: node_id -> message; visible: set of candidate values."""

    def __init__(self, fail_on: Dict[str, str] = None, visible=()):
        self.fail_on = fail_on or {}
        self.visible = set(visible)
        self.calls: List[tuple] = []

    def perform(self, step, allow_retry):
        self.calls.append((step.node_id, step.action, step.value, allow_retry))
        if step.node_id in self.fail_on:
            return StepOutcome(ok=False, message=self.fail_on[step.node_id])
        return StepOutcome(ok=True, message="ok", actual=step.expected or "")

    def condition(self, kind, candidates, frame_path):
        return any(c["value"] in self.visible for c in candidates)

    def screenshot(self, label):
        return ""

    def close(self):
        pass


def _ctx(records, revalidate=lambda: None, cancelled=lambda: False, components=None, secrets=None, datasets=None):
    return EngineContext(project_id=1, application="generic_web",
                         resolve_component=lambda cid, v: (components or {}).get(cid),
                         resolve_object=lambda oid: None,
                         resolve_secret=lambda n: (secrets or {}).get(n),
                         resolve_dataset=lambda d: (datasets or {}).get(d),
                         revalidate=revalidate, cancelled=cancelled, record=records.append, log=lambda m: None)


T = lambda v: {"candidates": [{"strategy": "label", "value": v}], "description": v}


def _flow(nodes):
    return {"schema": SCHEMA, "application": "generic_web", "parameters": [], "nodes": nodes}


def step(i, action, target=None, value=None, spec=None, **kw):
    n = {"id": i, "type": "step", "action": action}
    if target:
        n["target"] = T(target)
    if value is not None:
        n["value"] = {"kind": "literal", "value": value}
    if spec is not None:
        n["value"] = spec
    n.update(kw)
    return n


def test_no_assertions_is_not_verified_never_passed():
    recs = []
    v = Engine(ScriptedDriver(), _ctx(recs)).run(_flow([step("a", "navigate", value="/"), step("b", "click", "Go")]))
    assert v.status == "NOT_VERIFIED"
    assert all(r["status"] == "PASSED" for r in recs)


def test_passes_only_with_a_passed_check():
    recs = []
    v = Engine(ScriptedDriver(), _ctx(recs)).run(_flow([step("a", "click", "Go"),
                                                        step("b", "assert_text", "Status", "Done")]))
    assert v.status == "PASSED" and v.assertions_passed == 1


def test_failure_keeps_remaining_steps_visible_as_not_run():
    recs = []
    nodes = [step(f"s{i}", "click", f"B{i}") for i in range(1, 7)]
    v = Engine(ScriptedDriver(fail_on={"s3": "not found"}), _ctx(recs)).run(_flow(nodes))
    assert v.status == "FAILED"
    assert [r["status"] for r in recs] == ["PASSED", "PASSED", "FAILED", "NOT_RUN", "NOT_RUN", "NOT_RUN"]
    assert [r["path"] for r in recs] == ["1", "2", "3", "4", "5", "6"]


def test_nested_failure_marks_inner_and_outer_remaining_steps():
    recs = []
    nodes = [{"id": "g", "type": "group", "name": "Stage", "children": [step("a", "click", "A"), step("b", "click", "B")]},
             step("c", "click", "C")]
    Engine(ScriptedDriver(fail_on={"a": "x"}), _ctx(recs)).run(_flow(nodes))
    assert [(r["path"], r["status"]) for r in recs] == [("1.1", "FAILED"), ("1.2", "NOT_RUN"), ("2", "NOT_RUN")]


def test_mutating_steps_are_never_retried():
    d = ScriptedDriver()
    Engine(d, _ctx([])).run(_flow([step("a", "click", "Submit", mutating=True), step("b", "click", "Next")]))
    assert d.calls[0][3] is False and d.calls[1][3] is True


def test_revoked_scope_blocks_and_stops():
    recs = []
    state = {"n": 0}

    def reval():
        state["n"] += 1
        if state["n"] >= 2:
            raise PermissionError("revoked")
    v = Engine(ScriptedDriver(), _ctx(recs, revalidate=reval)).run(
        _flow([step("a", "click", "A"), step("b", "click", "B"), step("c", "assert_visible", "C")]))
    assert v.status == "BLOCKED"
    assert [r["status"] for r in recs] == ["PASSED", "BLOCKED", "NOT_RUN"]


def test_cancel_marks_cancelled():
    recs = []
    v = Engine(ScriptedDriver(), _ctx(recs, cancelled=lambda: True)).run(_flow([step("a", "click", "A")]))
    assert v.status == "CANCELLED" and recs[0]["status"] == "CANCELLED"


def test_branch_not_taken_is_recorded_skipped():
    recs = []
    nodes = [{"id": "i", "type": "if", "condition": {"kind": "element_visible", "target": T("Warning")},
              "then": [step("t", "click", "Dismiss")], "else": [step("e", "click", "Continue")]},
             step("z", "assert_visible", "Done")]
    v = Engine(ScriptedDriver(visible=()), _ctx(recs)).run(_flow(nodes))
    assert v.status == "PASSED"
    st = {r["node_id"]: r["status"] for r in recs}
    assert st["t"] == "SKIPPED" and st["e"] == "PASSED"


def test_recovery_runs_but_failure_still_counts():
    recs = []
    nodes = [{"id": "tr", "type": "try", "children": [step("a", "click", "A")], "recovery": [step("r", "click", "Close")]},
             step("b", "assert_visible", "B")]
    v = Engine(ScriptedDriver(fail_on={"a": "boom"}), _ctx(recs)).run(_flow(nodes))
    assert v.status == "FAILED"
    st = {r["node_id"]: r["status"] for r in recs}
    assert st["r"] == "PASSED" and st["b"] == "PASSED"


def test_failed_mutating_step_inside_try_still_stops_the_run():
    recs = []
    nodes = [{"id": "tr", "type": "try", "children": [step("a", "click", "Submit", mutating=True)],
              "recovery": [step("r", "click", "Close")]}, step("b", "click", "B")]
    Engine(ScriptedDriver(fail_on={"a": "boom"}), _ctx(recs)).run(_flow(nodes))
    st = {r["node_id"]: r["status"] for r in recs}
    assert "r" not in st and st["b"] == "NOT_RUN"


def test_component_inputs_and_secret_never_recorded():
    recs = []
    comp = {"name": "Login", "version": 1, "definition": _flow([
        step("c1", "fill", "User", spec={"kind": "variable", "name": "user"}),
        step("c2", "fill", "Password", spec={"kind": "variable", "name": "pw"})])}
    nodes = [{"id": "k", "type": "component", "component_id": 5,
              "inputs": {"user": {"kind": "literal", "value": "alice"}, "pw": {"kind": "secret", "name": "app_pw"}}},
             step("z", "assert_visible", "Home")]
    d = ScriptedDriver()
    v = Engine(d, _ctx(recs, components={5: comp}, secrets={"app_pw": "S3cr3t-Canary"})).run(_flow(nodes))
    assert v.status == "PASSED"
    assert ("c2", "fill", "S3cr3t-Canary", True) in d.calls       # the driver receives the secret
    assert "S3cr3t-Canary" not in repr(recs)                      # no record contains it


def test_missing_secret_blocks():
    recs = []
    v = Engine(ScriptedDriver(), _ctx(recs)).run(_flow([step("a", "fill", "Password",
                                                             spec={"kind": "secret", "name": "nope"})]))
    assert v.status == "BLOCKED"


def test_dataset_iterations_and_rows_loop():
    recs = []
    d = ScriptedDriver()
    nodes = [step("a", "fill", "Supplier", spec={"kind": "variable", "name": "supplier"}),
             step("b", "assert_value", "Supplier", spec={"kind": "variable", "name": "supplier"})]
    v = Engine(d, _ctx(recs)).run(_flow(nodes), iterations=[{"supplier": "Acme"}, {"supplier": "Globex"}])
    assert v.status == "PASSED" and v.assertions_passed == 2
    assert [c[2] for c in d.calls if c[0] == "a"] == ["Acme", "Globex"]
    assert {r["iteration"] for r in recs} == {"Row 1", "Row 2"}


def test_loop_times_and_while_visible_cap():
    recs = []
    v = Engine(ScriptedDriver(visible={"More"}), _ctx(recs)).run(_flow([
        {"id": "l", "type": "loop", "mode": "while_visible", "max_iterations": 3,
         "condition": {"target": T("More")}, "children": [step("c", "click", "More")]}]))
    assert v.status == "FAILED" and "safety limit" in v.reason


def test_adapter_action_expands_with_bound_params():
    d = ScriptedDriver()
    node = {"id": "x", "type": "step", "action": "oracle_fusion.select_lov",
            "params": {"field": {"kind": "literal", "value": "Supplier"}, "value": {"kind": "variable", "name": "sup"}}}
    Engine(d, _ctx([])).run(_flow([node]), variables={"sup": "Acme Corporation"})
    acts = [(c[1], c[2]) for c in d.calls]
    assert ("fill", "Acme Corporation") in acts and acts[-2][0] == "click"


def test_validation_refuses_typed_password_and_unknown_actions():
    bad = _flow([step("a", "fill", "Password", "hunter2"), step("b", "teleport")])
    errs = validate_definition(bad, adapters.all_action_meta())
    assert any("secret reference" in e for e in errs) and any("unknown action" in e for e in errs)
    ok = _flow([step("a", "fill", "Password", spec={"kind": "secret", "name": "pw"})])
    assert validate_definition(ok, adapters.all_action_meta()) == []


# ── WS4: hover / assert_url / assert_count / assert_hidden / assert_enabled ──

def test_hover_is_not_an_assertion_and_the_assert_variants_count_as_checks():
    recs = []
    nodes = [
        step("h", "hover", "Menu"),
        step("u", "assert_url", value="/orders/123"),
        step("c", "assert_count", "Row", "3"),
        step("hd", "assert_hidden", "Spinner"),
        step("en", "assert_enabled", "Submit"),
    ]
    v = Engine(ScriptedDriver(), _ctx(recs)).run(_flow(nodes))
    assert v.status == "PASSED" and v.assertions_passed == 4
    by_id = {r["node_id"]: r for r in recs}
    assert by_id["h"]["status"] == "PASSED" and by_id["h"]["is_assertion"] is False
    for nid in ("u", "c", "hd", "en"):
        assert by_id[nid]["status"] == "PASSED" and by_id[nid]["is_assertion"] is True


def test_hover_failure_is_recorded_but_not_a_check_failure():
    recs = []
    v = Engine(ScriptedDriver(fail_on={"h": "menu not found"}), _ctx(recs)).run(
        _flow([step("h", "hover", "Menu"), step("z", "assert_visible", "Done")]))
    assert v.status == "FAILED"
    by_id = {r["node_id"]: r for r in recs}
    assert by_id["h"]["status"] == "FAILED" and by_id["h"]["is_assertion"] is False
    assert by_id["z"]["status"] == "NOT_RUN"


# ── WS4: generated values and variable resolution ────────────────────────────

def test_generated_value_matches_its_pattern():
    recs = []
    d = ScriptedDriver()
    nodes = [{"id": "a", "type": "step", "action": "set_variable", "variable": "order_ref",
              "value": {"kind": "generated", "pattern": "ORD-{rand4}-{date}"}},
             step("b", "assert_variable", variable="order_ref",
                  spec={"kind": "literal", "value": r"ORD-\d{4}-\d{4}-\d{2}-\d{2}"}, match="regex")]
    v = Engine(d, _ctx(recs)).run(_flow(nodes))
    assert v.status == "PASSED" and v.assertions_passed == 1


def test_variable_value_resolves_from_a_previously_set_variable():
    recs = []
    d = ScriptedDriver()
    nodes = [{"id": "a", "type": "step", "action": "set_variable", "variable": "supplier_name",
              "value": {"kind": "literal", "value": "Acme Corp"}},
             step("b", "fill", "Supplier", spec={"kind": "variable", "name": "supplier_name"}),
             step("c", "assert_variable", variable="supplier_name",
                  spec={"kind": "literal", "value": "Acme Corp"})]
    v = Engine(d, _ctx(recs)).run(_flow(nodes))
    assert v.status == "PASSED"
    assert ("b", "fill", "Acme Corp", True) in d.calls


# ── WS4: times-loop ───────────────────────────────────────────────────────────

def test_times_loop_runs_the_body_the_exact_number_of_times():
    # NOTE: the existing test_loop_times_and_while_visible_cap (above) is
    # misleadingly named — it only exercises a while_visible loop. This is the
    # first real coverage of the "times" loop mode.
    recs = []
    d = ScriptedDriver()
    nodes = [{"id": "l", "type": "loop", "mode": "times", "count": 3,
              "children": [step("c", "click", "Repeat")]}]
    v = Engine(d, _ctx(recs)).run(_flow(nodes))
    assert v.status == "NOT_VERIFIED"
    assert len([c for c in d.calls if c[0] == "c"]) == 3
    assert [r["iteration"] for r in recs] == ["#1", "#2", "#3"]


def test_times_loop_is_capped_by_max_iterations():
    recs = []
    d = ScriptedDriver()
    nodes = [{"id": "l", "type": "loop", "mode": "times", "count": 10, "max_iterations": 2,
              "children": [step("c", "click", "Repeat")]}]
    Engine(d, _ctx(recs)).run(_flow(nodes))
    assert len([c for c in d.calls if c[0] == "c"]) == 2


# ── Unified model (2026-11): windows, API steps, "wait until", secret taint ──

import httpx  # noqa: E402

from core.automation_studio import api_step  # noqa: E402
from core.automation_studio import model as _model  # noqa: E402


def _api(handler, conns=None, secrets=None):
    conns = conns or {"erp": {"name": "erp", "base_url": "https://erp.example.test/api", "auth_type": "none"}}
    return api_step.ApiExecutor(lambda n: conns.get(n), lambda n: (secrets or {}).get(n),
                                transport=httpx.MockTransport(handler))


def _run_api(defn, handler, conns=None, secrets=None, driver=None, clock=None):
    recs = []
    t = clock or {"now": 0.0}
    ctx = EngineContext(project_id=1, application="generic_web", resolve_component=lambda *a: None,
                        resolve_object=lambda o: None, resolve_secret=lambda n: (secrets or {}).get(n),
                        resolve_dataset=lambda d: None, revalidate=lambda: None, cancelled=lambda: False,
                        record=recs.append, log=lambda m: None, api=_api(handler, conns, secrets),
                        sleep=lambda s: t.__setitem__("now", t["now"] + s), now=lambda: t["now"])
    drv = driver or ScriptedDriver()
    return Engine(drv, ctx).run(defn), recs, drv


def _req(nid, **p):
    return {"id": nid, "type": "step", "action": "api_request", "params": dict({"connection": "erp"}, **p)}


def _lit(v):
    return {"kind": "literal", "value": v}


def _defn(nodes):
    return {"schema": "qava.flow/1", "application": "generic_web", "parameters": [], "nodes": nodes}


def test_old_definitions_need_capability_1_and_new_ones_2():
    old = _defn([{"id": "a", "type": "step", "action": "navigate", "value": _lit("/")}])
    assert _model.required_capability(old) == 1 and _model.validate_definition(old) == []
    new = _defn([_req("a", method="GET", path="/x")])
    assert _model.required_capability(new) == 2 and _model.validate_definition(new) == []


def test_api_value_flows_into_a_ui_step_and_back():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"items": [{"Name": "Acme", "Id": 42}], "status": "OPEN"})
    d = _defn([
        {"id": "s", "type": "step", "action": "set_variable", "variable": "supplier", "value": _lit("Acme")},
        _req("a", method="GET", path="/suppliers", query={"q": "${supplier}"}),
        {"id": "x", "type": "step", "action": "extract_response", "variable": "sid",
         "params": {"source": "json", "path": "items[?Name=Acme].Id"}},
        {"id": "f", "type": "step", "action": "fill", "value": _lit("ID-${sid}"),
         "target": {"candidates": [{"strategy": "label", "value": "Supplier"}]}},
        {"id": "c", "type": "step", "action": "assert_response", "match": "equals", "value": _lit("OPEN"),
         "params": {"source": "json", "path": "status"}},
    ])
    assert _model.validate_definition(d) == []
    v, recs, drv = _run_api(d, handler)
    assert v.status == "PASSED", (v.reason, recs)
    assert seen["url"] == "https://erp.example.test/api/suppliers?q=Acme"
    assert [c for c in drv.calls if c[1] == "fill"][0][2] == "ID-42"       # API value typed into the page
    api_rec = next(r for r in recs if r["action"] == "api_request")
    assert api_rec["detail"]["response"]["status"] == 200 and api_rec["detail"]["request"]["method"] == "GET"


def test_api_error_status_fails_and_mutating_call_is_never_resent():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        raise httpx.ConnectError("down")
    post = _defn([_req("a", method="POST", path="/invoices", body_type="json", body={"n": 1})])
    v, recs, _ = _run_api(post, handler)
    assert v.status == "FAILED" and calls["n"] == 1 and recs[0]["mutating"] is True
    calls["n"] = 0
    v, recs, _ = _run_api(_defn([_req("a", method="GET", path="/x")]), handler)
    assert v.status == "FAILED" and calls["n"] == 2 and "connection problem" in recs[0]["message"].lower()
    v, recs, _ = _run_api(_defn([_req("a", method="GET", path="/x")]), lambda r: httpx.Response(500, text="boom"))
    assert v.status == "FAILED" and "error status: 500" in recs[0]["message"]
    v, recs, _ = _run_api(_defn([_req("a", method="GET", path="/x", expect_status="404"),
                                 {"id": "c", "type": "step", "action": "assert_response", "value": _lit("404"),
                                  "params": {"source": "status"}}]), lambda r: httpx.Response(404))
    assert v.status == "PASSED"                                             # a negative test may expect an error


def test_request_cannot_leave_its_connection():
    hosts = []
    for path in ("//evil.example/x", "@evil.example/x", "/../../x", "\\\\evil.example/x"):
        _run_api(_defn([_req("a", method="GET", path=path)]),
                 lambda r: hosts.append(r.url.host) or httpx.Response(200))
    assert set(hosts) <= {"erp.example.test"}, hosts                       # never another host
    bad = _defn([_req("a", method="GET", path="https://evil.example/x")])
    assert any("not a full URL" in e for e in _model.validate_definition(bad))
    v, recs, _ = _run_api(_defn([_req("a", connection="nope", path="/x")]), lambda r: httpx.Response(200))
    assert v.status == "BLOCKED" and "not defined" in recs[0]["message"]


def test_secrets_are_masked_in_api_records_and_stay_secret_in_variables():
    secrets = {"erp_pw": "S3cret-Value-1", "tok": "tok-ABCDEFGH"}
    conns = {"erp": {"name": "erp", "base_url": "https://erp.example.test", "auth_type": "basic",
                     "username": "svc", "secret_name": "erp_pw"}}

    def handler(request):
        assert request.headers["authorization"].startswith("Basic ")
        assert request.headers["x-token"] == "tok-ABCDEFGH"
        return httpx.Response(200, json={"echo": "tok-ABCDEFGH", "session": "sess-12345678"},
                              headers={"Set-Cookie": "sid=abc"})
    d = _defn([
        _req("a", method="GET", path="/me", headers={"X-Token": "${secret:tok}"}),
        {"id": "x", "type": "step", "action": "extract_response", "variable": "session",
         "params": {"source": "json", "path": "session", "sensitive": True}},
        {"id": "s", "type": "step", "action": "set_variable", "variable": "copy", "value": _lit("x-${session}")},
        {"id": "v", "type": "step", "action": "assert_variable", "variable": "copy", "match": "contains",
         "value": _lit("x-")},
    ])
    assert sorted(_model.referenced_secrets(d)) == ["tok"]
    v, recs, _ = _run_api(d, handler, conns=conns, secrets=secrets)
    assert v.status == "PASSED", (v.reason, recs)
    blob = repr(recs)
    for leaked in ("S3cret-Value-1", "tok-ABCDEFGH", "sess-12345678", "sid=abc"):
        assert leaked not in blob, leaked


def test_wait_until_polls_then_passes_and_times_out_as_a_failure():
    state = {"n": 0}

    def handler(request):
        state["n"] += 1
        return httpx.Response(200, json={"status": "SUCCEEDED" if state["n"] >= 3 else "RUNNING"})

    def loop(timeout):
        return _defn([
            {"id": "l", "type": "loop", "mode": "until", "interval_seconds": 10, "timeout_seconds": timeout,
             "condition": {"kind": "variable_in", "variable": "st", "values": ["SUCCEEDED", "WARNING"]},
             "children": [_req("a", method="GET", path="/jobs/1"),
                          {"id": "x", "type": "step", "action": "extract_response", "variable": "st",
                           "params": {"source": "json", "path": "status"}}]},
            {"id": "c", "type": "step", "action": "assert_variable", "variable": "st", "value": _lit("SUCCEEDED")},
        ])
    assert _model.validate_definition(loop(300)) == []
    clock = {"now": 0.0}
    v, recs, _ = _run_api(loop(300), handler, clock=clock)
    assert v.status == "PASSED" and state["n"] == 3 and clock["now"] == 20.0
    assert any(r["action"] == "wait_until" and "after 3 checks" in r["message"] for r in recs)
    state["n"] = -100
    v, recs, _ = _run_api(loop(25), handler)
    assert v.status == "FAILED" and "did not complete in time" in v.reason
    assert recs[-1]["status"] == "NOT_RUN"                                  # the check after the wait is listed, not dropped


def test_soap_request_and_xml_checks():
    def handler(request):
        assert request.headers["soapaction"] == '"urn:getStatus"' and b"<id>7</id>" in request.content
        return httpx.Response(200, text='<env:Envelope xmlns:env="http://schemas.xmlsoap.org/soap/envelope/">'
                                        '<env:Body><ns:result xmlns:ns="urn:x" code="A1"><ns:status>DONE</ns:status>'
                                        '</ns:result></env:Body></env:Envelope>')
    d = _defn([
        {"id": "s", "type": "step", "action": "set_variable", "variable": "id", "value": _lit("7")},
        _req("a", method="POST", path="/soap", body_type="soap", soap_action="urn:getStatus", mutating=False,
             body="<Envelope><Body><get><id>${id}</id></get></Body></Envelope>"),
        {"id": "c", "type": "step", "action": "assert_response", "value": _lit("DONE"),
         "params": {"source": "xml", "path": "Body/result/status"}},
        {"id": "x", "type": "step", "action": "extract_response", "variable": "code",
         "params": {"source": "xml", "path": "result/@code"}},
        {"id": "v", "type": "step", "action": "assert_variable", "variable": "code", "value": _lit("A1")},
    ])
    assert _model.validate_definition(d) == []
    v, recs, _ = _run_api(d, handler)
    assert v.status == "PASSED", (v.reason, [r["message"] for r in recs])


def test_xml_entity_expansion_is_refused():
    bomb = '<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><l>&b;</l>'
    with pytest.raises(api_step.PathError):
        api_step.xml_path(bomb, "l")


def test_window_steps_reach_the_driver_and_validate():
    d = _defn([
        {"id": "a", "type": "step", "action": "click", "target": {"candidates": [{"strategy": "text", "value": "Open"}]}},
        {"id": "w", "type": "step", "action": "wait_for_window", "value": _lit("invoice")},
        {"id": "c", "type": "step", "action": "assert_visible",
         "target": {"candidates": [{"strategy": "text", "value": "Total"}]}},
        {"id": "x", "type": "step", "action": "close_window"},
        {"id": "m", "type": "step", "action": "switch_window", "value": _lit("main")},
    ])
    assert _model.validate_definition(d) == []
    v, recs, drv = _run_api(d, lambda r: httpx.Response(200))
    assert v.status == "PASSED"
    assert [c[1] for c in drv.calls] == ["click", "wait_for_window", "assert_visible", "close_window", "switch_window"]


def test_oracle_wait_helpers_expand_into_a_poll_and_a_check():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        n = len(seen)
        if "erpintegrations" in str(request.url):
            return httpx.Response(200, json={"items": [{"ReqstId": "14557", "RequestStatus": "SUCCEEDED" if n >= 2 else "RUNNING"}]})
        return httpx.Response(200, json={"status": "FAILED"})
    conns = {"fusion": {"name": "fusion", "base_url": "https://pod.example.test/fscmRestApi/resources/11.13.18.05", "auth_type": "none"},
             "oic": {"name": "oic", "base_url": "https://oic.example.test", "auth_type": "none"}}
    ess = _defn([
        {"id": "s", "type": "step", "action": "set_variable", "variable": "req", "value": _lit("14557")},
        {"id": "w", "type": "step", "action": "oracle_fusion.wait_for_scheduled_process",
         "params": {"connection": _lit("fusion"), "request_id": {"kind": "variable", "name": "req"}}}])
    assert _model.validate_definition(ess, adapters.all_action_meta()) == []
    v, recs, _ = _run_api(ess, handler, conns=conns)
    assert v.status == "PASSED", (v.reason, [(r["action"], r["status"], r["message"]) for r in recs])
    assert seen[0] == "https://pod.example.test/fscmRestApi/resources/11.13.18.05/erpintegrations?finder=ESSJobStatusRF;requestId=14557"
    assert len(seen) == 2
    seen.clear()
    oic = _defn([{"id": "w", "type": "step", "action": "oracle_fusion.wait_for_integration",
                  "params": {"connection": _lit("oic"), "instance_id": _lit("abc123"), "integration_instance": _lit("svc1")}}])
    v, recs, _ = _run_api(oic, handler, conns=conns)
    assert seen == ["https://oic.example.test/ic/api/integration/v1/monitoring/instances/abc123?integrationInstance=svc1"]
    assert v.status == "FAILED" and "did not match" in v.reason.lower()       # a failed integration fails the test at once
