"""
VAPT batch 2 tenant-isolation regressions (2026-11-10).

VAPT-006 — the unscoped kb_tc_index helpers in core/database.py
(search_test_cases_sync / get_full_tc_by_name_sync /
find_tests_by_feature_tags_sync) and release_engine's direct glob of every
tenant's impact_analysis KB files served another project's test steps/test data
and quarantined legacy rows. Every production caller now goes through
core/kb_scoped_queries.py (or KnowledgeBase.iter_entries) with the caller's
verified scope.

VAPT-009 — tests further down.

Isolated temp DB + temp KB dirs, ASGI client, no network, no LLM.
"""
import ast
import json
import time
import uuid
from pathlib import Path

import httpx
import pytest

import core.database as _database
import core.kb_eligibility as _elig
import core.knowledge_base as _kb_module
import core.settings as _settings
from app import app
from core.auth import create_access_token, hash_password
from core.database import create_project, create_user_with_role, index_test_cases_sync, init_db

pytestmark = pytest.mark.anyio

ROOT = Path(__file__).resolve().parent.parent
SECRET = "VICTIM-B-PAYROLL-778812"
LEGACY = "QUARANTINED-LEGACY-ROW"


@pytest.fixture(autouse=True)
async def _isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "vapt_batch2.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    from cryptography.fernet import Fernet
    monkeypatch.setenv("PORTAL_FERNET_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(_database, "_fernet", None)
    for name in ("SUBDIR_TG", "SUBDIR_IA", "SUBDIR_VA", "SUBDIR_TR", "SUBDIR_RQ"):
        d = tmp_path / "kb" / name.lower()
        d.mkdir(parents=True)
        monkeypatch.setattr(_kb_module, name, d)
    monkeypatch.setattr(_elig, "OVERRIDES_FILE", tmp_path / "overrides.json")
    await init_db()
    _database.init_kb_index()
    yield tmp_path


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=60)


async def _user(role="project_admin"):
    email = f"{role}-{uuid.uuid4().hex[:8]}@test.local"
    u = await create_user_with_role(email, email.split("@")[0], hash_password("Correct-Horse-1"), role)
    return u, {"Authorization": f"Bearer {create_access_token(u['id'], u['email'])}"}


# ── VAPT-006 ──────────────────────────────────────────────────────────────────

def _tc(name, marker, tags=None):
    return {
        "tc_name": name, "test_type": "Positive", "test_data": marker,
        "feature_tags": tags or [],
        "steps": [
            {"action": f"Navigate to Suppliers work area {marker}", "expected_result": "Work area opens as expected."},
            {"action": f"Click Create Supplier and enter {marker}", "expected_result": "Create Supplier page loads fine."},
            {"action": "Enter the supplier tax registration details", "expected_result": "Values are accepted correctly."},
            {"action": "Submit the supplier for approval workflow", "expected_result": "Supplier is created and approved."},
        ],
        "expected_result": "Supplier created successfully end to end.",
    }


NAME = "Create Supplier with Tax Registration"


def _seed_kb_rows():
    """Same standard Oracle name in project A (older) and B (newer), plus a
    quarantined legacy row with no owner."""
    index_test_cases_sync("kb-A", "Supplier Model", "26C", "Procure to Pay",
                          [_tc(NAME, "project-A-data", ["FEAT-1"])], "a.docx",
                          project_id="101", scope_level="project", provenance_status="resolved")
    time.sleep(0.01)
    index_test_cases_sync("kb-B", "Supplier Model", "26C", "Procure to Pay",
                          [_tc(NAME, SECRET, ["FEAT-1"])], "victim.docx",
                          project_id="202", scope_level="project", provenance_status="resolved")
    time.sleep(0.01)
    index_test_cases_sync("kb-Q", "Supplier Model", "26C", "Procure to Pay",
                          [_tc(NAME + " Legacy", LEGACY, ["FEAT-1"])], "legacy.docx",
                          project_id=None, scope_level="project", provenance_status="quarantined")


def test_vapt006_flow_draft_only_uses_the_callers_project_rows():
    from core.flow_kb_draft import generate_flow_steps_from_kb
    _seed_kb_rows()
    draft = generate_flow_steps_from_kb("Create Supplier", "Supplier Model", project_id="101")
    blob = repr(draft)
    assert draft is not None and "project-A-data" in blob          # owner still gets their own draft
    assert SECRET not in blob and LEGACY not in blob
    assert LEGACY not in repr(generate_flow_steps_from_kb(NAME + " Legacy", "Supplier Model", project_id="101"))
    # Project B's owner sees B's own row
    assert SECRET in repr(generate_flow_steps_from_kb("Create Supplier", "Supplier Model", project_id="202"))


def test_vapt006_flow_draft_fails_closed_without_a_project():
    from core.flow_kb_draft import generate_flow_steps_from_kb
    _seed_kb_rows()
    assert generate_flow_steps_from_kb("Create Supplier", "Supplier Model") is None


async def test_vapt006_flow_draft_route_passes_the_route_project(monkeypatch):
    _seed_kb_rows()
    owner, h = await _user("project_admin")
    p = await create_project(owner["id"], "P", "C", ["AP"])
    seen = {}
    import core.flow_kb_draft as fkd

    def spy(query, module="", project_id=None):
        seen["project_id"] = project_id
        return None
    monkeypatch.setattr(fkd, "generate_flow_steps_from_kb", spy)
    async with _client() as c:
        r = await c.post(f"/api/copilot/projects/{p['id']}/flow-versions/1/generate-draft-steps", headers=h,
                         json={"query": "Create Supplier", "module": "Supplier Model"})
    assert r.status_code == 404                       # spy returns no draft
    assert str(seen["project_id"]) == str(p["id"])


def test_vapt006_chat_hydration_never_resolves_to_another_tenants_row(monkeypatch):
    import core.chat_test_generator as ctg
    from core.knowledge_base import KnowledgeBase
    _seed_kb_rows()
    hit = {"tc_name": NAME, "module": "Supplier Model", "test_type": "Positive", "relevance": 0.95}
    own = ctg._hydrate_kb_hits([hit], "101")
    assert own and "project-A-data" in repr(own) and SECRET not in repr(own)
    assert ctg._hydrate_kb_hits([hit]) == []                              # fail closed without a project
    assert ctg._hydrate_kb_hits([dict(hit, tc_name=NAME + " Legacy")], "101") == []

    monkeypatch.setattr(KnowledgeBase, "retrieve_relevant_test_cases",
                        lambda self, q, module="", limit=10, caller_project_id=None: [hit])
    out = ctg.generate_without_inventory(None, "anthropic", "m", "Create Supplier",
                                         module_hint="Supplier Model", caller_project_id="101")
    assert out["source"] == "kb_reuse" and SECRET not in repr(out["tcs"])
    assert "project-A-data" in repr(out["tcs"])


def test_vapt006_scoped_feature_tag_lookup():
    from core.kb_scoped_queries import find_tests_by_feature_tags
    _seed_kb_rows()
    names = lambda rows: {r["kb_entry_id"] for r in rows}
    assert names(find_tests_by_feature_tags("Supplier Model", ["FEAT-1"], project_ids=["101"])) == {"kb-A"}
    assert names(find_tests_by_feature_tags("Supplier Model", ["FEAT-1"])) == set()       # fail closed
    assert names(find_tests_by_feature_tags("Supplier Model", ["FEAT-1"], project_ids=None)) == {"kb-A", "kb-B"}


def test_vapt006_unscoped_helpers_are_not_called_from_production_code():
    """The old unscoped helpers stay for internal/test use only."""
    banned = {"search_test_cases_sync", "get_full_tc_by_name_sync", "find_tests_by_feature_tags_sync"}
    allowed = {ROOT / "core" / "database.py", ROOT / "core" / "kb_scoped_queries.py"}
    files = [ROOT / "app.py", ROOT / "run_agent.py"]
    for d in ("core", "agent", "orchestration", "validation", "generators", "plugins", "evaluation"):
        files += sorted((ROOT / d).rglob("*.py"))
    offenders = []
    for f in files:
        if f in allowed or not f.exists():
            continue
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            hit = (isinstance(node, ast.Attribute) and node.attr in banned) or \
                  (isinstance(node, ast.Name) and node.id in banned) or \
                  (isinstance(node, ast.ImportFrom) and any(a.name in banned for a in node.names))
            if hit:
                offenders.append(f"{f.relative_to(ROOT)}:{node.lineno}")
    assert not offenders, offenders


def _impact_entry(kb_dir, kb_id, module, project_id, scope_level="project", provenance="resolved"):
    entry = {"kb_id": kb_id, "entry_type": "impact_analysis", "oracle_version": "99D",
             "created_at": "2026-11-01T00:00:00+00:00",
             "project_id": project_id, "scope_level": scope_level, "provenance_status": provenance,
             "meta": {"module": module, "oracle_release": "99D"},
             "impacted_modules": [{"module_name": module, "severity": "High", "summary": f"{module} changed"}]}
    (kb_dir / f"{kb_id}.json").write_text(json.dumps(entry))


def test_vapt006_release_engine_reads_only_visible_impact_entries():
    from core.oracle_intelligence import OracleReleaseIntelligence
    ia = _kb_module.SUBDIR_IA
    _impact_entry(ia, "ia-a", "Module A Only", "101")
    _impact_entry(ia, "ia-b", f"Module {SECRET}", "202")
    _impact_entry(ia, "ia-q", "Module Legacy", None, provenance="quarantined")
    _impact_entry(ia, "ia-g", "Module Shared", None, scope_level="global")
    mods = lambda vis: {m["module_name"] for m in
                        OracleReleaseIntelligence(visible_project_ids=vis)._load_release_data("99D")["impacted_modules"]}
    assert mods(["101"]) == {"Module A Only", "Module Shared"}
    assert mods(()) == {"Module Shared"}                                   # default: shared content only
    assert {"Module A Only", f"Module {SECRET}", "Module Shared"} <= mods(None)   # privileged


async def test_vapt006_intelligence_compare_route_is_tenant_scoped():
    ia = _kb_module.SUBDIR_IA
    a, ha = await _user("project_admin")
    b, hb = await _user("project_admin")
    pa = await create_project(a["id"], "A", "Client A", ["AP"])
    pb = await create_project(b["id"], "B", "Client B", ["AP"])
    _impact_entry(ia, "ia-a", "Module A Only", str(pa["id"]))
    _impact_entry(ia, "ia-b", f"Module {SECRET}", str(pb["id"]))
    async with _client() as c:
        ra = await c.get("/api/intelligence/compare?from_release=99C&to_release=99D", headers=ha)
        rb = await c.get("/api/intelligence/compare?from_release=99C&to_release=99D", headers=hb)
        rd = await c.get("/api/intelligence/download?from_release=99C&to_release=99D&fmt=json", headers=ha)
    assert ra.status_code == 200 and rb.status_code == 200 and rd.status_code == 200
    assert SECRET not in ra.text and SECRET not in rd.text
    assert "Module A Only" in ra.text
    assert SECRET in rb.text                                                 # B still sees its own


# ── VAPT-009: test-data catalog bound to its creator + organization ──────────

CAT = {"Supplier": ["Victim Real Supplier Pvt Ltd"], "Employee ID": ["E-0042-REAL"]}
URL = "/api/project-config/test-data-catalog"


@pytest.fixture()
def _catalog_dir(monkeypatch, _isolated):
    import core.project_config as pc
    d = _isolated / "catalogs"
    monkeypatch.setattr(pc, "_CATALOG_DIR", d)
    return d


async def _org_user(role, org_id):
    email = f"{role}-{uuid.uuid4().hex[:8]}@test.local"
    u = await create_user_with_role(email, email.split("@")[0], hash_password("Correct-Horse-1"), role,
                                    org_id=org_id)
    return u, {"Authorization": f"Bearer {create_access_token(u['id'], u['email'])}"}


async def test_vapt009_stranger_with_same_named_project_is_denied(_catalog_dir):
    from core.database import ensure_organization
    org_v = await ensure_organization(f"Victim-{uuid.uuid4().hex[:6]}")
    org_a = await ensure_organization(f"Attacker-{uuid.uuid4().hex[:6]}")
    victim, hv = await _org_user("project_admin", org_v)
    attacker, ha = await _org_user("viewer", org_a)
    await create_project(victim["id"], "Victim P", "Acme Pharma", ["AP"], org_id=org_v)
    async with _client() as c:
        r = await c.post(URL, headers=hv, json={"client_name": "Acme Pharma", "catalog": CAT})
        assert r.status_code == 200, r.text
        # attacker creates a same-named project (any user may) ...
        await create_project(attacker["id"], "mine", "Acme Pharma", ["AP"], org_id=org_a)
        # ... and a colliding spelling (same storage file)
        await create_project(attacker["id"], "mine2", "Acme.Pharma", ["AP"], org_id=org_a)
        for name in ("Acme Pharma", "Acme.Pharma"):
            assert (await c.get(URL, headers=ha, params={"client_name": name})).status_code == 404
            assert (await c.post(URL, headers=ha, json={"client_name": name,
                                                        "catalog": {"Supplier": ["Attacker Corp"]}})).status_code == 404
            assert (await c.delete(URL, headers=ha, params={"client_name": name})).status_code == 404
        # owner still reads the untouched catalog
        r = await c.get(URL, headers=hv, params={"client_name": "Acme Pharma"})
    assert r.status_code == 200 and r.json()["catalog"] == CAT


async def test_vapt009_creator_same_org_member_and_admin_keep_access(_catalog_dir):
    from core.database import add_project_member, ensure_organization
    org = await ensure_organization(f"Org-{uuid.uuid4().hex[:6]}")
    creator, hc = await _org_user("project_admin", org)
    colleague, hcol = await _org_user("analyst", org)
    outsider_same_org, hout = await _org_user("analyst", org)      # same org, no project with that name
    admin, hadm = await _user("super_admin")
    p = await create_project(creator["id"], "P", "Globex", ["AP"], org_id=org)
    await add_project_member(p["id"], colleague["id"], "analyst", creator["id"])
    async with _client() as c:
        assert (await c.post(URL, headers=hc, json={"client_name": "Globex", "catalog": CAT})).status_code == 200
        assert (await c.get(URL, headers=hcol, params={"client_name": "Globex"})).json()["catalog"] == CAT
        assert (await c.get(URL, headers=hout, params={"client_name": "Globex"})).status_code == 404
        assert (await c.get(URL, headers=hadm, params={"client_name": "Globex"})).json()["catalog"] == CAT
        r = await c.post(URL, headers=hcol, json={"client_name": "Globex", "catalog": {"Supplier": ["New"]}})
        assert r.status_code == 200
        assert (await c.delete(URL, headers=hc, params={"client_name": "Globex"})).json()["deleted"] is True
    from core.project_config import get_test_data_catalog_owner
    assert get_test_data_catalog_owner("Globex") is None


async def test_vapt009_legacy_unowned_catalog_is_privileged_only(_catalog_dir):
    from core.project_config import save_test_data_catalog
    save_test_data_catalog("Initech", CAT)                         # legacy: no ownership record
    user, h = await _user("project_admin")
    admin, hadm = await _user("super_admin")
    await create_project(user["id"], "P", "Initech", ["AP"])
    async with _client() as c:
        assert (await c.get(URL, headers=h, params={"client_name": "Initech"})).status_code == 404
        assert (await c.post(URL, headers=h, json={"client_name": "Initech", "catalog": {}})).status_code == 404
        assert (await c.get(URL, headers=hadm, params={"client_name": "Initech"})).status_code == 200


async def test_vapt009_upload_client_name_loads_catalog_only_when_authorised(_catalog_dir, monkeypatch):
    import app as app_module
    from core.project_config import build_client_config, save_test_data_catalog
    victim, hv = await _user("project_admin")
    save_test_data_catalog("Acme Pharma", CAT, owner={"creator_user_id": victim["id"], "org_id": None})
    attacker, ha = await _user("analyst")
    captured = []

    async def fake_job(job_id, file_path, params, user_id):
        captured.append(build_client_config(
            client_name=params["client_name"], module="AUTO",
            include_test_data_catalog=bool(params.get("test_data_catalog_allowed"))).test_data_catalog)
    monkeypatch.setattr(app_module, "run_generation_job", fake_job)
    files = {"file": ("r.csv", b"Requirement\nPay invoices\n", "text/csv")}
    async with _client() as c:
        ra = await c.post("/upload", headers=ha, data={"client_name": "Acme Pharma", "api_key": "test-not-a-key"},
                          files=files)
        rv = await c.post("/upload", headers=hv, data={"client_name": "Acme Pharma", "api_key": "test-not-a-key"},
                          files=files)
    assert ra.status_code == 202 and rv.status_code == 202, (ra.text, rv.text)
    assert CAT not in [captured[0]] and not captured[0]             # attacker's job: no catalog
    assert captured[1] == CAT                                        # creator's job: own catalog
