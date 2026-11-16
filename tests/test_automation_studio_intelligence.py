"""Automation Studio Phase 3: test intelligence.

Document -> discovery (modules, requirements, rules, roles, integrations,
unclear points) -> business process flow (generate, edit, send to the Flow
Builder) -> generated test cases (review, edit, approve, save as drafts) ->
coverage from stored requirement links -> regression selection from a change
-> failure analysis of a real failed run -> locator suggestions that need
explicit confirmation and are verified by a later run. Plus the optional AI
paths (verbatim-quote / evidence-id checks, "not available" when no provider
answers) and project isolation.

Everything runs against an isolated temp DB and the local fixture application
(tests/fixtures/studio_app/, NOT Oracle Fusion) with synthetic documents and
the synthetic fixture user. The AI provider is replaced by a scripted stand-in
ONLY in the tests that check the AI verification rules; it is never used to
make a result look successful.
"""
import asyncio
import functools
import http.server
import re
import threading
import uuid
from pathlib import Path

import httpx
import pytest

import core.database as _database
import core.settings as _settings
from app import app
from core.auth import create_access_token, hash_password
from core.automation_studio import intelligence, store, worker
from core.database import add_project_member, create_project, create_user_with_role, init_db

pytestmark = pytest.mark.anyio
FIXTURE = Path(__file__).parent / "fixtures" / "studio_app"
try:
    import playwright  # noqa: F401
    HAVE_PW = True
except ImportError:
    HAVE_PW = False
needs_browser = pytest.mark.skipif(not HAVE_PW, reason="playwright not installed")

FDD = """# Procure to Pay
1. Requester creates a purchase requisition for laptops
2. Manager approves the requisition; if the amount exceeds 5000 it is rejected
3. Buyer creates a purchase order from the approved requisition
4. Receiver records the goods receipt
5. AP Clerk enters the supplier invoice and validates it
6. Verify the invoice status is Validated

# Business Rules
- Invoices must not be paid before the goods receipt is recorded.
- The supplier must be active before a purchase order can be created.
- The approved invoice is sent to the bank through the payment interface.
- Invoice approval should happen in a timely manner.

# Open Questions
- Tolerance for quantity variance is TBD.
"""
FDD_LINES = FDD.splitlines()


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def fixture_url():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(FIXTURE)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture(autouse=True)
async def _isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "studio.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    monkeypatch.setenv("STUDIO_EVIDENCE_ROOT", str(tmp_path / "evidence"))
    monkeypatch.setenv("STUDIO_ALLOW_LOOPBACK_HTTP", "true")
    monkeypatch.setenv("STUDIO_ALLOW_SELF_APPROVAL", "true")   # single-user fixture; the second-person rule has its own tests
    from cryptography.fernet import Fernet
    monkeypatch.setenv("PORTAL_FERNET_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(_database, "_fernet", None)
    await init_db()
    yield


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=60)


async def _user(role):
    email = f"{role}-{uuid.uuid4().hex[:8]}@test.local"
    u = await create_user_with_role(email, email.split("@")[0], hash_password("Correct-Horse-1"), role)
    return u, {"Authorization": f"Bearer {create_access_token(u['id'], u['email'])}"}


async def _project_for(role="project_admin"):
    owner, h = await _user(role)
    p = await create_project(owner["id"], f"P3 {uuid.uuid4().hex[:4]}", "Client", ["AP"])
    return owner, h, p, f"/api/studio/projects/{p['id']}"


async def _approve(c, base, h, p, owner, test_id):
    """VAPT-023: the author submits; a second project_admin member approves."""
    r = await c.post(base + f"/tests/{test_id}/state", headers=h, json={"action": "submit"})
    assert r.status_code == 200, r.text
    reviewer, hr = await _user("project_admin")
    await add_project_member(p["id"], reviewer["id"], "project_admin", owner["id"])
    return await c.post(base + f"/tests/{test_id}/state", headers=hr, json={"action": "approve"})


async def _discover(c, h, base, text=FDD, title="P2P FDD"):
    src = (await c.post(base + "/sources", headers=h, data={"title": title, "kind": "FDD", "text": text})).json()
    r = await c.post(base + "/discovery/run", headers=h, json={"source_ids": [src["id"]]})
    assert r.status_code == 200, r.text
    return src, r.json()


async def _approved_designs_saved(c, h, base):
    """Discover, approve the process, generate test cases, approve and save all."""
    src, res = await _discover(c, h, base)
    proc = res["processes"][0]
    await c.post(base + f"/processes/{proc['id']}/review", headers=h, json={"status": "APPROVED"})
    gen = (await c.post(base + "/test-cases/generate", headers=h, json={"process_id": proc["id"]})).json()
    for d in gen["test_cases"]:
        await c.post(base + f"/test-cases/{d['id']}/review", headers=h, json={"status": "APPROVED"})
    saved = (await c.post(base + "/test-cases/save", headers=h, json={"ids": [d["id"] for d in gen["test_cases"]]})).json()
    return src, proc, gen["test_cases"], saved["saved"]


def _quote_in_doc(ref, text=FDD):
    lines = text.splitlines()
    return ref["quote"].rstrip(".") in lines[ref["line"] - 1]


# ── 1. the connected workflow through the API ───────────────────────────────

async def test_document_to_coverage_workflow(fixture_url):
    owner, h, p, base = await _project_for()
    async with _client() as c:
        src, res = await _discover(c, h, base)
        summ = res["discovery"]["summary"]
        # Discovery: one process (rule and question sections are not processes), modules, roles, gaps
        assert [x["name"] for x in res["processes"]] == ["Procure to Pay"]
        proc = res["processes"][0]
        assert proc["module"] == "Procurement" and proc["functional_area"]
        assert {"Procurement", "Financials"} <= {m["name"] for m in summ["modules"]}
        assert summ["functional_areas"] and summ["functional_areas"][0]["family"] == "Source to Pay"
        assert {"Buyer", "Manager", "Receiver"} <= {r["name"] for r in summ["roles"]}
        assert summ["integrations"][0]["missing"] == ["frequency"]
        issues = " ".join(u["issue"] for u in summ["unclear"])
        assert "open or still to be confirmed" in issues and "timely" in issues
        tbd = next(u for u in summ["unclear"] if u["type"] == "unclear")
        assert "TBD" in FDD_LINES[tbd["source_ref"]["line"] - 1]
        reqs = (await c.get(base + "/requirements", headers=h)).json()["requirements"]
        kinds = {r["kind"] for r in reqs}
        assert {"business_rule", "validation", "integration"} <= kinds
        for r in reqs:     # every requirement cites the exact line it came from
            assert r["review_status"] == "NEEDS_REVIEW" and re.match(r"REQ-\d{4}$", r["req_key"])
            assert _quote_in_doc(r["source_ref"]), r
        rule = next(r for r in reqs if "exceeds 5000" in r["text"])
        assert rule["process_id"] == proc["id"] and rule["conditions"][0]["number"] == 5000
        integ = next(r for r in reqs if r["kind"] == "integration")
        assert integ["process_id"] is None
        # Running discovery again creates no duplicates and keeps review state
        await c.post(base + f"/requirements/{rule['id']}/review", headers=h, json={"status": "APPROVED"})
        again = (await c.post(base + "/discovery/run", headers=h, json={"source_ids": [src["id"]]})).json()
        assert again["stats"]["processes_reused"] == 1 and again["stats"]["requirements_new"] == 0
        assert len((await c.get(base + "/processes", headers=h)).json()["processes"]) == 1
        assert (await c.get(base + f"/requirements/{rule['id']}", headers=h)).json()["review_status"] == "APPROVED"

        # Generation needs a reviewed process
        assert (await c.post(base + "/test-cases/generate", headers=h, json={"process_id": proc["id"]})).status_code == 409
        await c.post(base + f"/processes/{proc['id']}/review", headers=h, json={"status": "APPROVED"})

        # Business process flow: decision with its alternate path, editable, versioned
        flow = (await c.post(base + f"/processes/{proc['id']}/process-flow", headers=h, json={})).json()["flow"]
        dec = next(n for n in flow["nodes"] if n["type"] == "decision")
        assert dec["label"] == "Manager approves the requisition"
        alt = next(e for e in flow["edges"] if e["from"] == dec["id"] and e["path"] == "alternate")
        assert "exceeds 5000" in alt["label"]
        assert not any(n["type"] == "decision" and "purchase order" in n["label"] for n in flow["nodes"])
        act = next(n for n in flow["nodes"] if n["label"].startswith("AP Clerk"))
        assert act["validations"][0]["text"] == "Verify the invoice status is Validated"
        bad = {"nodes": flow["nodes"] + [{"id": "s2", "type": "start", "label": "x"}], "edges": flow["edges"]}
        assert (await c.put(base + f"/processes/{proc['id']}/process-flow", headers=h, json={"flow": bad})).status_code == 422
        nodes = [dict(n) for n in flow["nodes"]]
        first = next(n for n in nodes if n["type"] == "activity")
        first["label"] = "Requester raises a purchase requisition"
        added = {"id": "u1", "type": "activity", "label": "Buyer checks the supplier is active"}
        edges = [e for e in flow["edges"] if not (e["from"] == first["id"])]
        nxt = next(e for e in flow["edges"] if e["from"] == first["id"])
        edges += [{"id": "x1", "from": first["id"], "to": "u1", "path": "main"},
                  {"id": "x2", "from": "u1", "to": nxt["to"], "path": "main"}]
        saved_flow = (await c.put(base + f"/processes/{proc['id']}/process-flow", headers=h,
                                  json={"flow": {"nodes": nodes + [added], "edges": edges}})).json()["flow"]
        assert saved_flow["edited"] is True and saved_flow["version"] == 2
        assert next(n for n in saved_flow["nodes"] if n["id"] == "u1")["added_by_user"] is True
        assert (await c.post(base + f"/processes/{proc['id']}/process-flow", headers=h, json={})).status_code == 409

        # Test cases from the process and its rules
        gen = (await c.post(base + "/test-cases/generate", headers=h, json={"process_id": proc["id"]})).json()
        cases = gen["test_cases"]
        types = {d["test_type"] for d in cases}
        assert {"end_to_end", "negative", "boundary"} <= types
        for d in cases:
            assert d["status"] == "PROPOSED" and re.match(r"TD-\d{4}$", d["design_key"])
            for s in d["steps"]:
                assert _quote_in_doc(s["source_ref"])
                for er in s.get("expected_refs") or []:
                    assert _quote_in_doc(er)       # expected results are quoted, never invented
        e2e = next(d for d in cases if d["test_type"] == "end_to_end")
        assert e2e["priority"] == "HIGH" and "regression" in e2e["tags"]
        assert e2e["steps"][-1]["expected"] == "Verify the invoice status is Validated"
        assert e2e["missing_info"]            # intermediate expected results are not in the document
        bnd = next(d for d in cases if d["test_type"] == "boundary")
        assert [t["value"] for t in bnd["test_data"]] == ["4,999", "5,000", "5,001"]
        assert any("exactly 5000" in a for a in bnd["assumptions"])
        assert rule["id"] in bnd["requirement_ids"]
        again = (await c.post(base + "/test-cases/generate", headers=h, json={"process_id": proc["id"]})).json()
        assert again["stats"]["new"] == 0 and again["stats"]["already_generated"] == len(cases)

        # Review: nothing is saved until approved; edits send a case back to review
        assert (await c.post(base + "/test-cases/save", headers=h, json={"ids": [e2e["id"]]})).status_code == 409
        await c.post(base + f"/test-cases/{e2e['id']}/review", headers=h, json={"status": "APPROVED"})
        ed = (await c.put(base + f"/test-cases/{e2e['id']}", headers=h, json={"name": "P2P happy path (reviewed)"})).json()
        assert ed["status"] == "PROPOSED" and ed["edited"] is True
        neg = next(d for d in cases if d["test_type"] == "negative" and "exceeds 5000" in d["name"])
        for d in (e2e, neg):
            await c.post(base + f"/test-cases/{d['id']}/review", headers=h, json={"status": "APPROVED"})
        saved = (await c.post(base + "/test-cases/save", headers=h, json={"ids": [e2e["id"], neg["id"]]})).json()["saved"]
        assert len(saved) == 2 and all(s["state"] == "DRAFT" and s["review_status"] == "NEEDS_REVIEW" for s in saved)
        t = (await c.get(base + f"/tests/{saved[0]['test_id']}", headers=h)).json()
        assert t["name"] == "P2P happy path (reviewed)" and t["origin"] == "generated" and "type:end_to_end" in t["tags"]
        assert t["process_id"] == proc["id"]
        groups = [n for n in t["definition"]["nodes"] if n["type"] == "group"]
        assert groups and all(g["children"][0]["todo"] == "record" for g in groups)
        ap = await c.post(base + f"/tests/{t['id']}/state", headers=h, json={"action": "approve"})
        assert ap.status_code == 422          # placeholders: a generated test is never approved automatically
        assert (await c.put(base + f"/test-cases/{e2e['id']}", headers=h, json={"name": "x" * 5})).status_code == 409

        # Coverage from stored links only
        cov = (await c.get(base + "/coverage", headers=h)).json()
        row = {r["id"]: r for r in cov["requirements"]}
        assert row[rule["id"]]["status"] == "PLANNED" and row[rule["id"]]["tests"]
        assert row[integ["id"]]["status"] == "NOT_COVERED"
        assert sum(cov["totals"][k] for k in ("COVERED", "PARTIAL", "PLANNED", "NOT_COVERED")) == cov["totals"]["requirements"]
        assert proc["id"] not in [x["process_id"] for x in cov["processes_without_tests"]]

        # An approved hand-made test linked to a validation requirement covers it; versions keep the link
        obj = (await c.post(base + "/objects", headers=h, json={"name": "Invoice status", "page": "Invoice",
                                                                 "candidates": [{"strategy": "label", "value": "Status"}]})).json()
        hand = (await c.post(base + "/tests", headers=h, json={"name": "Invoice status check", "definition": {"nodes": [
            {"id": "a", "type": "step", "action": "navigate", "value": {"kind": "literal", "value": "login.html"}},
            {"id": "b", "type": "step", "action": "assert_visible", "target": {"object_id": obj["id"]}}]}})).json()
        assert (await _approve(c, base, h, p, owner, hand["id"])).status_code == 200
        val = next(r for r in reqs if r["kind"] == "validation")
        await c.post(base + f"/requirements/{val['id']}/links", headers=h, json={"test_id": hand["id"]})
        await c.post(base + f"/requirements/{rule['id']}/links", headers=h, json={"test_id": hand["id"]})
        v2 = await c.post(base + f"/tests/{hand['id']}/versions", headers=h, json={"definition": hand["definition"],
                                                                                 "change_note": "edited"})
        assert v2.status_code == 201
        cov = (await c.get(base + "/coverage", headers=h)).json()
        row = {r["id"]: r for r in cov["requirements"]}
        assert row[val["id"]]["status"] == "COVERED"
        link = next(x for x in row[val["id"]]["tests"] if x["test_id"] == hand["id"])
        assert link["linked_at_version"] == 1 and link["current_version"] == 2
        assert row[rule["id"]]["status"] == "PARTIAL" and "boundary" in row[rule["id"]]["missing_types"]
        un = await c.delete(base + f"/requirements/{val['id']}/links/{hand['id']}", headers=h)
        assert un.status_code == 200
        det = (await c.get(base + f"/requirements/{val['id']}", headers=h)).json()
        assert det["removed_links"] and not any(x["test_id"] == hand["id"] for x in det["tests"])

        # Send the edited business flow to the Flow Builder
        fb = (await c.post(base + f"/processes/{proc['id']}/generate-flow", headers=h, json={"application": "oracle_fusion"})).json()
        names = [n["name"] for n in fb["definition"]["nodes"] if n["type"] == "group"]
        assert "Requester raises a purchase requisition" in names and "Buyer checks the supplier is active" in names
        dec_group = next(n for n in fb["definition"]["nodes"] if n.get("name") == "Manager approves the requisition")
        assert [ch.get("todo") for ch in dec_group["children"]][:2] == ["record", "verify"]
        assert any("Alternate path" in (ch.get("text") or "") for ch in dec_group["children"])
        assert fb["state"] == "DRAFT" and fb["review_status"] == "NEEDS_REVIEW"


# ── 2. regression selection from a change ───────────────────────────────────

async def test_regression_selection_explains_and_never_runs(fixture_url):
    owner, h, p, base = await _project_for()
    async with _client() as c:
        src, proc, cases, saved = await _approved_designs_saved(c, h, base)
        rel = (await c.post(base + "/sources", headers=h, data={"title": "26B change", "kind": "RELEASE_NOTES",
                                                                 "text": "Supplier invoice payment now checks that the goods receipt is recorded before the invoice is paid."})).json()
        r = await c.post(base + "/regression-selection", headers=h, json={"source_id": rel["id"]})
        assert r.status_code == 200, r.text
        res = r.json()
        rq = next(x for x in res["impacted_requirements"] if "must not be paid" in x["text"])
        assert {"goods", "receipt"} <= set(rq["shared_terms"]) and rq["change_ref"]["origin"] == "document"
        assert proc["id"] in [x["id"] for x in res["impacted_processes"]]
        assert any(m["name"] == "Financials" for m in res["impacted_modules"])
        assert res["recommended"]
        linked = next(x for x in res["recommended"] if "requirement" in x["via"])
        assert any(rq["req_key"] in reason for reason in linked["reasons"])
        chosen = [res["recommended"][0]["test_id"]]
        suite = (await c.post(base + "/regression-selection", headers=h,
                              json={"source_id": rel["id"], "create_suite": True, "test_ids": chosen})).json()["suite"]
        assert [m["test_id"] for m in suite["members"]] == chosen
        assert store.list_runs(p["id"]) == []             # nothing was executed
        assert (await c.post(base + "/regression-selection", headers=h, json={"source_id": 999999})).status_code == 404
        other_owner, oh, op, obase = await _project_for()
        assert (await c.post(obase + "/regression-selection", headers=oh,
                             json={"change_text": "invoice", "create_suite": True, "test_ids": chosen})).status_code == 404


# ── 3. failure analysis on a real failed run ────────────────────────────────

async def _env(c, h, base, fixture_url):
    r = await c.post(base + "/environments", headers=h, json={
        "name": "Fixture TEST", "application_type": "oracle_fusion", "tier": "TEST", "base_url": fixture_url,
        "credential_username": "tester", "password": "Fixture-Pass-1", "runner_provider": "local",
        "login_profile": {"start_path": "login.html"}})
    assert r.status_code == 201, r.text
    return r.json()


async def _drain(max_runs=10):
    out = []
    for _ in range(max_runs):
        s = await asyncio.to_thread(worker.work_once, "pytest-p3-worker")
        if s is None:
            break
        out.append(s)
    return out


def _fake_llm(script):
    def llm(system, tools, messages, state, max_tokens):
        name = tools[0]["name"]
        return {"content": [{"type": "tool_use", "id": "t1", "name": name, "input": script[name]}],
                "provider": "scripted-test-double", "model": "none"}
    return llm


@needs_browser
async def test_failure_analysis_uses_recorded_evidence(fixture_url, monkeypatch):
    owner, h, p, base = await _project_for()
    viewer, vh = await _user("viewer")
    await add_project_member(p["id"], viewer["id"], "viewer")
    async with _client() as c:
        env = await _env(c, h, base, fixture_url)
        obj = (await c.post(base + "/objects", headers=h, json={"name": "Missing button", "page": "Sign In",
                                                                 "candidates": [{"strategy": "attribute", "value": "id=no-such-button"}]})).json()
        t = (await c.post(base + "/tests", headers=h, json={"name": "Broken locator", "definition": {"nodes": [
            {"id": "a", "type": "step", "action": "navigate", "value": {"kind": "literal", "value": "login.html"}},
            {"id": "b", "type": "step", "action": "click", "target": {"object_id": obj["id"]}},
            {"id": "c", "type": "step", "action": "assert_visible", "target": {"object_id": obj["id"]}}]}})).json()
        run = (await c.post(base + f"/tests/{t['id']}/run", headers=h, json={"environment_id": env["id"]})).json()["run"]
    assert await _drain() == ["FAILED"]
    async with _client() as c:
        a = (await c.get(base + f"/runs/{run['id']}/analysis", headers=vh)).json()
        assert a["applicable"] and a["confirmed"] is False and "not a confirmed root cause" in a["label"]
        assert a["failure_class"] == "LOCATOR" and a["failed_step"]["path"] == "2"
        kinds = {e["type"] for e in a["evidence"]}
        assert {"step", "locator", "screenshot", "environment", "context"} <= kinds
        loc = next(e for e in a["evidence"] if e["type"] == "locator")
        assert "id=no-such-button" in loc["detail"] and loc["fragility"] in ("FRAGILE", "WATCH", "BROKEN")
        shot = next(e for e in a["evidence"] if e["type"] == "screenshot")
        steps = store.list_run_steps(p["id"], run["id"])
        assert shot["screenshot"] in [s["screenshot"] for s in steps]      # a real captured file, not invented
        assert "Fixture-Pass-1" not in str(a)
        # AI: hypotheses must cite recorded evidence; uncited ones are dropped
        monkeypatch.setattr(intelligence, "get_llm", lambda: _fake_llm({"report_hypotheses": {
            "summary": "The element id is not on the page.",
            "hypotheses": [{"cause": "The id changed", "category": "LOCATOR", "evidence_ids": ["E1", "E2"], "confidence": "medium"},
                           {"cause": "The server is down", "category": "CONNECTIVITY", "evidence_ids": ["E99"]}]}}))
        assert (await c.post(base + f"/runs/{run['id']}/analysis/ai", headers=vh)).status_code == 403
        ai = (await c.post(base + f"/runs/{run['id']}/analysis/ai", headers=h)).json()
        assert len(ai["hypotheses"]) == 1 and ai["dropped_uncited"] == 1 and ai["confirmed"] is False
        from core.config_platform.tool_llm import NoToolProvider

        def none_configured():
            def llm(*a, **k):
                raise NoToolProvider("no tool-capable provider is configured")
            return llm
        monkeypatch.setattr(intelligence, "get_llm", none_configured)
        un = await c.post(base + f"/runs/{run['id']}/analysis/ai", headers=h)
        assert un.status_code == 503 and "not available" in un.json()["detail"]


# ── 4. locator suggestions: explicit confirmation, verified by a later run ───

@needs_browser
async def test_locator_suggestion_needs_confirmation_and_later_verification(fixture_url):
    owner, h, p, base = await _project_for()
    async with _client() as c:
        env = await _env(c, h, base, fixture_url)
        obj = (await c.post(base + "/objects", headers=h, json={"name": "User ID field", "page": "Sign In", "candidates": [
            {"strategy": "attribute", "value": "id=user-id-renamed"}, {"strategy": "label", "value": "User ID"}]})).json()
        t = (await c.post(base + "/tests", headers=h, json={"name": "Heal", "definition": {"nodes": [
            {"id": "a", "type": "step", "action": "navigate", "value": {"kind": "literal", "value": "login.html"}},
            {"id": "b", "type": "step", "action": "assert_visible", "target": {"object_id": obj["id"]}}]}})).json()
        assert (await _approve(c, base, h, p, owner, t["id"])).status_code == 200
        await c.post(base + f"/tests/{t['id']}/run", headers=h, json={"environment_id": env["id"]})
    assert await _drain() == ["PASSED"]
    async with _client() as c:
        prop = (await c.get(base + "/healing?status=PROPOSED", headers=h)).json()["proposals"][0]
        rv = prop["review"]
        assert "fallback" in rv["explanation"] and rv["approved_tests_affected"] == 1
        assert rv["affected_tests"][0]["test_key"] == t["test_key"] and rv["affected_tests"][0]["approved"]
        no = await c.post(base + f"/healing/{prop['id']}/accept", headers=h)
        assert no.status_code == 409 and "approved test" in no.json()["detail"]
        assert store.get_object(p["id"], obj["id"])["version"] == 1          # nothing changed silently
        ok = (await c.post(base + f"/healing/{prop['id']}/accept", headers=h, json={"confirm_approved_tests": True})).json()
        assert ok["verification"]["status"] == "NOT_YET_VERIFIED"
        o = (await c.get(base + f"/objects/{obj['id']}", headers=h)).json()
        assert o["version"] == 2 and len(o["versions"]) == 2 and o["candidates"][0]["value"] == "User ID"
        acc = (await c.get(base + "/healing?status=ACCEPTED", headers=h)).json()["proposals"][0]
        assert acc["review"]["verification"]["status"] == "NOT_YET_VERIFIED"
        run2 = (await c.post(base + f"/tests/{t['id']}/run", headers=h, json={"environment_id": env["id"]})).json()["run"]
    assert await _drain() == ["PASSED"]
    async with _client() as c:
        acc = (await c.get(base + "/healing?status=ACCEPTED", headers=h)).json()["proposals"][0]
        assert acc["review"]["verification"] == {"status": "VERIFIED", "run_id": run2["id"],
                                                 "note": f"Run #{run2['id']} found the element with the accepted first locator."}


# ── 5. AI paths: quotes verified, unavailability reported ───────────────────

async def test_ai_paths_verify_quotes_and_report_unavailability(monkeypatch):
    owner, h, p, base = await _project_for()
    async with _client() as c:
        src = (await c.post(base + "/sources", headers=h, data={"title": "P2P FDD", "kind": "FDD", "text": FDD})).json()
        sid = src["id"]
        monkeypatch.setattr(intelligence, "get_llm", lambda: _fake_llm({
            "report_processes": {"processes": [{"name": "Requisition to Order", "domain": "Procure to Pay", "steps": [
                {"name": "Create requisition", "source_id": sid, "quote": "Requester creates a purchase requisition for laptops"},
                {"name": "Approve", "source_id": sid, "quote": "Manager approves the requisition"},
                {"name": "Invented step", "source_id": sid, "quote": "Controller signs the contract in DocuSign"}]}]},
            "report_requirements": {"requirements": [
                {"text": "No payment before receipt", "kind": "business_rule", "source_id": sid,
                 "quote": "Invoices must not be paid before the goods receipt is recorded."},
                {"text": "Invented rule", "kind": "business_rule", "source_id": sid, "quote": "Payments above 1M need CFO sign-off"}],
                "unclear": [{"issue": "Variance tolerance undefined", "source_id": sid, "quote": "Tolerance for quantity variance is TBD."}]},
            "report_test_cases": {"test_cases": [{"name": "Requisition approval", "test_type": "positive", "steps": [
                {"action": "Create requisition", "source_id": sid, "quote": "Requester creates a purchase requisition for laptops",
                 "expected": "Requisition is in status Approved", "expected_quote": "Requisition status becomes Approved"},
                {"action": "Fake", "source_id": sid, "quote": "Click the green Approve button on page 7"}]}]},
        }))
        res = (await c.post(base + "/discovery/run", headers=h, json={"source_ids": [sid], "mode": "ai"})).json()
        assert res["stats"]["mode"] == "ai" and res["stats"]["dropped_unsupported_steps"] == 1
        assert res["stats"]["requirements_ai"]["dropped_unsupported_items"] == 1
        proc = next(x for x in res["processes"] if x["generated_by"] == "ai")
        assert [s["name"] for s in proc["steps"]] == ["Create requisition", "Approve"]
        reqs = (await c.get(base + "/requirements", headers=h)).json()["requirements"]
        assert not any("CFO" in r["text"] for r in reqs)
        await c.post(base + f"/processes/{proc['id']}/review", headers=h, json={"status": "APPROVED"})
        gen = (await c.post(base + "/test-cases/generate", headers=h, json={"process_id": proc["id"], "mode": "ai"})).json()
        assert gen["stats"]["dropped_unsupported_steps"] == 1 and gen["stats"]["cleared_unsupported_expected"] == 1
        d = gen["test_cases"][0]
        assert d["generated_by"] == "ai" and len(d["steps"]) == 1 and d["steps"][0]["expected"] == ""
        assert any("not supported by a source quote" in m for m in d["missing_info"]) and d["status"] == "PROPOSED"

        from core.config_platform.tool_llm import NoToolProvider

        def none_configured():
            def llm(*a, **k):
                raise NoToolProvider("no tool-capable provider is configured")
            return llm
        monkeypatch.setattr(intelligence, "get_llm", none_configured)
        fb = (await c.post(base + "/discovery/run", headers=h, json={"source_ids": [sid], "mode": "ai"})).json()
        assert fb["stats"]["mode"] == "rules" and fb["stats"]["ai_status"] == "unavailable" and fb["stats"]["ai_reason"]
        un = await c.post(base + "/test-cases/generate", headers=h, json={"process_id": proc["id"], "mode": "ai"})
        assert un.status_code == 503 and "not available" in un.json()["detail"]
        st_ = (await c.get(base + "/ai/status", headers=h)).json()
        assert set(st_) == {"available", "providers", "reason"}


# ── 6. project isolation and permissions ────────────────────────────────────

async def test_isolation_and_permissions():
    owner, h, p, base = await _project_for()
    viewer, vh = await _user("viewer")
    analyst, ah = await _user("analyst")
    await add_project_member(p["id"], viewer["id"], "viewer")
    await add_project_member(p["id"], analyst["id"], "analyst")
    async with _client() as c:
        src, proc, cases, saved = await _approved_designs_saved(c, h, base)
        req = (await c.get(base + "/requirements", headers=h)).json()["requirements"][0]
        outsider, xh, xp, xbase = await _project_for()
        for path in ("/requirements", f"/requirements/{req['id']}", "/test-cases", "/coverage", "/discoveries",
                     f"/processes/{proc['id']}/process-flow", "/ai/status"):
            assert (await c.get(base + path, headers=xh)).status_code == 404, path
        assert (await c.post(base + "/test-cases/generate", headers=xh, json={"process_id": proc["id"]})).status_code == 404
        # cross-project ids are not found inside another project
        await _discover(c, xh, xbase)
        xreq = (await c.get(xbase + "/requirements", headers=xh)).json()["requirements"][0]
        assert (await c.post(xbase + f"/requirements/{xreq['id']}/links", headers=xh,
                             json={"test_id": saved[0]["test_id"]})).status_code == 404
        assert (await c.post(xbase + "/test-cases/save", headers=xh, json={"ids": [cases[0]["id"]]})).status_code == 404
        assert (await c.get(xbase + f"/processes/{proc['id']}/process-flow", headers=xh)).status_code == 404
        assert (await c.get(xbase + "/coverage", headers=xh)).json()["totals"]["requirements"] == len(
            (await c.get(xbase + "/requirements", headers=xh)).json()["requirements"])
        # viewers read, but cannot change anything
        assert (await c.get(base + "/coverage", headers=vh)).status_code == 200
        for method, path, body in (("post", "/test-cases/generate", {"process_id": proc["id"]}),
                                   ("post", f"/requirements/{req['id']}/review", {"status": "APPROVED"}),
                                   ("post", f"/requirements/{req['id']}/links", {"test_id": saved[0]["test_id"]}),
                                   ("put", f"/processes/{proc['id']}/process-flow", {"flow": {"nodes": [], "edges": []}}),
                                   ("post", "/test-cases/save", {"ids": [cases[0]["id"]]}),
                                   ("post", "/discovery/run", {"source_ids": [src["id"]]})):
            r = await getattr(c, method)(base + path, headers=vh, json=body)
            assert r.status_code == 403, (path, r.status_code)
        # analysts can author
        r = await c.post(base + f"/requirements/{req['id']}/review", headers=ah, json={"status": "APPROVED"})
        assert r.status_code == 200


# ── 7. the screens, in a real browser ───────────────────────────────────────

@needs_browser
async def test_discovery_screens_drive_the_workflow(tmp_path, fixture_url):
    import socket
    import time
    import uvicorn
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off"))
    server.install_signal_handlers = lambda: None
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    owner, h, p, base = await _project_for()
    token = h["Authorization"].split()[1]
    try:
        await asyncio.to_thread(_ui_journey, f"http://127.0.0.1:{port}", token, p["id"], fixture_url)
    finally:
        server.should_exit = True
        th.join(5)


def _ui_journey(url, token, pid, fixture_url):
    from playwright.sync_api import sync_playwright
    api = httpx.Client(base_url=url, headers={"Authorization": f"Bearer {token}"}, timeout=60)
    P = f"/api/studio/projects/{pid}"
    src = api.post(P + "/sources", data={"title": "P2P FDD", "kind": "FDD", "text": FDD}).json()
    api.post(P + "/discovery/run", json={"source_ids": [src["id"]]})
    env = api.post(P + "/environments", json={
        "name": "Fixture TEST", "application_type": "oracle_fusion", "tier": "TEST", "base_url": fixture_url,
        "credential_username": "tester", "password": "Fixture-Pass-1", "runner_provider": "local",
        "login_profile": {"start_path": "login.html"}}).json()
    errors = []
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        page = br.new_page(viewport={"width": 1440, "height": 900})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script(f"sessionStorage.setItem('portal_token', {token!r});")
        page.goto(url + "/app/automation-studio")
        page.wait_for_selector("#st-body h1", timeout=20000)

        def go(area, arg=None):
            page.evaluate("([a, x]) => stGo(a, x)", [area, arg])
            page.wait_for_function("() => { const b = document.getElementById('st-body'); return b && b.querySelector('h1,.st-empty') && !b.querySelector('.st-skel'); }", timeout=20000)

        go("discovery")
        card = page.locator("[data-process]").first
        assert "Procurement" in card.inner_text()
        assert "What the documents describe" in page.inner_text("#st-body")
        card.locator("button:has-text('Approve process')").click()
        page.wait_for_selector("[data-process] button:has-text('Generate test cases')")
        # Process flow page
        page.locator("[data-process] button:has-text('Process flow')").first.click()
        page.wait_for_selector("h1:has-text('Process flow')")
        page.click("button:has-text('Generate process flow')")
        page.wait_for_selector(".st-pf-node.decision")
        assert "Alternate path" in page.inner_text(".st-pf-node.decision")
        page.click("button:has-text('Edit')")
        page.locator(".st-pf-node.activity input[aria-label='Step name']").first.fill("Requester raises a requisition")
        page.click("button:has-text('Save flow')")
        page.wait_for_selector("text=edited · version 2")
        flow = api.get(P + f"/processes/{api.get(P + '/processes').json()['processes'][0]['id']}/process-flow").json()["flow"]
        assert any(n["label"] == "Requester raises a requisition" for n in flow["nodes"])
        page.click("button:has-text('← Test Discovery')")
        page.wait_for_selector("[data-process]")
        # Requirements tab
        page.click(".st-tabs button:has-text('Requirements')")
        page.wait_for_selector("#st-req-table")
        reqs = api.get(P + "/requirements").json()["requirements"]
        assert page.locator("#st-req-table tr[data-req]").count() == len(reqs)
        rid = reqs[0]["id"]
        page.locator(f"#st-req-table tr[data-req='{rid}'] button:has-text('Approve')").click()
        page.wait_for_function(f"() => !document.querySelector(\"#st-req-table tr[data-req='{rid}'] button.st-btn.sm:not(.ghost)\")", timeout=10000)
        assert api.get(P + f"/requirements/{rid}").json()["review_status"] == "APPROVED"
        # Test cases tab: generate, approve one, save it
        page.click(".st-tabs button:has-text('Test cases')")
        page.wait_for_selector("#tc-proc")
        page.click("#st-disc-tab button.st-btn.primary:has-text('Generate')")
        page.wait_for_selector("[data-case]", timeout=20000)
        first = page.locator("[data-case]").first
        cid = int(first.get_attribute("data-case"))
        first.locator("button:has-text('Approve')").click()
        page.wait_for_selector("#tc-save")
        page.click("#tc-save")
        page.wait_for_selector(f"[data-case='{cid}'] button:has-text('in Flow Builder')", timeout=20000)
        d = api.get(P + f"/test-cases/{cid}").json()
        assert d["status"] == "SAVED" and d["test_id"]
        assert api.get(P + f"/tests/{d['test_id']}").json()["state"] == "DRAFT"
        # Coverage tab
        page.click(".st-tabs button:has-text('Coverage')")
        page.wait_for_selector("#st-cov-table")
        cov = api.get(P + "/coverage").json()
        assert page.locator("#st-cov-table tr[data-req]").count() == cov["totals"]["requirements"]
        assert "Planned" in page.inner_text("#st-disc-tab")
        # Failure analysis card on a real failed run
        obj = api.post(P + "/objects", json={"name": "Missing", "page": "Sign In",
                                             "candidates": [{"strategy": "attribute", "value": "id=nope"}]}).json()
        t = api.post(P + "/tests", json={"name": "Broken", "definition": {"nodes": [
            {"id": "a", "type": "step", "action": "navigate", "value": {"kind": "literal", "value": "login.html"}},
            {"id": "b", "type": "step", "action": "click", "target": {"object_id": obj["id"]}}]}}).json()
        run = api.post(P + f"/tests/{t['id']}/run", json={"environment_id": env["id"]}).json()["run"]
        done = []
        th = threading.Thread(target=lambda: done.append(worker.work_once("ui-p3-worker")))
        th.start()
        th.join(300)
        assert done == ["FAILED"]
        page.evaluate("([a, x]) => stGo(a, x)", ["runs", run["id"]])   # run detail has a banner, not an h1
        page.wait_for_selector("#st-fa", timeout=20000)
        text = page.inner_text("#st-fa")
        assert "Locator" in text and "not confirmed" in text
        br.close()
    assert errors == [], errors
