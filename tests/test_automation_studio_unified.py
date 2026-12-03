"""Unified UI + window + API automation (2026-11): recorder window events and
inserted steps, API connections, a mixed UI/API run stored with its request and
response, and a real-browser run across a popup and a new tab.

Fixture application and a local stub API only; never Oracle Fusion."""
import functools
import http.server
import json
import threading

import pytest

from core.automation_studio import normalizer, store, worker
from core.automation_studio.engine import Engine, EngineContext
from core.database import create_project

from test_automation_studio_ui import FIXTURE, _Quiet, _api, _user, qava  # noqa: F401

pytestmark = pytest.mark.anyio


def _ev(seq, type_, tab=None, **kw):
    e = {"seq": seq, "type": type_, "url": "https://app.example.test/p", "title": "P"}
    if tab:
        e["tab"] = tab
    e.update(kw)
    return e


def _el(label, tag="button"):
    return {"tag": tag, "role": tag, "name": label, "label": label, "attributes": {"id": label.lower().replace(" ", "-")}}


# ── recorder: windows ────────────────────────────────────────────────────────

def test_events_from_several_tabs_become_window_steps():
    events = [
        _ev(1, "navigate", "main"),
        _ev(2, "click", "main", element=_el("Open details")),
        _ev(3, "window_open", "window_2"),
        _ev(4, "navigate", "window_2"),                       # the page the popup opened with: not a step
        _ev(5, "input", "window_2", element=_el("Note", "input"), value="hello"),
        _ev(6, "click", "window_2", element=_el("Done")),
        _ev(7, "window_close", "window_2"),
        _ev(8, "click", "main", element=_el("Refresh")),
        _ev(9, "window_open", "window_3"),
        _ev(10, "click", "main", element=_el("Other")),       # back in main while window_3 is open
        _ev(11, "click", "window_3", element=_el("Total")),
    ]
    d, _, _ = normalizer.normalize(events, "generic_web", "https://app.example.test")
    got = [(n["action"], (n.get("value") or {}).get("value")) for n in d["nodes"]]
    assert got == [("navigate", "/p"), ("click", None), ("wait_for_window", "window_2"), ("fill", "hello"),
                   ("click", None), ("close_window", "window_2"), ("click", None),
                   ("wait_for_window", "window_3"), ("switch_window", "main"), ("click", None),
                   ("switch_window", "window_3"), ("click", None)], got
    assert [n["_win"] for n in d["nodes"]][3] == "window_2"


def test_a_recording_without_tab_information_is_unchanged():
    events = [_ev(1, "navigate"), _ev(2, "click", element=_el("Save"))]
    d, _, _ = normalizer.normalize(events, "generic_web", "https://app.example.test")
    assert [n["action"] for n in d["nodes"]] == ["navigate", "click"]


# ── recorder: a step added between two recorded actions ──────────────────────

def _api_node(**p):
    return {"type": "step", "action": "api_request", "params": dict({"connection": "erp", "method": "GET", "path": "/x"}, **p)}


def test_inserted_api_step_lands_between_recorded_steps_and_survives_reorder():
    events = [_ev(1, "navigate"), _ev(2, "click", element=_el("Create")), _ev(3, "click", element=_el("Submit"))]
    d, els, _ = normalizer.normalize(events, "generic_web", "https://app.example.test")
    edits, problems = normalizer.validate_edits({"inserted": [
        {"id": "i1", "after": "r2", "node": _api_node()},
        {"id": "i2", "after": "r2", "node": {"type": "step", "action": "extract_response", "variable": "id",
                                              "params": {"source": "json", "path": "Id"}}}]})
    assert problems == []
    out, _, _ = normalizer.apply_edits(d, els, edits)
    assert [n["id"] for n in out["nodes"]] == ["r1", "r2", "i1", "i2", "r3"]
    steps = normalizer.preview(out, els)
    assert steps[2]["inserted"] and steps[2]["label"].startswith("Call API GET /x")
    edits["removed"] = ["i2"]
    out, _, _ = normalizer.apply_edits(d, els, edits)
    assert [n["id"] for n in out["nodes"]] == ["r1", "r2", "i1", "r3"]
    final = normalizer.finalize_ids(out)
    assert all(not k.startswith("_") or k == "_el" for n in final["nodes"] for k in n)


def test_only_element_free_steps_can_be_inserted_and_bad_ones_are_refused():
    bad = [{"id": "i1", "after": "r1", "node": {"type": "step", "action": "click",
                                                 "target": {"candidates": [{"strategy": "text", "value": "x"}]}}},
           {"id": "i2", "after": "r1", "node": _api_node(path="https://evil.example/x")},
           {"id": "x9", "after": "r1", "node": _api_node()}]
    edits, problems = normalizer.validate_edits({"inserted": bad})
    assert edits["inserted"] == [] and len(problems) == 3
    until = {"type": "loop", "mode": "until", "interval_seconds": 5, "timeout_seconds": 60,
             "condition": {"kind": "variable_equals", "variable": "st", "equals": "DONE"},
             "children": [_api_node(), {"type": "step", "action": "extract_response", "variable": "st",
                                        "params": {"source": "json", "path": "status"}}]}
    edits, problems = normalizer.validate_edits({"inserted": [{"id": "i1", "after": "", "node": until}]})
    assert problems == [] and edits["inserted"][0]["node"]["mode"] == "until"


# ── API connections + a mixed UI/API run through the real worker ─────────────

class _StubApi(http.server.BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        raw = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        type(self).seen.append(("GET", self.path, self.headers.get("Authorization", "")))
        self._send(200, {"Id": 77, "Status": "APPROVED"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        type(self).seen.append(("POST", self.path, self.rfile.read(n).decode()))
        self._send(201, {"Id": 78})


@pytest.fixture
def stub_api():
    _StubApi.seen = []
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _StubApi)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


class _NoBrowser:
    def __init__(self, **kw):
        self.calls = []

    def perform(self, step, allow_retry):
        from core.automation_studio.engine import StepOutcome
        self.calls.append((step.action, step.value))
        return StepOutcome(ok=True, message="ok", actual=step.expected or "")

    def condition(self, kind, candidates, frame_path):
        return False

    def screenshot(self, label):
        return ""

    def close(self):
        pass


async def test_connection_crud_permissions_and_a_mixed_run_stores_redacted_evidence(qava, stub_api):
    owner, token = await _user("project_admin")
    viewer, vtoken = await _user("viewer")
    proj = await create_project(owner["id"], "Unified", "Client", ["AP"])
    P = f"/api/studio/projects/{proj['id']}"
    with _api(qava, token) as c:
        env = c.post(P + "/environments", json={"name": "Fixture", "base_url": stub_api, "auth_type": "none",
                                                "tier": "TEST"}).json()
        E = P + f"/environments/{env['id']}/connections"
        # the credential is a reference to a project secret, which must exist
        r = c.post(E, json={"name": "erp", "base_url": stub_api + "/api", "auth_type": "basic", "username": "svc",
                            "secret_name": "erp_pw"})
        assert r.status_code == 422 and "not defined" in r.text
        assert c.put(P + "/secrets", json={"name": "erp_pw", "value": "Pa55-word-XYZ"}).status_code == 200
        r = c.post(E, json={"name": "erp", "base_url": stub_api + "/api", "auth_type": "basic", "username": "svc",
                            "secret_name": "erp_pw"})
        assert r.status_code == 201, r.text
        conn = r.json()
        assert conn["base_url"].endswith("/api") and "Pa55" not in r.text
        assert c.post(E, json={"name": "erp", "base_url": stub_api}).status_code == 409
        assert c.post(E, json={"name": "meta", "base_url": "http://169.254.169.254/"}).status_code == 422
        assert c.post(E, json={"name": "h", "base_url": stub_api, "headers": {"Authorization": "Bearer x"}}).status_code == 422
        # try a request from the editor: GET goes, POST needs a confirmation
        t = c.post(E + f"/{conn['id']}/try", json={"method": "GET", "path": "/invoices/1"})
        assert t.status_code == 200 and t.json()["detail"]["response"]["status"] == 200
        assert "Pa55" not in t.text and "Basic" not in t.text
        assert c.post(E + f"/{conn['id']}/try", json={"method": "POST", "path": "/invoices"}).status_code == 409
        defn = {"schema": "qava.flow/1", "application": "generic_web", "parameters": [], "nodes": [
            {"id": "a", "type": "step", "action": "api_request", "params": {"connection": "erp", "method": "POST",
                                                                            "path": "/invoices", "body_type": "json",
                                                                            "body": {"number": "INV-1"}}},
            {"id": "b", "type": "step", "action": "api_request", "params": {"connection": "erp", "method": "GET",
                                                                            "path": "/invoices/1"}},
            {"id": "x", "type": "step", "action": "extract_response", "variable": "inv_id",
             "params": {"source": "json", "path": "Id"}},
            {"id": "f", "type": "step", "action": "fill", "value": {"kind": "literal", "value": "${inv_id}"},
             "target": {"candidates": [{"strategy": "label", "value": "Invoice"}], "description": "Invoice"}},
            {"id": "c", "type": "step", "action": "assert_response", "match": "equals",
             "value": {"kind": "literal", "value": "APPROVED"}, "params": {"source": "json", "path": "Status"}}]}
        t = c.post(P + "/tests", json={"name": "UI and API", "kind": "test", "application": "generic_web",
                                       "definition": defn})
        assert t.status_code == 201, t.text
        tid = t.json()["id"]
        # a test that names a connection the environment does not have cannot be queued
        bad = json.loads(json.dumps(defn))
        bad["nodes"][0]["params"]["connection"] = "missing"
        t2 = c.post(P + "/tests", json={"name": "Bad", "kind": "test", "application": "generic_web", "definition": bad}).json()
        r = c.post(P + f"/tests/{t2['id']}/run", json={"environment_id": env["id"]})
        assert r.status_code in (409, 422) and "API connection 'missing'" in r.text
        r = c.post(P + f"/tests/{tid}/run", json={"environment_id": env["id"]})
        assert r.status_code in (200, 201, 202), r.text
        rid = r.json().get("id") or r.json()["run"]["id"]
    with _api(qava, vtoken) as c:                       # a stranger sees nothing
        assert c.get(P + f"/environments/{env['id']}/connections").status_code in (403, 404)

    run = store.claim_next_run("test-worker", ("local",))
    assert run and run["id"] == rid
    drv = {}
    status = worker.execute_run(run, "test-worker", driver_factory=lambda **kw: drv.setdefault("d", _NoBrowser(**kw)))
    steps = store.list_run_steps(proj["id"], rid)
    assert status == "PASSED", [(s["action"], s["status"], s["message"]) for s in steps]
    assert ("fill", "77") in drv["d"].calls                              # the API value was typed into the page
    post = next(s for s in steps if s["action"] == "api_request")
    assert post["mutating"] is True and post["detail"]["request"]["method"] == "POST"
    assert post["detail"]["response"]["status"] == 201
    blob = json.dumps(steps)
    assert "Pa55-word-XYZ" not in blob and "Basic " not in blob
    assert [m for m, *_ in _StubApi.seen].count("POST") == 1             # the try route refused it; the run sent it once
    with _api(qava, token) as c:
        shown = c.get(P + f"/runs/{rid}").json()
        text = json.dumps(shown)
        assert '"detail"' in text and "Pa55-word-XYZ" not in text


# ── real browser: a popup and a new tab ──────────────────────────────────────

def _t(strategy, value, desc=""):
    return {"candidates": [{"strategy": strategy, "value": value}], "description": desc or value}


def _run_in_browser(base, nodes, tmp_path):
    from core.automation_studio.playwright_driver import PlaywrightDriver
    recs = []
    ctx = EngineContext(project_id=1, application="generic_web", resolve_component=lambda *a: None,
                        resolve_object=lambda o: None, resolve_secret=lambda n: None, resolve_dataset=lambda d: None,
                        revalidate=lambda: None, cancelled=lambda: False, record=recs.append, log=lambda m: None)
    drv = PlaywrightDriver(base_url=base, allowed_hosts=["127.0.0.1"], evidence_dir=tmp_path / "ev")
    try:
        v = Engine(drv, ctx).run({"schema": "qava.flow/1", "application": "generic_web", "parameters": [], "nodes": nodes})
    finally:
        drv.close()
    return v, recs


@pytest.fixture
def pages():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(FIXTURE)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _step(nid, action, **kw):
    return dict({"id": nid, "type": "step", "action": action}, **kw)


def _lit(v):
    return {"kind": "literal", "value": v}


def test_playback_follows_a_popup_that_closes_itself_and_a_new_tab(pages, tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_ALLOW_LOOPBACK_HTTP", "true")
    nodes = [
        _step("n1", "navigate", value=_lit("/windows.html")),
        _step("n2", "click", target=_t("attribute", "id=open-details", "Open details")),
        _step("n3", "wait_for_window", value=_lit("details")),
        _step("n4", "fill", value=_lit("checked by QAVA"), target=_t("label", "Note")),
        _step("n5", "click", target=_t("attribute", "id=done", "Done")),            # the popup closes itself here
        _step("n6", "close_window", value=_lit("details")),                          # recorded close: already gone, fine
        _step("n7", "assert_text", value=_lit("checked by QAVA"), match="equals",
              target=_t("attribute", "id=result", "Details note")),                  # back in the main window
        _step("n8", "click", target=_t("attribute", "id=open-report", "Open report")),
        _step("n9", "wait_for_window", value=_lit("report")),
        _step("n10", "assert_text", value=_lit("42"), match="equals", target=_t("attribute", "id=total", "Report total")),
        _step("n11", "switch_window", value=_lit("main")),
        _step("n12", "fill", value=_lit("R-1"), target=_t("label", "Reference")),
        _step("n13", "switch_window", value=_lit("report")),
        _step("n14", "assert_url", value=_lit("report.html"), match="contains"),
        _step("n15", "close_window"),
        _step("n16", "assert_value", value=_lit("R-1"), match="equals", target=_t("label", "Reference")),
    ]
    v, recs = _run_in_browser(pages, nodes, tmp_path)
    assert v.status == "PASSED", [(r["path"], r["action"], r["status"], r["message"]) for r in recs]
    by = {r["node_id"]: r for r in recs}
    assert by["n4"]["detail"] == {"kind": "window", "window": "details"}
    assert by["n10"]["detail"]["window"] == "report" and by["n16"]["detail"]["window"] == "main"
    assert "already closed" in by["n6"]["message"]


def test_missing_window_fails_with_a_clear_reason(pages, tmp_path, monkeypatch):
    monkeypatch.setenv("STUDIO_ALLOW_LOOPBACK_HTTP", "true")
    v, recs = _run_in_browser(pages, [
        _step("n1", "navigate", value=_lit("/windows.html")),
        _step("n2", "wait_for_window", value=_lit("details"), timeout_seconds=2),
        _step("n3", "assert_url", value=_lit("x"))], tmp_path)
    assert v.status == "FAILED" and "did not open" in recs[1]["message"] and recs[2]["status"] == "NOT_RUN"
    v, recs = _run_in_browser(pages, [
        _step("n1", "navigate", value=_lit("/windows.html")),
        _step("n2", "switch_window", value=_lit("nope"))], tmp_path)
    assert v.status == "FAILED" and "no window named 'nope'" in recs[1]["message"]


@pytest.mark.parametrize("closed_despite_error", [False, True])
def test_close_window_only_forgets_the_alias_if_the_window_is_closed(closed_despite_error):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from core.automation_studio.playwright_driver import PlaywrightDriver

    driver = object.__new__(PlaywrightDriver)
    main = Mock()
    popup = Mock()
    popup.close.side_effect = RuntimeError("browser did not acknowledge close")
    popup.is_closed.side_effect = [False, closed_despite_error]
    driver._windows = {"main": main, "child": popup}
    driver._unclaimed = []
    driver._current = "child"
    driver.page = popup
    driver._ok = Mock()
    step = SimpleNamespace(value="child")

    if closed_despite_error:
        driver._close_window(step)
        driver._ok.assert_called_once()
        assert driver._windows == {"main": main}
        assert driver._current == "main" and driver.page is main
    else:
        with pytest.raises(RuntimeError, match="did not acknowledge"):
            driver._close_window(step)
        driver._ok.assert_not_called()
        assert driver._windows["child"] is popup and driver.page is popup


def test_double_click_and_file_upload_are_recorded_as_steps():
    row = _el("Invoice 1001", "td")
    events = [_ev(1, "navigate"), _ev(2, "click", element=row), _ev(3, "click", element=row), _ev(4, "dblclick", element=row),
              _ev(5, "upload", element=_el("Attachment", "input"), value="invoice.pdf")]
    d, _, warnings = normalizer.normalize(events, "generic_web", "https://app.example.test")
    assert [n["action"] for n in d["nodes"]] == ["navigate", "double_click", "upload_file"]
    assert d["nodes"][2]["value"]["value"] == "invoice.pdf" and any("file upload" in w for w in warnings)
