"""
Wave 3 Packet 1G follow-up review, requirement #4 — execution-evidence
honesty. core.database._derive_execution_evidence() is fail-closed: a run
must be genuinely terminal, genuinely PASSED, with a stored trace AND a
verified per-step artifact before it counts as REAL_EXECUTION_EVIDENCE. A
completed-but-failed real run is its own distinct state
(REAL_EXECUTION_FAILURE), never blended into either "evidence" or a bare
"attempt". Isolated temp-DB pattern throughout.
"""
import time
import uuid

import pytest

import core.database as _database
import core.settings as _settings
from core.database import (
    init_db, create_user_with_role, create_project, create_execution_run,
    set_run_suite_run_id, complete_execution_run, create_execution_step,
    create_automation_suite, create_executable_test_definition, get_automation_suites,
    set_suite_last_run, create_environment_profile, approve_environment_profile,
)

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_execution_evidence_derivation.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await init_db()
    yield


async def _make_user_and_project():
    user = await create_user_with_role(
        f"evidence-{uuid.uuid4().hex[:8]}@example.com", "evidence", "not-a-real-hash", role="project_admin",
    )
    project = await create_project(user["id"], "Evidence Derivation Project", "Acme", ["Payroll"])
    return user, project


async def _suite_with_one_run(project_id: int, user_id: int, adapter: str) -> tuple:
    """Creates a 1-member suite and one execution_runs row tagged with a
    fresh suite_run_id, returning (suite, run_id, suite_run_id). The run is
    left RUNNING (not completed) unless the caller completes it."""
    defn = await create_executable_test_definition(
        project_id=project_id, tc_entity_id=f"tc_{uuid.uuid4().hex[:8]}", job_id="seed-job",
        tc_id="TC-EVID-1", steps=[{"action": "click"}], environment_binding="FUSION_TEST",
        approved_by=user_id,
    )
    suite = await create_automation_suite(
        project_id=project_id, name=f"Suite {uuid.uuid4().hex[:6]}", description="",
        scope_label="test", test_definition_ids=[defn["id"]],
    )
    run_id = f"run_{uuid.uuid4().hex[:10]}"
    suite_run_id = f"suiterun_{uuid.uuid4().hex[:10]}"
    await create_execution_run(
        run_id=run_id, project_id=project_id, tc_entity_id=defn["tc_entity_id"], job_id="seed-job",
        tc_id="TC-EVID-1", environment="FUSION_TEST", oracle_release="26C", adapter=adapter,
        triggered_by=user_id,
    )
    await set_run_suite_run_id(run_id, suite_run_id)
    await set_suite_last_run(suite["id"], suite_run_id)
    return suite, run_id, suite_run_id


async def _approved_environment(
    project_id: int, user_id: int, name: str = "FUSION_TEST",
    allowed_adapter: str = "playwright_fusion_v1", is_active: bool = True,
    approved: bool = True, expires_at=None,
) -> dict:
    """Third follow-up review item #2 fixture — an environment_profiles row
    matching execution_runs.environment (same lookup
    get_environment_profile_by_name performs). `approved=False` leaves
    approval_owner_id unset (created but never approved — distinct from
    is_active); `is_active=False` deactivates it outright."""
    profile = await create_environment_profile(
        project_id=project_id, organization_id=None, name=name, environment_type="test",
        oracle_base_url="https://fusion.example.test", oracle_release="26C", credential_ref="cred_ref_1",
        capability_level="L3", allowed_adapter=allowed_adapter, allowed_action_classes=[],
        created_by=user_id,
    )
    if not is_active:
        from core.database import set_environment_profile_active
        await set_environment_profile_active(project_id, profile["id"], False, user_id)
    if approved:
        await approve_environment_profile(project_id, profile["id"], user_id, expires_at)
    return profile


async def _passed_run_with_verified_artifact(run_id: str) -> None:
    """Common setup for the positive-path tests below — a completed, PASSED
    run with a step artifact and a verified evidence_metadata row, i.e.
    everything the ORIGINAL (pre-item-2) bar required. Callers layer the
    environment-approval fixture on top to reach REAL_EXECUTION_EVIDENCE."""
    now = time.time()
    await create_execution_step(run_id, 1, "click", "Submit button", "PASSED", now, now,
                                 screenshot_path="outputs/evidence/step1.png")
    await complete_execution_run(run_id, "PASSED", trace_path="outputs/evidence/trace.json")


class TestExecutionEvidenceDerivation:

    async def test_not_yet_run(self):
        user, project = await _make_user_and_project()
        defn = await create_executable_test_definition(
            project_id=project["id"], tc_entity_id="tc_no_run", job_id="seed-job", tc_id="TC-NONE",
            steps=[{"action": "click"}], environment_binding="FUSION_TEST", approved_by=user["id"],
        )
        suite = await create_automation_suite(
            project_id=project["id"], name="Never Run Suite", description="",
            scope_label="test", test_definition_ids=[defn["id"]],
        )
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "NOT_YET_RUN"

    async def test_mock_simulation(self):
        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "mock_v1")
        await complete_execution_run(run_id, "PASSED", trace_path="outputs/evidence/x.json")
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "MOCK_SIMULATION"

    async def test_unknown_adapter(self):
        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "some_future_adapter_v2")
        await complete_execution_run(run_id, "PASSED", trace_path="x")
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "UNKNOWN_ADAPTER_NOT_EVIDENCE"

    async def test_real_adapter_still_running_is_attempt_not_evidence(self):
        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "playwright_fusion_v1")
        # Never completed — RUNNING/completed_at NULL.
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "REAL_EXECUTION_ATTEMPT"

    async def test_real_adapter_terminal_failed_is_distinct_failure_state(self):
        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "playwright_fusion_v1")
        await complete_execution_run(run_id, "FAILED", trace_path="outputs/evidence/trace.json")
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "REAL_EXECUTION_FAILURE"
        assert row["execution_evidence"] != "REAL_EXECUTION_EVIDENCE"

    async def test_real_adapter_terminal_error_is_failure_state(self):
        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "playwright_fusion_v1")
        await complete_execution_run(run_id, "ERROR", trace_path="x")
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "REAL_EXECUTION_FAILURE"

    async def test_real_adapter_terminal_aborted_is_failure_state(self):
        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "playwright_fusion_v1")
        await complete_execution_run(run_id, "ABORTED", trace_path="x")
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "REAL_EXECUTION_FAILURE"

    async def test_real_adapter_passed_but_no_trace_path_is_attempt(self):
        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "playwright_fusion_v1")
        await complete_execution_run(run_id, "PASSED", trace_path="")
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "REAL_EXECUTION_ATTEMPT"

    async def test_real_adapter_passed_with_trace_but_no_step_artifact_is_attempt(self):
        """The tightened bar (follow-up review item #4): a completed, PASSED
        run with a trace_path is STILL not REAL_EXECUTION_EVIDENCE unless a
        verified per-step artifact (execution_steps.screenshot_path) also
        exists — a run-level trace path alone was the pre-hardening bar."""
        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "playwright_fusion_v1")
        now = time.time()
        await create_execution_step(run_id, 1, "click", "Submit button", "PASSED", now, now, screenshot_path="")
        await complete_execution_run(run_id, "PASSED", trace_path="outputs/evidence/trace.json")
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "REAL_EXECUTION_ATTEMPT"

    async def test_real_adapter_passed_with_trace_and_step_artifact_but_service_disabled_is_attempt(self, monkeypatch):
        """Second follow-up review requirement #3 — a non-blank trace_path/
        screenshot_path is only a database reference, never proof the
        artifact exists or is governed evidence. With the evidence-metadata
        service disabled (the default), NO verifiable record can exist for
        ANY run — this must never reach REAL_EXECUTION_EVIDENCE regardless
        of how complete the column data looks."""
        monkeypatch.setattr(_settings.settings, "enable_evidence_metadata_service", False)
        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "playwright_fusion_v1")
        now = time.time()
        await create_execution_step(run_id, 1, "click", "Submit button", "PASSED", now, now,
                                     screenshot_path="outputs/evidence/step1.png")
        await complete_execution_run(run_id, "PASSED", trace_path="outputs/evidence/trace.json")
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "REAL_EXECUTION_ATTEMPT"

    async def test_real_adapter_passed_with_no_evidence_metadata_row_is_attempt(self, monkeypatch):
        """Service enabled, but no evidence_metadata row exists for the run
        at all (e.g. the write failed, or hasn't happened yet) — must not
        be treated as evidence."""
        monkeypatch.setattr(_settings.settings, "enable_evidence_metadata_service", True)

        async def _empty_evidence(run_id, project_id):
            return []
        monkeypatch.setattr("core.evidence_service.get_evidence_for_run", _empty_evidence)

        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "playwright_fusion_v1")
        now = time.time()
        await create_execution_step(run_id, 1, "click", "Submit button", "PASSED", now, now,
                                     screenshot_path="outputs/evidence/step1.png")
        await complete_execution_run(run_id, "PASSED", trace_path="outputs/evidence/trace.json")
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "REAL_EXECUTION_ATTEMPT"

    async def test_real_adapter_passed_with_evidence_row_but_verification_fails_is_attempt(self, monkeypatch):
        """An evidence_metadata row exists, but verify_evidence() reports
        the artifact is missing/corrupted/hash-mismatched — must not be
        treated as evidence, even though a row is present."""
        monkeypatch.setattr(_settings.settings, "enable_evidence_metadata_service", True)

        async def _one_unverifiable_row(run_id, project_id):
            return [{"evidence_id": "ev_bad_1"}]
        async def _always_fails(evidence_id):
            return False
        monkeypatch.setattr("core.evidence_service.get_evidence_for_run", _one_unverifiable_row)
        monkeypatch.setattr("core.evidence_service.verify_evidence", _always_fails)

        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "playwright_fusion_v1")
        now = time.time()
        await create_execution_step(run_id, 1, "click", "Submit button", "PASSED", now, now,
                                     screenshot_path="outputs/evidence/step1.png")
        await complete_execution_run(run_id, "PASSED", trace_path="outputs/evidence/trace.json")
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "REAL_EXECUTION_ATTEMPT"

    async def test_real_adapter_passed_with_verified_evidence_is_confirmed_evidence(self, monkeypatch):
        """The genuinely reachable case: service enabled, a row exists,
        verify_evidence() confirms the artifact, AND the run's environment
        resolves to an active, approved, unexpired profile permitting
        playwright_fusion_v1 — only then is REAL_EXECUTION_EVIDENCE
        returned (third follow-up review item #2 added the environment
        requirement on top of the pre-existing artifact-verification bar)."""
        monkeypatch.setattr(_settings.settings, "enable_evidence_metadata_service", True)

        async def _one_verifiable_row(run_id, project_id):
            return [{"evidence_id": "ev_good_1"}]
        async def _always_verifies(evidence_id):
            return True
        monkeypatch.setattr("core.evidence_service.get_evidence_for_run", _one_verifiable_row)
        monkeypatch.setattr("core.evidence_service.verify_evidence", _always_verifies)

        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "playwright_fusion_v1")
        await _approved_environment(project["id"], user["id"])
        await _passed_run_with_verified_artifact(run_id)
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "REAL_EXECUTION_EVIDENCE"


class TestExecutionEvidenceEnvironmentApproval:
    """Third follow-up review item #2 — a hash-verified artifact alone does
    not prove the run used an approved environment/profile. Every test here
    starts from the SAME baseline that would have reached
    REAL_EXECUTION_EVIDENCE before this item (verified artifact, service
    enabled) and varies only the environment_profiles state, proving each
    failure mode independently falls back to REAL_EXECUTION_ATTEMPT rather
    than silently passing."""

    @staticmethod
    def _wire_verified_evidence(monkeypatch):
        monkeypatch.setattr(_settings.settings, "enable_evidence_metadata_service", True)
        async def _one_verifiable_row(run_id, project_id):
            return [{"evidence_id": "ev_good_1"}]
        async def _always_verifies(evidence_id):
            return True
        monkeypatch.setattr("core.evidence_service.get_evidence_for_run", _one_verifiable_row)
        monkeypatch.setattr("core.evidence_service.verify_evidence", _always_verifies)

    async def test_approved_active_environment_reaches_evidence(self, monkeypatch):
        self._wire_verified_evidence(monkeypatch)
        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "playwright_fusion_v1")
        await _approved_environment(project["id"], user["id"])
        await _passed_run_with_verified_artifact(run_id)
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "REAL_EXECUTION_EVIDENCE"

    async def test_unapproved_environment_falls_back_to_attempt(self, monkeypatch):
        """Created and left is_active=1, but never approved
        (approval_owner_id unset) — must not be treated as approved just
        because it is active."""
        self._wire_verified_evidence(monkeypatch)
        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "playwright_fusion_v1")
        await _approved_environment(project["id"], user["id"], approved=False)
        await _passed_run_with_verified_artifact(run_id)
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "REAL_EXECUTION_ATTEMPT"

    async def test_inactive_environment_falls_back_to_attempt(self, monkeypatch):
        self._wire_verified_evidence(monkeypatch)
        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "playwright_fusion_v1")
        await _approved_environment(project["id"], user["id"], is_active=False)
        await _passed_run_with_verified_artifact(run_id)
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "REAL_EXECUTION_ATTEMPT"

    async def test_expired_approval_falls_back_to_attempt(self, monkeypatch):
        self._wire_verified_evidence(monkeypatch)
        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "playwright_fusion_v1")
        await _approved_environment(project["id"], user["id"], expires_at=time.time() - 3600)
        await _passed_run_with_verified_artifact(run_id)
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "REAL_EXECUTION_ATTEMPT"

    async def test_wrong_allowed_adapter_falls_back_to_attempt(self, monkeypatch):
        """The profile is active/approved/unexpired, but its
        allowed_adapter names a different adapter than the one this run
        actually used — must not be read as approval for this run."""
        self._wire_verified_evidence(monkeypatch)
        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "playwright_fusion_v1")
        await _approved_environment(project["id"], user["id"], allowed_adapter="mock_v1")
        await _passed_run_with_verified_artifact(run_id)
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "REAL_EXECUTION_ATTEMPT"

    async def test_missing_environment_mapping_falls_back_to_attempt(self, monkeypatch):
        """No environment_profiles row exists at all for this run's
        environment name — the most basic missing-mapping case."""
        self._wire_verified_evidence(monkeypatch)
        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "playwright_fusion_v1")
        # No _approved_environment() call at all.
        await _passed_run_with_verified_artifact(run_id)
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "REAL_EXECUTION_ATTEMPT"

    async def test_verified_artifact_with_unapproved_environment_is_still_attempt(self, monkeypatch):
        """Explicit end-to-end proof of the review's own framing: an
        independently hash-verified artifact (the pre-item-2 bar, fully
        satisfied here) combined with an unapproved environment must still
        report REAL_EXECUTION_ATTEMPT, never REAL_EXECUTION_EVIDENCE —
        artifact integrity alone is not release-validation evidence."""
        self._wire_verified_evidence(monkeypatch)
        user, project = await _make_user_and_project()
        suite, run_id, _ = await _suite_with_one_run(project["id"], user["id"], "playwright_fusion_v1")
        await _approved_environment(project["id"], user["id"], approved=False)
        await _passed_run_with_verified_artifact(run_id)
        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        # The artifact itself IS verified (same mocked service as the
        # positive-path test) — only the environment approval is missing.
        assert row["execution_evidence"] == "REAL_EXECUTION_ATTEMPT"
        assert row["execution_evidence"] != "REAL_EXECUTION_EVIDENCE"

    async def test_mixed_adapters_across_runs_is_unknown_not_evidence(self):
        """Multiple runs can share one suite_run_id (a suite with several
        members) — if even one used a different adapter than the rest,
        the whole suite-run must fail closed, never average/pick one."""
        user, project = await _make_user_and_project()
        suite, run_id_1, suite_run_id = await _suite_with_one_run(project["id"], user["id"], "playwright_fusion_v1")
        await complete_execution_run(run_id_1, "PASSED", trace_path="x")

        defn2 = await create_executable_test_definition(
            project_id=project["id"], tc_entity_id="tc_second", job_id="seed-job", tc_id="TC-EVID-2",
            steps=[{"action": "click"}], environment_binding="FUSION_TEST", approved_by=user["id"],
        )
        run_id_2 = f"run_{uuid.uuid4().hex[:10]}"
        await create_execution_run(
            run_id=run_id_2, project_id=project["id"], tc_entity_id=defn2["tc_entity_id"], job_id="seed-job",
            tc_id="TC-EVID-2", environment="FUSION_TEST", oracle_release="26C", adapter="mock_v1",
            triggered_by=user["id"],
        )
        await set_run_suite_run_id(run_id_2, suite_run_id)
        await complete_execution_run(run_id_2, "PASSED", trace_path="x")

        suites = await get_automation_suites(project["id"])
        row = next(s for s in suites if s["id"] == suite["id"])
        assert row["execution_evidence"] == "UNKNOWN_ADAPTER_NOT_EVIDENCE"
