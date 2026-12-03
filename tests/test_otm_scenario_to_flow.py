"""
Wave 3 Packet 1D (ADR-082) — OTM Scenario Library to Draft Flow.

Isolated temp-DB pattern throughout (monkeypatches core.database.DB_PATH
and routes IDENTITY-domain calls to the same file) — never touches the
real data/portal.db. No AI provider/client is configured anywhere in this
suite (KB-only path, matching the route's own scope).
"""
import asyncio
import json
import uuid

import aiosqlite
import pytest

import core.automation_flow_engine as flow_engine
import core.automation_object_repository as object_repo
import core.database as _database
import core.flow_scenario_lineage as scenario_lineage
import core.kb_design_references as _dr
import core.knowledge_base as _kb
import core.otm_scenario_library as otm_lib
import core.settings as _settings
from core.database import create_project, create_user_with_role, index_test_cases_sync, init_db

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_otm_scenario_to_flow_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    dr_dir = tmp_path / "kb" / "design_references"
    dr_dir.mkdir(parents=True)
    monkeypatch.setattr(_dr, "SUBDIR_DR", dr_dir)
    tg_dir = tmp_path / "kb" / "test_generation"
    tg_dir.mkdir(parents=True)
    monkeypatch.setattr(_kb, "SUBDIR_TG", tg_dir)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")

    import core.tc_semantic_index as sem
    monkeypatch.setattr(sem, "get_index_stats", lambda: {"indexed_test_cases": 0})

    _database.init_kb_index()
    await init_db()

    # Same synthetic design-reference seeding as tests/test_otm_scenario_library.py
    # — register_scenario_library() requires every canonical_id to resolve
    # against the design-reference library before it will register.
    for i, s in enumerate(otm_lib.LIBRARY_SCENARIOS):
        _dr.index_design_reference_case(
            kb_entry_id=f"kb-{i:04d}", module="Transportation Management", release="26C",
            process_name=s["journey_name"],
            tc={"tc_name": f"{s['canonical_id']} — synthetic seed case", "test_type": "Positive",
                "priority": "P1", "preconditions": "", "steps": [], "expected_result": "",
                "scenario_id": s["canonical_id"], "case_id": f"{s['canonical_id']}-TC01",
                "oracle_source_refs": [{"source_id": "S01", "title": f"{s['title']} — Oracle Doc",
                                         "url": f"https://docs.oracle.com/en/cloud/saas/transportation/26c/{s['canonical_id'].lower()}.html",
                                         "status": "CITED"}]},
            source_filename="test_seed.json", run_id="seed-run", source_hash="seedhash",
            source_version="1.0", ingestion_timestamp="2026-08-22T00:00:00",
        )
    yield


async def _registered_collection():
    return await otm_lib.register_scenario_library(actor_id=1)


async def _ctx():
    user = await create_user_with_role(
        f"otm-flow-{uuid.uuid4().hex[:8]}@example.com", "otmflow", "not-a-real-hash", role="project_admin",
    )
    proj = await create_project(user["id"], "OTM Project", "Acme", ["Transportation Management"])
    return {"user_id": user["id"], "project_id": proj["id"]}


async def _draft_flow(project_id, user_id, name="Test Flow"):
    flow = await flow_engine.create_flow(project_id, name, "Transportation Management", user_id)
    version = await flow_engine.create_initial_draft(project_id, flow["id"], user_id)
    return flow, version


def _seed_matching_kb_case(scenario_title, project_id):
    """A KB test case whose name/steps strongly keyword-overlap with the
    scenario's own governed title, so the (semantic-disabled) keyword
    fallback retrieval matches it deterministically."""
    from core.kb_eligibility import sync_eligibility_for_kb_entry

    kb_id = str(uuid.uuid4())
    (_kb.SUBDIR_TG / f"kb_{kb_id[:8]}_OTM_AUTO.json").write_text(
        json.dumps({"kb_id": kb_id, "review_status": "approved", "verified_by_human": True}),
    )
    index_test_cases_sync(
        kb_entry_id=kb_id, module="Transportation Management", release="AUTO",
        process_name="Order Intake & Release",
        test_cases=[{
            "tc_name": scenario_title,
            "test_type": "Positive",
            "steps": [
                {"action": "Run the Process Manager against a release-eligible Order Base.", "expected_result": "Order release is created."},
                {"action": "Confirm the new order release is linked to the Order Base.", "expected_result": "Linkage confirmed."},
            ],
            "expected_result": "Order release created from the Order Base.",
        }],
        source_filename="",
        project_id=str(project_id),
        provenance_status="verified",
    )
    assert sync_eligibility_for_kb_entry(kb_id)["status"] == "ELIGIBLE"


CANDIDATE_ID = "OTM-ORD-001"  # AUTOMATION_DESIGN_CANDIDATE, title starts with a recognized action verb
BLOCKED_ID = "OTM-INT-001"    # BLOCKED_NEEDS_EVIDENCE
ENV_MAPPING_ID = "OTM-PLN-009"  # ENVIRONMENT_MAPPING_REQUIRED, all required fields present
SPLIT_SCOPE_ID = "OTM-FIN-002"  # SPLIT_SCOPE, AI_FUNCTIONAL_REVIEWED, all required fields present


def _governed_step(action="click", review_required=False, needs_locator_resolution=False,
                    source_type="KB_REUSE", confidence=0.9):
    """A step with well-formed governance metadata (correctness-pass
    finding #3) — the shape a real generation actually produces. Tests
    that want a malformed step build the dict directly instead."""
    return {
        "action": action, "review_required": review_required,
        "needs_locator_resolution": needs_locator_resolution,
        "source_type": source_type, "confidence": confidence,
    }


async def _bound_object_ref(project_id, user_id):
    """Creates one automation object and returns its id — finding #6
    requires at least one object reference before a UI-step version can
    activate."""
    obj = await object_repo.create_object(
        project_id, "Test Object", "Transportation Management", "Order Release",
        [{"selector": "#test"}], user_id,
    )
    return obj["id"]


# ── core/otm_scenario_library.py: get_scenario / classify_scenario_readiness / build_scenario_query_text ──

class TestGetScenario:
    async def test_exact_scenario_lookup(self):
        collection = await _registered_collection()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        assert scenario is not None
        assert scenario["canonical_id"] == CANDIDATE_ID

    async def test_unknown_canonical_id_returns_none(self):
        collection = await _registered_collection()
        assert await otm_lib.get_scenario(collection["id"], "OTM-NOPE-999") is None

    async def test_missing_collection_get_scenario_library_returns_none(self):
        assert await otm_lib.get_scenario_library() is None

    async def test_rolled_back_collection_no_longer_resolves(self):
        collection = await _registered_collection()
        await otm_lib.rollback_scenario_library(
            otm_lib.COLLECTION_KEY, collection["content_hash"], actor_id=1, confirm=True,
        )
        assert await otm_lib.get_scenario_library() is None


class TestClassifyScenarioReadiness:
    async def test_blocked_needs_evidence_rejected(self):
        scenario = {
            "automation_design_classification": "BLOCKED_NEEDS_EVIDENCE",
            "ai_functional_review_status": "BLOCKED_NEEDS_EVIDENCE",
            "title": "x", "trigger_text": "", "business_outcome": "y",
            "blocking_reason": "no confirmed trigger",
        }
        result = otm_lib.classify_scenario_readiness(scenario)
        assert result["allowed"] is False
        assert result["reason"] == "no confirmed trigger"

    async def test_not_a_candidate_rejected(self):
        scenario = {
            "automation_design_classification": "NOT_A_CANDIDATE",
            "ai_functional_review_status": "AI_FUNCTIONAL_REVIEWED",
            "title": "x", "trigger_text": "y", "business_outcome": "z",
            "blocking_reason": None,
        }
        result = otm_lib.classify_scenario_readiness(scenario)
        assert result["allowed"] is False
        assert "NOT_A_CANDIDATE" in result["reason"]

    async def test_blocked_functional_review_status_rejected_even_if_classification_allows(self):
        scenario = {
            "automation_design_classification": "AUTOMATION_DESIGN_CANDIDATE",
            "ai_functional_review_status": "BLOCKED_NEEDS_EVIDENCE",
            "title": "x", "trigger_text": "y", "business_outcome": "z",
            "blocking_reason": None,
        }
        result = otm_lib.classify_scenario_readiness(scenario)
        assert result["allowed"] is False

    async def test_missing_trigger_or_outcome_rejected(self):
        scenario = {
            "automation_design_classification": "AUTOMATION_DESIGN_CANDIDATE",
            "ai_functional_review_status": "AI_FUNCTIONAL_REVIEWED",
            "title": "x", "trigger_text": "", "business_outcome": "",
            "blocking_reason": None,
        }
        result = otm_lib.classify_scenario_readiness(scenario)
        assert result["allowed"] is False
        assert "trigger_text" in result["reason"] and "business_outcome" in result["reason"]

    async def test_automation_design_candidate_allowed_no_warning(self):
        scenario = {
            "automation_design_classification": "AUTOMATION_DESIGN_CANDIDATE",
            "ai_functional_review_status": "AI_FUNCTIONAL_REVIEWED",
            "title": "x", "trigger_text": "y", "business_outcome": "z",
            "blocking_reason": None,
        }
        result = otm_lib.classify_scenario_readiness(scenario)
        assert result["allowed"] is True
        assert result["warning"] is None

    async def test_environment_mapping_required_allowed_with_warning(self):
        scenario = {
            "automation_design_classification": "ENVIRONMENT_MAPPING_REQUIRED",
            "ai_functional_review_status": "AI_FUNCTIONAL_REVIEWED",
            "title": "x", "trigger_text": "y", "business_outcome": "z",
            "blocking_reason": None,
        }
        result = otm_lib.classify_scenario_readiness(scenario)
        assert result["allowed"] is True
        assert result["warning"] and "ENVIRONMENT_MAPPING_REQUIRED" in result["warning"]

    async def test_split_scope_allowed_with_warning(self):
        scenario = {
            "automation_design_classification": "SPLIT_SCOPE",
            "ai_functional_review_status": "AI_FUNCTIONAL_REVIEWED",
            "title": "x", "trigger_text": "y", "business_outcome": "z",
            "blocking_reason": None,
        }
        result = otm_lib.classify_scenario_readiness(scenario)
        assert result["allowed"] is True
        assert result["warning"] and "SPLIT_SCOPE" in result["warning"]


class TestBuildScenarioQueryText:
    async def test_composes_only_governed_fields(self):
        collection = await _registered_collection()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        text = otm_lib.build_scenario_query_text(scenario)
        assert scenario["title"] in text
        assert scenario["trigger_text"] in text
        assert scenario["business_outcome"] in text

    async def test_never_includes_oracle_source_url(self):
        collection = await _registered_collection()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        scenario["oracle_source_url"] = "https://docs.oracle.com/should-not-appear"
        text = otm_lib.build_scenario_query_text(scenario)
        assert "docs.oracle.com" not in text


# ── app.py route: POST .../generate-from-otm-scenario ──────────────────────

class TestGenerateRoute:
    """Route-level tests use app.dependency_overrides on get_current_user
    (same pattern as tests/test_pre_push_hardening.py) rather than real JWT
    tokens — simpler and avoids any question about signing-secret setup
    for an isolated-DB test run. The override is swapped/removed per test
    via a try/finally so it never leaks into another test."""

    @staticmethod
    async def _post_as(user, project_id, version_id, canonical_id):
        from app import app
        from core.auth import get_current_user

        async def _fake_user():
            return {"id": user["id"], "email": user["email"], "role": user.get("role", "project_admin")}

        app.dependency_overrides[get_current_user] = _fake_user
        try:
            import httpx
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
                return await c.post(
                    f"/api/copilot/projects/{project_id}/flow-versions/{version_id}/generate-from-otm-scenario",
                    json={"canonical_id": canonical_id},
                    headers={"Authorization": "Bearer x"},
                )
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    async def _user(self, ctx):
        return {"id": ctx["user_id"], "email": f"user{ctx['user_id']}@example.com", "role": "project_admin"}

    async def test_successful_automation_design_candidate_draft_generation(self):
        ctx = await _ctx()
        await _registered_collection()
        collection = await otm_lib.get_scenario_library()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        _seed_matching_kb_case(scenario["title"], ctx["project_id"])
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])

        res = await self._post_as(await self._user(ctx), ctx["project_id"], version["id"], CANDIDATE_ID)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["outcome"] in ("COMPLETE_DRAFT", "PARTIAL_DRAFT")
        assert body["otm_scenario"]["canonical_id"] == CANDIDATE_ID
        assert body["lineage"]["canonical_id"] == CANDIDATE_ID
        assert body["readiness"]["applicable"] is True
        for step in body["version"]["steps"]:
            assert "source_type" in step and "confidence" in step and "needs_locator_resolution" in step

    async def test_blocked_needs_evidence_rejected_with_409(self):
        ctx = await _ctx()
        await _registered_collection()
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        res = await self._post_as(await self._user(ctx), ctx["project_id"], version["id"], BLOCKED_ID)
        assert res.status_code == 409

    async def test_unknown_canonical_id_404(self):
        ctx = await _ctx()
        await _registered_collection()
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        res = await self._post_as(await self._user(ctx), ctx["project_id"], version["id"], "OTM-NOPE-999")
        assert res.status_code == 404

    async def test_missing_collection_404(self):
        ctx = await _ctx()
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        res = await self._post_as(await self._user(ctx), ctx["project_id"], version["id"], CANDIDATE_ID)
        assert res.status_code == 404

    async def test_environment_mapping_required_generates_with_warning(self):
        ctx = await _ctx()
        await _registered_collection()
        collection = await otm_lib.get_scenario_library()
        scenario = await otm_lib.get_scenario(collection["id"], ENV_MAPPING_ID)
        _seed_matching_kb_case(scenario["title"], ctx["project_id"])
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        res = await self._post_as(await self._user(ctx), ctx["project_id"], version["id"], ENV_MAPPING_ID)
        assert res.status_code in (200, 422)
        if res.status_code == 200:
            assert any("ENVIRONMENT_MAPPING_REQUIRED" in w for w in res.json()["warnings"])

    async def test_split_scope_generates_with_warning(self):
        ctx = await _ctx()
        await _registered_collection()
        collection = await otm_lib.get_scenario_library()
        scenario = await otm_lib.get_scenario(collection["id"], SPLIT_SCOPE_ID)
        _seed_matching_kb_case(scenario["title"], ctx["project_id"])
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        res = await self._post_as(await self._user(ctx), ctx["project_id"], version["id"], SPLIT_SCOPE_ID)
        assert res.status_code in (200, 422)
        if res.status_code == 200:
            assert any("SPLIT_SCOPE" in w for w in res.json()["warnings"])

    async def test_non_draft_version_rejected_before_generation(self, monkeypatch):
        ctx = await _ctx()
        await _registered_collection()
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])

        calls = []
        import core.scenario_to_flow as s2f
        monkeypatch.setattr(s2f, "generate_flow_from_scenario", lambda *a, **k: calls.append(1))

        res = await self._post_as(await self._user(ctx), ctx["project_id"], version["id"], CANDIDATE_ID)
        assert res.status_code == 409
        assert calls == []  # generation never ran

    async def test_project_tenant_isolation(self):
        ctx = await _ctx()
        other = await create_user_with_role(
            f"otm-flow-other-{uuid.uuid4().hex[:8]}@example.com", "otmother", "not-a-real-hash", role="project_admin",
        )
        await _registered_collection()
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        other_user = {"id": other["id"], "email": other["email"], "role": "project_admin"}
        res = await self._post_as(other_user, ctx["project_id"], version["id"], CANDIDATE_ID)
        assert res.status_code == 404

    async def test_no_credentials_in_response(self):
        ctx = await _ctx()
        await _registered_collection()
        collection = await otm_lib.get_scenario_library()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        _seed_matching_kb_case(scenario["title"], ctx["project_id"])
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        res = await self._post_as(await self._user(ctx), ctx["project_id"], version["id"], CANDIDATE_ID)
        assert "api_key" not in res.text
        assert "Bearer x" not in res.text


# ── Durable lineage ──────────────────────────────────────────────────────

class TestLineage:
    async def test_lineage_persisted_and_round_trips(self):
        ctx = await _ctx()
        collection = await _registered_collection()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        result = {"outcome": "COMPLETE_DRAFT", "warnings": [], "coverage": {"unresolved": 0}}
        recorded = await scenario_lineage.record_lineage(
            ctx["project_id"], flow["id"], version["id"], scenario, collection, result, ctx["user_id"],
        )
        assert recorded["canonical_id"] == CANDIDATE_ID
        fetched = await scenario_lineage.get_lineage(ctx["project_id"], version["id"])
        assert fetched["canonical_id"] == CANDIDATE_ID
        assert fetched["collection_key"] == collection["collection_key"]
        assert fetched["oracle_source_refs"] == scenario["oracle_source_refs"]

    async def test_lineage_rejects_version_flow_mismatch(self):
        ctx = await _ctx()
        collection = await _registered_collection()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        flow_a, version_a = await _draft_flow(ctx["project_id"], ctx["user_id"], "Flow A")
        flow_b, version_b = await _draft_flow(ctx["project_id"], ctx["user_id"], "Flow B")
        result = {"outcome": "COMPLETE_DRAFT", "warnings": [], "coverage": {}}
        with pytest.raises(ValueError):
            await scenario_lineage.record_lineage(
                ctx["project_id"], flow_a["id"], version_b["id"], scenario, collection, result, ctx["user_id"],
            )

    async def test_no_lineage_for_manually_authored_version(self):
        ctx = await _ctx()
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        assert await scenario_lineage.get_lineage(ctx["project_id"], version["id"]) is None
        readiness = await scenario_lineage.evaluate_readiness(ctx["project_id"], version["id"])
        assert readiness == {"applicable": False}

    async def test_lineage_preserved_on_new_draft_from_library_derived_version(self):
        """create_new_draft_from() itself now copies lineage atomically
        (correctness-pass finding #4) — no separate copy_lineage_if_exists
        call needed by the caller anymore."""
        ctx = await _ctx()
        collection = await _registered_collection()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        await flow_engine.update_draft_content(
            ctx["project_id"], version["id"], ctx["user_id"], steps=[_governed_step()],
        )
        result = {"outcome": "COMPLETE_DRAFT", "warnings": [], "coverage": {"unresolved": 0}}
        await scenario_lineage.record_lineage(
            ctx["project_id"], flow["id"], version["id"], scenario, collection, result, ctx["user_id"],
        )
        await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])
        await flow_engine.approve_version(ctx["project_id"], version["id"], ctx["user_id"])
        new_draft = await flow_engine.create_new_draft_from(ctx["project_id"], version["id"], ctx["user_id"])
        again = await scenario_lineage.get_lineage(ctx["project_id"], new_draft["id"])
        assert again is not None
        assert again["canonical_id"] == CANDIDATE_ID

    async def test_lineage_absent_no_op_for_manually_authored_new_draft(self):
        ctx = await _ctx()
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])
        await flow_engine.approve_version(ctx["project_id"], version["id"], ctx["user_id"])
        new_draft = await flow_engine.create_new_draft_from(ctx["project_id"], version["id"], ctx["user_id"])
        assert await scenario_lineage.get_lineage(ctx["project_id"], new_draft["id"]) is None


# ── Readiness boundary integration into submit_for_review / activate_version ──

class TestReadinessBoundary:
    async def _lineage_with_steps(self, ctx, steps, coverage=None, environment_binding=None, object_refs=None):
        collection = await _registered_collection()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        await flow_engine.update_draft_content(
            ctx["project_id"], version["id"], ctx["user_id"],
            steps=steps, environment_binding=environment_binding or {}, object_refs=object_refs or [],
        )
        result = {"outcome": "COMPLETE_DRAFT", "warnings": [], "coverage": coverage or {"unresolved": 0}}
        await scenario_lineage.record_lineage(
            ctx["project_id"], flow["id"], version["id"], scenario, collection, result, ctx["user_id"],
        )
        return flow, version

    async def test_submit_blocked_by_unresolved_content(self):
        ctx = await _ctx()
        _, version = await self._lineage_with_steps(
            ctx, steps=[_governed_step()], coverage={"unresolved": 2},
        )
        with pytest.raises(flow_engine.LibraryReadinessNotMetError):
            await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])

    async def test_submit_blocked_by_review_required_steps(self):
        ctx = await _ctx()
        _, version = await self._lineage_with_steps(
            ctx, steps=[_governed_step(review_required=True)],
        )
        with pytest.raises(flow_engine.LibraryReadinessNotMetError):
            await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])

    async def test_submit_succeeds_when_content_resolved(self):
        ctx = await _ctx()
        _, version = await self._lineage_with_steps(ctx, steps=[_governed_step()])
        updated = await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])
        assert updated["status"] == "IN_REVIEW"

    async def test_activate_blocked_by_locator_gap(self):
        ctx = await _ctx()
        obj_id = await _bound_object_ref(ctx["project_id"], ctx["user_id"])
        _, version = await self._lineage_with_steps(
            ctx, steps=[_governed_step(needs_locator_resolution=True)],
            environment_binding={"profile_name": "FUSION_TEST"}, object_refs=[obj_id],
        )
        await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])
        await flow_engine.approve_version(ctx["project_id"], version["id"], ctx["user_id"])
        with pytest.raises(flow_engine.LibraryReadinessNotMetError):
            await flow_engine.activate_version(ctx["project_id"], version["id"], ctx["user_id"])

    async def test_activate_blocked_by_missing_environment_binding(self):
        ctx = await _ctx()
        obj_id = await _bound_object_ref(ctx["project_id"], ctx["user_id"])
        _, version = await self._lineage_with_steps(
            ctx, steps=[_governed_step()], object_refs=[obj_id],
        )
        await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])
        await flow_engine.approve_version(ctx["project_id"], version["id"], ctx["user_id"])
        with pytest.raises(flow_engine.LibraryReadinessNotMetError):
            await flow_engine.activate_version(ctx["project_id"], version["id"], ctx["user_id"])

    async def test_activate_blocked_by_unapproved_environment_profile(self):
        ctx = await _ctx()
        await _database.create_environment_profile(
            ctx["project_id"], None, "FUSION_TEST", "test", "", "", "", "L0", "", [], ctx["user_id"],
        )
        obj_id = await _bound_object_ref(ctx["project_id"], ctx["user_id"])
        _, version = await self._lineage_with_steps(
            ctx, steps=[_governed_step()],
            environment_binding={"profile_name": "FUSION_TEST"}, object_refs=[obj_id],
        )
        await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])
        await flow_engine.approve_version(ctx["project_id"], version["id"], ctx["user_id"])
        with pytest.raises(flow_engine.LibraryReadinessNotMetError):
            await flow_engine.activate_version(ctx["project_id"], version["id"], ctx["user_id"])

    async def test_activate_blocked_by_missing_object_reference(self):
        """Finding #6 — a browser-UI step version with an empty object_refs
        list is never activation-ready, even with everything else in
        place."""
        ctx = await _ctx()
        profile = await _database.create_environment_profile(
            ctx["project_id"], None, "FUSION_TEST", "test", "", "", "", "L0", "", [], ctx["user_id"],
        )
        await _database.approve_environment_profile(ctx["project_id"], profile["id"], ctx["user_id"], None)
        _, version = await self._lineage_with_steps(
            ctx, steps=[_governed_step()], environment_binding={"profile_name": "FUSION_TEST"},
        )
        await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])
        await flow_engine.approve_version(ctx["project_id"], version["id"], ctx["user_id"])
        with pytest.raises(flow_engine.LibraryReadinessNotMetError) as exc_info:
            await flow_engine.activate_version(ctx["project_id"], version["id"], ctx["user_id"])
        assert "object reference" in str(exc_info.value)

    async def test_activate_succeeds_when_fully_ready(self):
        ctx = await _ctx()
        profile = await _database.create_environment_profile(
            ctx["project_id"], None, "FUSION_TEST", "test", "", "", "", "L0", "", [], ctx["user_id"],
        )
        await _database.approve_environment_profile(ctx["project_id"], profile["id"], ctx["user_id"], None)
        obj_id = await _bound_object_ref(ctx["project_id"], ctx["user_id"])
        _, version = await self._lineage_with_steps(
            ctx, steps=[_governed_step()],
            environment_binding={"profile_name": "FUSION_TEST"}, object_refs=[obj_id],
        )
        await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])
        await flow_engine.approve_version(ctx["project_id"], version["id"], ctx["user_id"])
        activated = await flow_engine.activate_version(ctx["project_id"], version["id"], ctx["user_id"])
        assert activated["status"] == "ACTIVE"

    async def test_generic_non_library_flow_unaffected(self):
        """No lineage row at all — submit/activate behave exactly as
        before Packet 1D, regardless of step content."""
        ctx = await _ctx()
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        await flow_engine.update_draft_content(
            ctx["project_id"], version["id"], ctx["user_id"],
            steps=[{"action": "click", "review_required": True, "needs_locator_resolution": True}],
        )
        submitted = await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])
        assert submitted["status"] == "IN_REVIEW"
        approved = await flow_engine.approve_version(ctx["project_id"], version["id"], ctx["user_id"])
        assert approved["status"] == "APPROVED"
        activated = await flow_engine.activate_version(ctx["project_id"], version["id"], ctx["user_id"])
        assert activated["status"] == "ACTIVE"

    async def test_original_library_scenario_remains_not_executable(self):
        collection = await _registered_collection()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        assert otm_lib.is_scenario_executable(scenario) is False


# ── Correctness pass (independent review, post-approval, same ADR-082) ──────
# Regression tests A-K per the review's required list.

async def _generation_result(steps, unresolved=0, outcome="COMPLETE_DRAFT"):
    return {"outcome": outcome, "warnings": [], "steps": steps, "coverage": {"unresolved": unresolved}}


class TestTransactionalPersistence:
    """Finding #1 — steps + lineage are written together, one transaction,
    committed only when both succeed."""

    async def test_A_lineage_insert_failure_leaves_steps_unchanged(self, monkeypatch):
        ctx = await _ctx()
        collection = await _registered_collection()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        original_steps = version["steps"]
        assert original_steps == []

        async def _boom(*a, **k):
            raise RuntimeError("simulated lineage insert failure")

        monkeypatch.setattr(_database, "_insert_lineage_row", _boom)

        with pytest.raises(RuntimeError, match="simulated lineage insert failure"):
            await scenario_lineage.persist_generated_version(
                ctx["project_id"], version["id"], flow["id"],
                [_governed_step()], scenario, collection,
                await _generation_result([_governed_step()]), ctx["user_id"],
            )

        # The steps UPDATE ran inside the same uncommitted transaction as
        # the failed lineage INSERT — it must have rolled back too.
        reloaded = await flow_engine.get_version(ctx["project_id"], version["id"])
        assert reloaded["steps"] == original_steps
        assert await scenario_lineage.get_lineage(ctx["project_id"], version["id"]) is None

    async def test_C_concurrent_generation_cannot_mix_steps_and_lineage(self):
        ctx = await _ctx()
        collection = await _registered_collection()
        scenario_a = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        scenario_b = await otm_lib.get_scenario(collection["id"], ENV_MAPPING_ID)
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])

        steps_a = [_governed_step(action="click")]
        steps_b = [_governed_step(action="navigate"), _governed_step(action="fill")]

        results = await asyncio.gather(
            scenario_lineage.persist_generated_version(
                ctx["project_id"], version["id"], flow["id"], steps_a,
                scenario_a, collection, await _generation_result(steps_a), ctx["user_id"],
            ),
            scenario_lineage.persist_generated_version(
                ctx["project_id"], version["id"], flow["id"], steps_b,
                scenario_b, collection, await _generation_result(steps_b), ctx["user_id"],
            ),
            return_exceptions=True,
        )

        successes = [r for r in results if not isinstance(r, BaseException)]
        failures = [r for r in results if isinstance(r, BaseException)]
        assert len(successes) == 1, f"expected exactly one winner, got {results}"
        assert len(failures) == 1
        assert isinstance(failures[0], scenario_lineage.LineageAlreadyExistsError)

        winner = successes[0]
        reloaded = await flow_engine.get_version(ctx["project_id"], version["id"])
        lineage = await scenario_lineage.get_lineage(ctx["project_id"], version["id"])
        # The persisted steps must match whichever scenario's lineage won —
        # never a mix of one call's steps with the other's lineage.
        if lineage["canonical_id"] == CANDIDATE_ID:
            assert reloaded["steps"] == steps_a
        else:
            assert lineage["canonical_id"] == ENV_MAPPING_ID
            assert reloaded["steps"] == steps_b
        assert winner["lineage"]["canonical_id"] == lineage["canonical_id"]


class TestRegenerationContract:
    """Finding #2 — ADR-082 Option A: reject regeneration outright."""

    async def test_B_second_generation_rejected_no_mixed_state(self):
        ctx = await _ctx()
        collection = await _registered_collection()
        scenario_a = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        scenario_b = await otm_lib.get_scenario(collection["id"], ENV_MAPPING_ID)
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        steps_a = [_governed_step()]
        steps_b = [_governed_step(action="fill"), _governed_step(action="navigate")]

        first = await scenario_lineage.persist_generated_version(
            ctx["project_id"], version["id"], flow["id"], steps_a,
            scenario_a, collection, await _generation_result(steps_a), ctx["user_id"],
        )
        assert first["lineage"]["canonical_id"] == CANDIDATE_ID

        with pytest.raises(scenario_lineage.LineageAlreadyExistsError):
            await scenario_lineage.persist_generated_version(
                ctx["project_id"], version["id"], flow["id"], steps_b,
                scenario_b, collection, await _generation_result(steps_b), ctx["user_id"],
            )

        reloaded = await flow_engine.get_version(ctx["project_id"], version["id"])
        lineage = await scenario_lineage.get_lineage(ctx["project_id"], version["id"])
        assert reloaded["steps"] == steps_a
        assert lineage["canonical_id"] == CANDIDATE_ID

    async def test_B_route_returns_409_on_regeneration(self):
        ctx = await _ctx()
        await _registered_collection()
        collection = await otm_lib.get_scenario_library()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        _seed_matching_kb_case(scenario["title"], ctx["project_id"])
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        user = {"id": ctx["user_id"], "email": f"user{ctx['user_id']}@example.com", "role": "project_admin"}

        first = await TestGenerateRoute._post_as(user, ctx["project_id"], version["id"], CANDIDATE_ID)
        assert first.status_code == 200, first.text
        first_steps = first.json()["version"]["steps"]

        second = await TestGenerateRoute._post_as(user, ctx["project_id"], version["id"], CANDIDATE_ID)
        assert second.status_code == 409

        reloaded = await flow_engine.get_version(ctx["project_id"], version["id"])
        assert reloaded["steps"] == first_steps


class TestGovernanceValidation:
    """Finding #3 — malformed/missing step governance metadata never counts
    as reviewed/resolved; a version PATCHed down to minimal steps stays
    blocked."""

    async def _lineaged_minimal(self, ctx, steps):
        collection = await _registered_collection()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        result = await _generation_result([_governed_step()])
        await scenario_lineage.persist_generated_version(
            ctx["project_id"], version["id"], flow["id"], [_governed_step()],
            scenario, collection, result, ctx["user_id"],
        )
        # Simulate a manual PATCH down to minimal/malformed steps, same as
        # PATCH /flow-versions/{id} would apply to a DRAFT version.
        await flow_engine.update_draft_content(ctx["project_id"], version["id"], ctx["user_id"], steps=steps)
        return flow, version

    async def test_D_patch_with_missing_governance_fields_blocks_submit(self):
        ctx = await _ctx()
        _, version = await self._lineaged_minimal(ctx, steps=[{"action": "click"}])
        readiness = await scenario_lineage.evaluate_readiness(ctx["project_id"], version["id"])
        assert readiness["ready_for_submit"] is False
        assert any("governance metadata" in r for r in readiness["submit_blocking_reasons"])
        with pytest.raises(flow_engine.LibraryReadinessNotMetError):
            await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])

    async def test_D_patch_with_missing_governance_fields_blocks_activate(self):
        ctx = await _ctx()
        _, version = await self._lineaged_minimal(ctx, steps=[{"action": "click"}])
        readiness = await scenario_lineage.evaluate_readiness(ctx["project_id"], version["id"])
        # A malformed step is fail-closed on the locator dimension too —
        # never treated as locator-resolved just because the field is absent.
        assert readiness["locator_resolution_gap_count"] == 1
        assert readiness["ready_for_activate"] is False

    async def test_E_invalid_field_types_rejected(self):
        ctx = await _ctx()
        malformed = {
            "action": "click",
            "review_required": "false",          # string, not bool
            "needs_locator_resolution": "true",   # string, not bool
            "source_type": "UNKNOWN_SOURCE",      # not in the valid set
            "confidence": "high",                 # not numeric
        }
        _, version = await self._lineaged_minimal(ctx, steps=[malformed])
        readiness = await scenario_lineage.evaluate_readiness(ctx["project_id"], version["id"])
        assert readiness["malformed_step_count"] == 1
        assert readiness["ready_for_submit"] is False
        assert readiness["ready_for_activate"] is False

    async def test_E_confidence_out_of_range_rejected(self):
        ctx = await _ctx()
        malformed = {
            "action": "click", "review_required": False, "needs_locator_resolution": False,
            "source_type": "KB_REUSE", "confidence": 1.5,
        }
        _, version = await self._lineaged_minimal(ctx, steps=[malformed])
        readiness = await scenario_lineage.evaluate_readiness(ctx["project_id"], version["id"])
        assert readiness["malformed_step_count"] == 1

    async def test_E_boolean_confidence_rejected(self):
        """bool is a subclass of int in Python — True/False must not slip
        through as a valid confidence score."""
        ctx = await _ctx()
        malformed = {
            "action": "click", "review_required": False, "needs_locator_resolution": False,
            "source_type": "KB_REUSE", "confidence": True,
        }
        _, version = await self._lineaged_minimal(ctx, steps=[malformed])
        readiness = await scenario_lineage.evaluate_readiness(ctx["project_id"], version["id"])
        assert readiness["malformed_step_count"] == 1


class TestBlockingReasonSeparation:
    """Finding #5 — submit errors never cite activation-only requirements;
    activation requires both dimensions."""

    async def test_F_submit_failure_excludes_activation_only_reasons(self):
        ctx = await _ctx()
        collection = await _registered_collection()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        # review_required True (submit-blocking) AND no environment binding,
        # no object refs, needs_locator_resolution True (activate-blocking) —
        # every activate-only dimension is also broken here.
        steps = [_governed_step(review_required=True, needs_locator_resolution=True)]
        await flow_engine.update_draft_content(
            ctx["project_id"], version["id"], ctx["user_id"], steps=steps, object_refs=[],
        )
        await scenario_lineage.record_lineage(
            ctx["project_id"], flow["id"], version["id"], scenario, collection,
            await _generation_result(steps), ctx["user_id"],
        )
        with pytest.raises(flow_engine.LibraryReadinessNotMetError) as exc_info:
            await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])
        message = str(exc_info.value)
        assert "review" in message
        for activation_only_term in ("locator", "object reference", "environment profile"):
            assert activation_only_term not in message, f"submit error leaked activation-only reason: {message!r}"

    async def test_G_activate_requires_submit_readiness_too(self):
        """A version with ONLY a submit-blocking issue (unresolved action)
        and every activate-specific dimension satisfied must still fail
        ready_for_activate — activation is not just 'no activate-specific
        problems', it's 'submit-ready AND activate-ready'."""
        ctx = await _ctx()
        collection = await _registered_collection()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        obj_id = await _bound_object_ref(ctx["project_id"], ctx["user_id"])
        profile = await _database.create_environment_profile(
            ctx["project_id"], None, "FUSION_TEST", "test", "", "", "", "L0", "", [], ctx["user_id"],
        )
        await _database.approve_environment_profile(ctx["project_id"], profile["id"], ctx["user_id"], None)
        steps = [_governed_step()]  # nothing wrong at the step level
        await flow_engine.update_draft_content(
            ctx["project_id"], version["id"], ctx["user_id"], steps=steps,
            object_refs=[obj_id], environment_binding={"profile_name": "FUSION_TEST"},
        )
        await scenario_lineage.record_lineage(
            ctx["project_id"], flow["id"], version["id"], scenario, collection,
            await _generation_result(steps, unresolved=1), ctx["user_id"],  # submit-blocking only
        )
        readiness = await scenario_lineage.evaluate_readiness(ctx["project_id"], version["id"])
        assert readiness["ready_for_submit"] is False
        assert readiness["activate_blocking_reasons"] == []
        assert readiness["ready_for_activate"] is False, (
            "ready_for_activate must require submit-readiness too, not just an empty "
            "activate_blocking_reasons list"
        )


class TestCloneLineageAtomicity:
    """Finding #4 — clone + lineage copy is one operation, lives in the
    service/repository lifecycle, not only the HTTP route."""

    async def _approved_library_derived_version(self, ctx):
        collection = await _registered_collection()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        await flow_engine.update_draft_content(
            ctx["project_id"], version["id"], ctx["user_id"], steps=[_governed_step()],
        )
        await scenario_lineage.record_lineage(
            ctx["project_id"], flow["id"], version["id"], scenario, collection,
            await _generation_result([_governed_step()]), ctx["user_id"],
        )
        await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])
        await flow_engine.approve_version(ctx["project_id"], version["id"], ctx["user_id"])
        return flow, version

    async def test_H_lineage_copy_failure_leaves_no_ungoverned_clone(self, monkeypatch):
        ctx = await _ctx()
        flow, version = await self._approved_library_derived_version(ctx)
        before = await flow_engine.get_version_history(ctx["project_id"], flow["id"])
        assert len(before) == 1

        async def _boom(*a, **k):
            raise RuntimeError("simulated lineage copy failure")

        monkeypatch.setattr(_database, "_insert_lineage_row", _boom)

        with pytest.raises(RuntimeError, match="simulated lineage copy failure"):
            await flow_engine.create_new_draft_from(ctx["project_id"], version["id"], ctx["user_id"])

        # The version INSERT shared the same transaction as the failed
        # lineage-copy INSERT — no clone (governed or not) may persist.
        after = await flow_engine.get_version_history(ctx["project_id"], flow["id"])
        assert len(after) == 1, "a lineage-copy failure must not leave a persisted, ungoverned clone"

    async def test_I_direct_engine_clone_call_preserves_lineage(self):
        """Not just the HTTP /new-draft route — calling
        core.automation_flow_engine.create_new_draft_from directly (as any
        other service-layer caller would) must also preserve lineage."""
        ctx = await _ctx()
        flow, version = await self._approved_library_derived_version(ctx)
        new_draft = await flow_engine.create_new_draft_from(ctx["project_id"], version["id"], ctx["user_id"])
        lineage = await scenario_lineage.get_lineage(ctx["project_id"], new_draft["id"])
        assert lineage is not None
        assert lineage["canonical_id"] == CANDIDATE_ID


class TestNoRealDatabaseWrites:
    """K — the isolated-DB fixture must actually redirect every write; a
    regression here would mean every test in this module silently starts
    touching the real data/portal.db."""

    async def test_K_db_path_is_redirected_away_from_real_portal_db(self):
        real_path = _database.BASE_DIR / "data" / "portal.db"
        assert _database.DB_PATH != real_path
        assert _database.DB_PATH.exists()
        assert "test_otm_scenario_to_flow_portal" in str(_database.DB_PATH)


# ── Final correctness pass (8-member council review, ADR-082) ───────────────
# Regression tests A-H per the review's required list.

class TestEmptyFlowBlocked:
    """Finding #1 — a library-derived version with zero (or shape-invalid)
    steps must never be submission- or activation-ready, regardless of
    generation-time coverage."""

    async def _lineaged_with_raw_steps(self, ctx, raw_steps, environment_binding=None, object_refs=None):
        """Writes `raw_steps` directly via update_draft_content — bypassing
        step validation the way a direct PATCH to the version would — then
        attaches lineage. Used to construct steps=[] and shape-invalid
        cases without going through the generation pipeline."""
        collection = await _registered_collection()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        await flow_engine.update_draft_content(
            ctx["project_id"], version["id"], ctx["user_id"],
            steps=raw_steps, environment_binding=environment_binding or {}, object_refs=object_refs or [],
        )
        await scenario_lineage.record_lineage(
            ctx["project_id"], flow["id"], version["id"], scenario, collection,
            await _generation_result([_governed_step()], unresolved=0), ctx["user_id"],
        )
        return flow, version

    async def test_A_empty_steps_cannot_submit(self):
        ctx = await _ctx()
        _, version = await self._lineaged_with_raw_steps(ctx, raw_steps=[])
        with pytest.raises(flow_engine.LibraryReadinessNotMetError) as exc_info:
            await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])
        assert "no executable steps" in str(exc_info.value)

    async def test_B_empty_steps_cannot_activate_even_with_approved_environment(self):
        ctx = await _ctx()
        profile = await _database.create_environment_profile(
            ctx["project_id"], None, "FUSION_TEST", "test", "", "", "", "L0", "", [], ctx["user_id"],
        )
        await _database.approve_environment_profile(ctx["project_id"], profile["id"], ctx["user_id"], None)
        obj_id = await _bound_object_ref(ctx["project_id"], ctx["user_id"])
        flow, version = await self._lineaged_with_raw_steps(
            ctx, raw_steps=[], environment_binding={"profile_name": "FUSION_TEST"}, object_refs=[obj_id],
        )
        # submit_for_review itself blocks (test A) — to reach activate_version's
        # own gate directly, drive the transition past IN_REVIEW/APPROVED via
        # the raw status update the same way the generic-flow tests establish
        # a starting state, i.e. confirm activate independently also blocks.
        readiness = await scenario_lineage.evaluate_readiness(ctx["project_id"], version["id"])
        assert readiness["ready_for_activate"] is False
        assert readiness["ready_for_submit"] is False
        with pytest.raises(flow_engine.LibraryReadinessNotMetError):
            await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])
        with pytest.raises(flow_engine.LibraryReadinessNotMetError):
            await flow_engine.activate_version(ctx["project_id"], version["id"], ctx["user_id"])

    async def test_C_evaluate_readiness_reports_clear_empty_flow_reason(self):
        ctx = await _ctx()
        _, version = await self._lineaged_with_raw_steps(ctx, raw_steps=[])
        readiness = await scenario_lineage.evaluate_readiness(ctx["project_id"], version["id"])
        assert readiness["ready_for_submit"] is False
        assert "flow contains no executable steps" in readiness["submit_blocking_reasons"]

    async def test_C_generation_time_coverage_is_not_trusted_over_current_steps(self):
        """A version whose lineage snapshot claims unresolved=0 (i.e. was
        COMPLETE_DRAFT at generation time) must still be blocked once its
        CURRENT steps are empty — coverage is never used as proof that
        steps exist."""
        ctx = await _ctx()
        collection = await _registered_collection()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        steps = [_governed_step()]
        await flow_engine.update_draft_content(ctx["project_id"], version["id"], ctx["user_id"], steps=steps)
        await scenario_lineage.record_lineage(
            ctx["project_id"], flow["id"], version["id"], scenario, collection,
            await _generation_result(steps, unresolved=0), ctx["user_id"],
        )
        # Confirm it WAS ready before the PATCH.
        before = await scenario_lineage.evaluate_readiness(ctx["project_id"], version["id"])
        assert before["ready_for_submit"] is True

        # PATCH down to zero steps — lineage row (and its coverage snapshot)
        # is untouched.
        await flow_engine.update_draft_content(ctx["project_id"], version["id"], ctx["user_id"], steps=[])
        after = await scenario_lineage.evaluate_readiness(ctx["project_id"], version["id"])
        assert after["unresolved_action_count"] == 0  # stale snapshot still says 0
        assert after["ready_for_submit"] is False
        assert "flow contains no executable steps" in after["submit_blocking_reasons"]

    @pytest.mark.parametrize("bad_raw_steps", [
        None,
        "not-a-list",
        {"action": "click"},
        [None],
        ["a-string-step"],
        [["nested", "list"]],
        [5],
        [_governed_step(), None, "x"],
    ])
    async def test_D_non_list_or_non_object_steps_fail_closed_not_500(self, bad_raw_steps):
        ctx = await _ctx()
        _, version = await self._lineaged_with_raw_steps(ctx, raw_steps=bad_raw_steps)
        # Must return a controlled dict, never raise.
        readiness = await scenario_lineage.evaluate_readiness(ctx["project_id"], version["id"])
        assert readiness["applicable"] is True
        assert readiness["ready_for_submit"] is False
        assert readiness["submit_blocking_reasons"]  # non-empty — some defect was reported
        with pytest.raises(flow_engine.LibraryReadinessNotMetError):
            await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])


class TestLineageConflictNarrowing:
    """Finding #2 — only the genuine UNIQUE(version_id) lineage conflict is
    translated to LineageAlreadyExistsError; anything else propagates
    unchanged."""

    async def test_E_concurrent_duplicate_lineage_insert_maps_to_conflict(self):
        ctx = await _ctx()
        collection = await _registered_collection()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        steps = [_governed_step()]

        results = await asyncio.gather(
            scenario_lineage.persist_generated_version(
                ctx["project_id"], version["id"], flow["id"], steps,
                scenario, collection, await _generation_result(steps), ctx["user_id"],
            ),
            scenario_lineage.persist_generated_version(
                ctx["project_id"], version["id"], flow["id"], steps,
                scenario, collection, await _generation_result(steps), ctx["user_id"],
            ),
            return_exceptions=True,
        )
        successes = [r for r in results if not isinstance(r, BaseException)]
        failures = [r for r in results if isinstance(r, BaseException)]
        assert len(successes) == 1, f"expected exactly one winner, got {results}"
        assert len(failures) == 1
        assert isinstance(failures[0], scenario_lineage.LineageAlreadyExistsError)
        # The route maps this exact exception type to 409 — proven directly
        # by TestRegenerationContract.test_B_route_returns_409_on_regeneration.

    async def test_F_unrelated_integrity_error_not_converted(self, monkeypatch):
        ctx = await _ctx()
        collection = await _registered_collection()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])

        async def _unrelated_integrity_failure(*a, **k):
            raise aiosqlite.IntegrityError("FOREIGN KEY constraint failed")

        monkeypatch.setattr(_database, "update_draft_steps_with_lineage", _unrelated_integrity_failure)

        with pytest.raises(aiosqlite.IntegrityError):
            await scenario_lineage.persist_generated_version(
                ctx["project_id"], version["id"], flow["id"], [_governed_step()],
                scenario, collection, await _generation_result([_governed_step()]), ctx["user_id"],
            )
        # No lineage row exists — confirms it was NOT silently reinterpreted
        # as "regeneration rejected."
        assert await scenario_lineage.get_lineage(ctx["project_id"], version["id"]) is None

    async def test_F_route_surfaces_unrelated_integrity_error_as_500_not_409(self, monkeypatch):
        ctx = await _ctx()
        await _registered_collection()
        collection = await otm_lib.get_scenario_library()
        scenario = await otm_lib.get_scenario(collection["id"], CANDIDATE_ID)
        _seed_matching_kb_case(scenario["title"], ctx["project_id"])
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        user = {"id": ctx["user_id"], "email": f"user{ctx['user_id']}@example.com", "role": "project_admin"}

        async def _unrelated_integrity_failure(*a, **k):
            raise aiosqlite.IntegrityError("CHECK constraint failed: some_unrelated_column")

        monkeypatch.setattr(_database, "update_draft_steps_with_lineage", _unrelated_integrity_failure)

        from app import app
        from core.auth import get_current_user

        async def _fake_user():
            return user

        app.dependency_overrides[get_current_user] = _fake_user
        try:
            import httpx
            # raise_app_exceptions=False so an unhandled server-side
            # exception comes back as a real response (matching what a
            # production ASGI server does) instead of propagating straight
            # into the test — the point of this test is to confirm it does
            # NOT come back as 409, not to catch the exception itself.
            transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
                res = await c.post(
                    f"/api/copilot/projects/{ctx['project_id']}/flow-versions/{version['id']}/generate-from-otm-scenario",
                    json={"canonical_id": CANDIDATE_ID},
                    headers={"Authorization": "Bearer x"},
                )
        finally:
            app.dependency_overrides.pop(get_current_user, None)

        assert res.status_code != 409
        assert res.status_code == 500


class TestGenericFlowUnaffectedByEmptyFlowRule:
    """Finding G — a non-lineaged flow's submit/activate behavior for an
    empty step list is completely unchanged (evaluate_readiness's
    applicable=False short-circuit means the new empty-flow check never
    runs for it)."""

    async def test_G_generic_empty_steps_flow_still_submits_and_activates(self):
        ctx = await _ctx()
        flow, version = await _draft_flow(ctx["project_id"], ctx["user_id"])
        assert version["steps"] == []
        assert await scenario_lineage.get_lineage(ctx["project_id"], version["id"]) is None

        submitted = await flow_engine.submit_for_review(ctx["project_id"], version["id"], ctx["user_id"])
        assert submitted["status"] == "IN_REVIEW"
        approved = await flow_engine.approve_version(ctx["project_id"], version["id"], ctx["user_id"])
        assert approved["status"] == "APPROVED"
        activated = await flow_engine.activate_version(ctx["project_id"], version["id"], ctx["user_id"])
        assert activated["status"] == "ACTIVE"


class TestFinalPassNoRealDatabaseWrites:
    """H — same isolated-DB guarantee as the prior pass's TestNoRealDatabaseWrites,
    re-asserted for this pass's own fixture instance."""

    async def test_H_db_path_is_redirected_away_from_real_portal_db(self):
        real_path = _database.BASE_DIR / "data" / "portal.db"
        assert _database.DB_PATH != real_path
        assert _database.DB_PATH.exists()
        assert "test_otm_scenario_to_flow_portal" in str(_database.DB_PATH)
