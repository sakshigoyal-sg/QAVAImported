"""Clean-checkout matrix for core.knowledge_assets using synthetic datasets only (no restricted content)."""
import copy
import json

import pytest

from core import knowledge_assets as ka

AUTH = {"actions": ["runtime_retrieval"], "sources": [
    {"id": "open_src", "actions": {"runtime_retrieval": "conditional"}},
    {"id": "held_src", "actions": {"runtime_retrieval": "hold"}},
    {"id": "infobeans_internal_ombp_workbooks", "actions": {"runtime_retrieval": "hold"}}]}


def manifest():
    return {"_meta": {"default_posture": "P0"}, "datasets": [
        {"id": "open_ds", "path": "k/open/", "kind": "prefix", "distribution": "git", "upstream_sources": ["open_src"],
         "audiences": {"P0": ["dev", "ci", "staging", "production"]}, "provides": ["cap_open"], "required_files": ["a.json"]},
        {"id": "held_ds", "path": "k/held.json", "kind": "file", "distribution": "controlled", "upstream_sources": ["held_src"],
         "audiences": {"P0": ["dev"], "P1": ["dev", "staging"]}, "provides": ["cap_held"]}],
        "capabilities": [{"id": "cap_open", "name": "Open", "requires": ["open_ds"]},
                         {"id": "cap_held", "name": "Held", "requires": ["held_ds"]},
                         {"id": "cap_both", "name": "Both", "requires": ["open_ds", "held_ds"]}]}


@pytest.fixture(autouse=True)
def _auth(monkeypatch):
    monkeypatch.setattr(ka.source_authorization, "load_registry", lambda path=None: AUTH)


def build(root, held=True, open_=True):
    if open_:
        (root / "k/open").mkdir(parents=True)
        (root / "k/open/a.json").write_text('{"x": 1}')
    if held:
        (root / "k").mkdir(exist_ok=True)
        (root / "k/held.json").write_text('{"y": 2}')
    return ka.LocalFilesystemStore(root)


def states(m, store, **kw):
    return {c["id"]: c["state"] for c in ka.capability_status(manifest=m, store=store, **kw)}


def with_hashes(m, store):
    for d in m["datasets"]:
        if store.exists(d["path"]):
            d["bundle"] = ka.bundle_hash(store, d)
    return m


def test_manifest_valid_and_unknown_source_fails():
    assert ka.validate_manifest(manifest()) == []
    m = manifest()
    m["datasets"][0]["upstream_sources"] = ["nope"]
    assert any("unknown source id" in p for p in ka.validate_manifest(m))


def test_restricted_dataset_cannot_be_opened_to_shared_audience_under_p0():
    m = manifest()
    m["datasets"][1]["audiences"]["P0"] = ["dev", "production"]
    assert any("outside dev under P0" in p for p in ka.validate_manifest(m))
    m = manifest()
    m["datasets"][1]["distribution"] = "git"
    assert any("expected 'controlled'" in p for p in ka.validate_manifest(m))


def test_ombp_stays_dev_only():
    m = manifest()
    m["datasets"][1]["upstream_sources"] = ["infobeans_internal_ombp_workbooks"]
    m["datasets"][1]["audiences"]["P1"] = ["dev", "staging"]
    assert any("OMBP" in p for p in ka.validate_manifest(m))


def test_full_bundle_dev_all_available(tmp_path):
    store = build(tmp_path)
    assert set(states(with_hashes(manifest(), store), store, settings=ka.Settings("P0", "dev")).values()) == {"available"}


def test_clean_checkout_without_bundle_reports_reason_not_exception(tmp_path):
    store = build(tmp_path, held=False)
    s = ka.capability_status(manifest=manifest(), store=store, settings=ka.Settings("P0", "dev"))
    by = {c["id"]: c for c in s}
    assert by["cap_open"]["state"] == "available"
    assert by["cap_held"]["state"] == "unavailable" and "absent" in by["cap_held"]["reason"]
    assert by["cap_both"]["state"] == "degraded"  # partial: named, never half-served as available


def test_rights_block_even_when_file_present(tmp_path):
    store = build(tmp_path)
    for env in ("ci", "staging", "production"):
        c = ka.capability_status("cap_held", manifest=manifest(), store=store, settings=ka.Settings("P0", env))
        assert c["state"] == "unavailable" and "not permitted" in c["reason"]


def test_p1_opens_only_listed_audiences(tmp_path):
    store = build(tmp_path)
    assert ka.capability_status("cap_held", manifest=manifest(), store=store, settings=ka.Settings("P1", "staging"))["state"] == "available"
    assert ka.capability_status("cap_held", manifest=manifest(), store=store, settings=ka.Settings("P1", "production"))["state"] == "unavailable"


def test_corrupt_json_and_partial_install(tmp_path):
    store = build(tmp_path)
    (tmp_path / "k/held.json").write_text("{broken")
    assert ka.capability_status("cap_held", manifest=manifest(), store=store, settings=ka.Settings("P0", "dev"))["datasets"][0]["state"] == "corrupt"
    (tmp_path / "k/open/a.json").unlink()
    (tmp_path / "k/open/b.json").write_text("{}")
    assert ka.capability_status("cap_open", manifest=manifest(), store=store, settings=ka.Settings("P0", "dev"))["datasets"][0]["state"] == "corrupt"


def test_hash_mismatch_shipped_is_corrupt_controlled_is_stale(tmp_path):
    store = build(tmp_path)
    m = with_hashes(manifest(), store)
    (tmp_path / "k/open/a.json").write_text('{"x": 2}')
    (tmp_path / "k/held.json").write_text('{"y": 3}')
    st = ka.Settings("P0", "dev")
    assert ka.capability_status("cap_open", manifest=m, store=store, settings=st)["datasets"][0]["state"] == "corrupt"
    assert ka.capability_status("cap_held", manifest=m, store=store, settings=st)["datasets"][0]["state"] == "available"  # cheap path
    assert ka.capability_status("cap_held", manifest=m, store=store, settings=st, verify=True)["datasets"][0]["state"] == "stale"


def test_unknown_posture_and_environment_do_not_widen(monkeypatch):
    monkeypatch.setenv("QAVA_KNOWLEDGE_POSTURE", "P9")
    monkeypatch.setenv("QAVA_ENVIRONMENT", "laptop")
    s = ka.settings_from_env(manifest())
    assert (s.posture, s.environment) == ("P0", "production")


def test_summary_line_and_unknown_capability(tmp_path):
    store = build(tmp_path)
    caps = ka.capability_status(manifest=manifest(), store=store, settings=ka.Settings("P0", "dev"))
    assert ka.summary_line(caps).startswith("knowledge capabilities: cap_open=available")
    assert ka.capability_status("zzz", manifest=manifest(), store=store, settings=ka.Settings("P0", "dev")) is None


def test_real_manifest_is_consistent_with_authorization_registry(monkeypatch):
    monkeypatch.undo()
    assert ka.validate_manifest(ka.load_manifest()) == []


def test_real_manifest_covers_every_controlled_dataset_it_names():
    reg = json.loads((ka.ROOT / "data/oracle_knowledge/controlled_datasets.json").read_text())
    paths = {d["path"] for d in reg["datasets"]}
    for d in ka.load_manifest()["datasets"]:
        if d["distribution"] == "controlled":
            assert d["path"] in paths, f"{d['id']} is controlled in the knowledge manifest but not in controlled_datasets.json"


def test_endpoint_shapes_differ_for_user_and_admin(monkeypatch):
    import asyncio

    from core.api_routes.knowledge_capabilities import get_knowledge_capabilities as handler
    monkeypatch.undo()
    user = asyncio.run(handler(current_user={"role": "project_admin"}))
    admin = asyncio.run(handler(current_user={"role": "super_admin"}))
    assert all("datasets" not in c for c in user["capabilities"]) and "posture" not in user
    assert all("datasets" in c for c in admin["capabilities"]) and admin["posture"] in ("P0", "P1", "P2")
    assert all(c["reason"] in ("", "Not available in this environment.") for c in user["capabilities"])


def test_grounded_context_reports_unavailable_capabilities(monkeypatch):
    from core.knowledge_service import GroundedContext
    ctx = GroundedContext(feature="f", module="m", release=None, query="q")
    ctx.source_availability = {"module_intelligence": "unavailable", "setup_intelligence": "available"}
    assert ctx.unavailable_capabilities == ["module_intelligence"]


def test_external_bundle_wins_and_checkout_fills_the_rest(tmp_path, monkeypatch):
    ext, repo = tmp_path / "ext", tmp_path / "repo"
    (ext / "k").mkdir(parents=True)
    (ext / "k/held.json").write_text('{"from": "ext"}')
    build(repo)  # checkout carries both datasets; the bundle carries only the controlled one
    store = ka.LocalFilesystemStore(ext, repo)
    assert store.read_bytes("k/held.json") == b'{"from": "ext"}'
    assert store.list_files("k/open/") == ["k/open/a.json"]  # shipped dataset still comes from the checkout
    st = ka.Settings("P0", "dev")
    assert set(states(manifest(), store, settings=st).values()) == {"available"}


def test_resolve_path_prefers_external_when_present(tmp_path, monkeypatch):
    (tmp_path / "data/oracle_knowledge/modules").mkdir(parents=True)
    monkeypatch.setenv("QAVA_KNOWLEDGE_DIR", str(tmp_path))
    assert ka.resolve_path("data/oracle_knowledge/modules") == tmp_path / "data/oracle_knowledge/modules"
    assert ka.resolve_path("data/oracle_knowledge/process_models") == ka.ROOT / "data/oracle_knowledge/process_models"
    monkeypatch.delenv("QAVA_KNOWLEDGE_DIR")
    assert ka.resolve_path("data/oracle_knowledge/modules") == ka.ROOT / "data/oracle_knowledge/modules"


def test_grounding_summary_lists_sources_and_unavailable_capabilities():
    from core.knowledge_service import GroundedContext, ProvenanceRecord, grounding_summary
    ctx = GroundedContext(feature="f", module="m", release=None, query="q")
    ctx.provenance = [ProvenanceRecord("taxonomy", "x"), ProvenanceRecord("catalog:fdd", "y"), ProvenanceRecord("taxonomy", "z")]
    ctx.source_availability = {"core_hr_grounding": "unavailable"}
    ctx.source_status = {"chunks": "error"}
    s = grounding_summary(ctx)
    assert s == {"sources_used": ["catalog", "taxonomy"], "capabilities_unavailable": ["core_hr_grounding"], "retrievers_failed": ["chunks"]}
    assert grounding_summary(None)["sources_used"] == []


def test_copilot_notice_only_when_core_hr_question_and_capability_unavailable(monkeypatch):
    from core.copilot.rag import query_engine as qe
    q = "How do I set up legal employers, business units and jobs in Core HR?"
    monkeypatch.setattr(ka, "capability_status", lambda cid=None, **k: {"state": "unavailable"})
    assert qe.capability_notice(q, "") and "Core HR reference not available" in qe.capability_notice(q, "")
    assert qe.capability_notice("What is the weather?", "") == ""
    monkeypatch.setattr(ka, "capability_status", lambda cid=None, **k: {"state": "available"})
    assert qe.capability_notice(q, "") == ""


def test_every_controlled_path_is_in_the_backup_manifest():
    reg = json.loads((ka.ROOT / "data/oracle_knowledge/controlled_datasets.json").read_text())
    covered = {d["path"] for d in ka.load_manifest()["datasets"] if d["distribution"] == "controlled"}
    assert {d["path"] for d in reg["datasets"]} <= covered, "controlled path missing from knowledge_manifest.json: the backup would skip it"
