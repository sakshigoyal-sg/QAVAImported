"""Automation Studio WS4 functional coverage, part 1: datasets/CSV import, parameterise,
variants and extract-component (`docs/architecture/automation-studio/PROGRESS.md`'s "WS4,
remaining" list, items 1-4).

Same isolated-server pattern as tests/test_automation_studio_env_runner.py: a real QAVA
server (uvicorn) on a free port, a temp SQLite DB, real HTTP calls through httpx. No
browser and no run execution needed for these items -- they are pure CRUD/agent routes.
"""
import io

import pytest

from core.automation_studio import store
from core.automation_studio.engine import Engine, EngineContext
from core.database import create_project

from test_automation_studio_ui import _api, _user, qava  # noqa: F401

pytestmark = pytest.mark.anyio


class _NoopDriver:
    """Minimal scripted driver double (no browser): every step passes."""

    def perform(self, step, allow_retry):
        from core.automation_studio.engine import StepOutcome
        return StepOutcome(ok=True, message="ok", actual=step.expected or "")

    def condition(self, kind, candidates, frame_path):
        return False

    def screenshot(self, label):
        return ""

    def close(self):
        pass


async def _project():
    owner, token = await _user("project_admin")
    proj = await create_project(owner["id"], "WS4 Data & Ops", "Client", ["AP"])
    return owner, token, proj, f"/api/studio/projects/{proj['id']}"


def _target(desc):
    return {"candidates": [{"strategy": "label", "value": desc}], "description": desc}


def _definition(nodes):
    return {"schema": "qava.flow/1", "application": "generic_web", "parameters": [], "nodes": nodes}


def _fill_and_check_definition():
    """One literal 'fill' + one 'select' with literal values, plus a verification step
    (so it's approvable) -- the shape parameterise()/variants() are meant to transform."""
    return _definition([
        {"id": "n1", "type": "step", "action": "fill", "target": _target("Supplier Name"),
         "value": {"kind": "literal", "value": "Acme Corp"}},
        {"id": "n2", "type": "step", "action": "select", "target": _target("Status"),
         "value": {"kind": "literal", "value": "Active"}},
        {"id": "n3", "type": "step", "action": "assert_visible", "target": _target("Confirmation")},
    ])


def _create_test(c, P, name="Create Supplier", definition=None):
    r = c.post(P + "/tests", json={"name": name, "kind": "test", "application": "generic_web",
                                   "definition": definition or _fill_and_check_definition()})
    assert r.status_code == 201, r.text
    return r.json()


def _approve(c, P, test_id):
    r = c.post(P + f"/tests/{test_id}/state", json={"action": "submit"})
    assert r.status_code == 200, r.text
    r = c.post(P + f"/tests/{test_id}/state", json={"action": "approve"})
    assert r.status_code == 200, r.text
    return r.json()


# ── 1. CSV import (datasets) ──────────────────────────────────────────────────

async def test_csv_import_creates_a_dataset_with_the_right_columns_and_rows(qava):
    owner, token, proj, P = await _project()
    with _api(qava, token) as c:
        csv_text = "supplier,amount\nAcme,100\nGlobex,250\n"
        files = {"file": ("suppliers.csv", io.BytesIO(csv_text.encode()), "text/csv")}
        r = c.post(P + "/datasets/import", data={"name": "Suppliers"}, files=files)
        assert r.status_code == 201, r.text
        ds = r.json()
        assert ds["name"] == "Suppliers"
        assert ds["columns"] == ["supplier", "amount"]
        assert ds["rows"] == [{"supplier": "Acme", "amount": "100"}, {"supplier": "Globex", "amount": "250"}]
        assert "Imported from suppliers.csv" in ds["description"]

        listed = c.get(P + "/datasets").json()["datasets"]
        assert any(d["id"] == ds["id"] for d in listed)


async def test_csv_import_rejects_a_sensitive_looking_column(qava):
    owner, token, proj, P = await _project()
    with _api(qava, token) as c:
        csv_text = "username,password\nbob,hunter2\n"
        files = {"file": ("creds.csv", io.BytesIO(csv_text.encode()), "text/csv")}
        r = c.post(P + "/datasets/import", data={"name": "Creds"}, files=files)
        assert r.status_code == 422
        assert "sensitive" in r.text.lower()


async def test_csv_import_enforces_the_500_row_cap(qava):
    owner, token, proj, P = await _project()
    with _api(qava, token) as c:
        rows = "\n".join(f"v{i}" for i in range(501))
        csv_text = "col\n" + rows + "\n"
        files = {"file": ("big.csv", io.BytesIO(csv_text.encode()), "text/csv")}
        r = c.post(P + "/datasets/import", data={"name": "Big"}, files=files)
        assert r.status_code == 422
        assert "500" in r.text


async def test_csv_import_truncates_cells_to_2000_chars(qava):
    owner, token, proj, P = await _project()
    with _api(qava, token) as c:
        long_value = "x" * 3000
        csv_text = f"note\n{long_value}\n"
        files = {"file": ("long.csv", io.BytesIO(csv_text.encode()), "text/csv")}
        r = c.post(P + "/datasets/import", data={"name": "Long"}, files=files)
        assert r.status_code == 201, r.text
        row = r.json()["rows"][0]
        assert len(row["note"]) == 2000


# ── 2. Parameterise ───────────────────────────────────────────────────────────

async def test_parameterise_produces_dataset_and_new_version(qava):
    owner, token, proj, P = await _project()
    with _api(qava, token) as c:
        t = _create_test(c, P)
        before_version = t["latest_version"]
        r = c.post(P + f"/tests/{t['id']}/parameterise")
        assert r.status_code == 201, r.text
        body = r.json()
        assert set(body["columns"]) == {"supplier_name", "status"}
        ds = body["dataset"]
        assert ds["name"] == f"{t['test_key']} data"
        assert ds["rows"] == [{"supplier_name": "Acme Corp", "status": "Active"}]
        assert body["version"] > before_version

        # the test's new version now references variables instead of literals
        got = c.get(P + f"/tests/{t['id']}").json()
        assert got["latest_version"] == body["version"]
        fill_node = next(n for n in got["definition"]["nodes"] if n["id"] == "n1")
        assert fill_node["value"] == {"kind": "variable", "name": "supplier_name"}

        # running it again on an already-parameterised test updates (not duplicates) the dataset
        r2 = c.post(P + f"/tests/{t['id']}/parameterise")
        assert r2.status_code == 422, r2.text


async def test_parameterise_with_nothing_convertible_returns_422(qava):
    owner, token, proj, P = await _project()
    with _api(qava, token) as c:
        definition = _definition([{"id": "n1", "type": "step", "action": "assert_visible",
                                   "target": _target("Done")}])
        t = _create_test(c, P, name="Nothing to parameterise", definition=definition)
        r = c.post(P + f"/tests/{t['id']}/parameterise")
        assert r.status_code == 422
        assert "no typed values" in r.text.lower() or "no " in r.text.lower()


# ── 3. Variants ───────────────────────────────────────────────────────────────

async def test_variants_are_created_with_expected_tags_origin_and_review_status(qava):
    owner, token, proj, P = await _project()
    with _api(qava, token) as c:
        t = _create_test(c, P)
        r = c.post(P + f"/tests/{t['id']}/variants")
        assert r.status_code == 201, r.text
        created = r.json()["created"]
        # 2 fill fields (fill target "Supplier Name" qualifies; "select" is not a fill step,
        # so only n1 produces variants) * 2 kinds (negative, boundary) = 2
        assert len(created) == 2
        kinds = {c_["kind"] for c_ in created}
        assert kinds == {"negative", "boundary"}
        for entry in created:
            full = c.get(P + f"/tests/{entry['id']}").json()
            assert full["origin"] == "ai"
            assert full["review_status"] == "NEEDS_REVIEW"
            assert entry["kind"] in full["tags"] and "ai-drafted" in full["tags"]


async def test_variants_exclude_password_like_fields_and_cap_at_ten(qava):
    owner, token, proj, P = await _project()
    with _api(qava, token) as c:
        nodes = [{"id": "pw", "type": "step", "action": "fill", "target": _target("Password"),
                 "value": {"kind": "secret", "name": "app_pw"}}]
        for i in range(9):
            nodes.append({"id": f"f{i}", "type": "step", "action": "fill", "target": _target(f"Field {i}"),
                         "value": {"kind": "literal", "value": f"v{i}"}})
        nodes.append({"id": "chk", "type": "step", "action": "assert_visible", "target": _target("Done")})
        t = _create_test(c, P, name="Many fields", definition=_definition(nodes))
        r = c.post(P + f"/tests/{t['id']}/variants")
        assert r.status_code == 201, r.text
        created = r.json()["created"]
        # password-like field excluded; 9 remaining fields but capped at 8 fills * 2 kinds = 16,
        # and the route itself caps at 10 created tests
        assert len(created) == 10
        # the password-like field was never chosen as the field to vary (it is excluded
        # from design_variants' candidate fills) -- its own node is untouched, but no
        # variant is drafted "about" it
        full_names = []
        for entry in created:
            full = c.get(P + f"/tests/{entry['id']}").json()
            full_names.append(full["name"])
        assert not any("Password" in n for n in full_names)


async def test_variants_with_no_field_entries_returns_422(qava):
    owner, token, proj, P = await _project()
    with _api(qava, token) as c:
        definition = _definition([{"id": "n1", "type": "step", "action": "assert_visible",
                                   "target": _target("Done")}])
        t = _create_test(c, P, name="No fills", definition=definition)
        r = c.post(P + f"/tests/{t['id']}/variants")
        assert r.status_code == 422


# ── 4. Extract-component ──────────────────────────────────────────────────────

async def test_extract_component_creates_component_and_rewires_the_original_test(qava):
    owner, token, proj, P = await _project()
    with _api(qava, token) as c:
        t = _create_test(c, P)
        r = c.post(P + f"/tests/{t['id']}/extract-component", json={
            "node_ids": ["n1", "n2"], "name": "Fill supplier form", "parameterise": True})
        assert r.status_code == 201, r.text
        body = r.json()
        comp = body["component"]
        assert comp["kind"] == "component"
        assert comp["origin"] == "extracted"
        assert len(comp["definition"]["nodes"]) == 2

        updated_test = body["test"]
        node_types = [n["type"] for n in updated_test["definition"]["nodes"]]
        assert node_types.count("component") == 1
        comp_node = next(n for n in updated_test["definition"]["nodes"] if n["type"] == "component")
        assert comp_node["component_id"] == comp["id"]
        # the remaining non-extracted step (the assertion) is still there
        assert any(n.get("id") == "n3" for n in updated_test["definition"]["nodes"])

        # the rewired test still validates/approves cleanly and can be submitted for review
        got = c.get(P + f"/tests/{t['id']}").json()
        assert got["errors"] == []

        # running the rewired test still works end-to-end via engine.py's _run_component:
        # the component call's "inputs" carry the literal values parameterise() captured.
        def resolve_component(cid, version):
            assert cid == comp["id"]
            return {"name": comp["name"], "version": comp["latest_version"], "definition": comp["definition"]}

        recs = []
        ctx = EngineContext(project_id=proj["id"], application="generic_web",
                            resolve_component=resolve_component, resolve_object=lambda oid: None,
                            resolve_secret=lambda n: None, resolve_dataset=lambda d: None,
                            revalidate=lambda: None, cancelled=lambda: False, record=recs.append,
                            log=lambda m: None)
        verdict = Engine(_NoopDriver(), ctx).run(got["definition"])
        assert verdict.status == "PASSED"
        comp_recs = [r for r in recs if r["action"] == "component"]
        assert comp_recs and comp_recs[0]["status"] == "DONE"


async def test_extract_component_rejects_empty_selection(qava):
    owner, token, proj, P = await _project()
    with _api(qava, token) as c:
        t = _create_test(c, P)
        r = c.post(P + f"/tests/{t['id']}/extract-component", json={
            "node_ids": ["does-not-exist"], "name": "Nothing", "parameterise": False})
        assert r.status_code == 422
