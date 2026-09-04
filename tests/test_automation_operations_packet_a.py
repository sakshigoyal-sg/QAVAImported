"""
Packet UX-1 Part 2, Packet A — Automation Operations backend queries.
Covers core.database.get_suite_failure_triage / get_suite_evidence_distribution /
get_suite_pass_rate_trend, added to power the Automation Operations rebuild
without any new fabricated/authored data — every number here must trace back
to a real execution_runs row. Isolated temp-DB pattern, matching
tests/test_execution_evidence_derivation.py.
"""
import time
import uuid

import pytest

import core.database as _database
import core.settings as _settings
from core.database import (
    init_db, create_user_with_role, create_project, create_execution_run,
    set_run_suite_run_id, set_run_suite_id, complete_execution_run, create_execution_step,
    create_automation_suite, create_executable_test_definition, set_suite_last_run,
    get_suite_failure_triage, get_suite_evidence_distribution, get_suite_pass_rate_trend,
)

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_automation_operations_packet_a.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    await init_db()
    yield


async def _make_user_and_project():
    user = await create_user_with_role(
        f"automation-ops-{uuid.uuid4().hex[:8]}@example.com", "automation-ops", "not-a-real-hash",
        role="project_admin",
    )
    project = await create_project(user["id"], "Automation Ops Packet A Project", "Acme", ["Payroll"])
    return user, project


async def _new_suite(project_id: int, user_id: int, n_members: int = 1) -> dict:
    defn_ids = []
    for i in range(n_members):
        defn = await create_executable_test_definition(
            project_id=project_id, tc_entity_id=f"tc_{uuid.uuid4().hex[:8]}", job_id="seed-job",
            tc_id=f"TC-OPS-{i}", steps=[{"action": "click"}], environment_binding="FUSION_TEST",
            approved_by=user_id,
        )
        defn_ids.append(defn["id"])
    return await create_automation_suite(
        project_id=project_id, name=f"Suite {uuid.uuid4().hex[:6]}", description="",
        scope_label="test", test_definition_ids=defn_ids,
    )


class TestSuiteFailureTriage:

    async def test_no_run_yet_returns_empty_honest_state(self):
        user, project = await _make_user_and_project()
        suite = await _new_suite(project["id"], user["id"])
        result = await get_suite_failure_triage(project["id"], suite["id"])
        assert result == {"suite_run_id": None, "groups": []}

    async def test_groups_failures_by_real_classification_bucket(self):
        user, project = await _make_user_and_project()
        suite = await _new_suite(project["id"], user["id"], n_members=3)
        suite_run_id = f"suiterun_{uuid.uuid4().hex[:10]}"

        # One AUTOMATION_LOCATOR failure ("Mapping issue"), one CONFIGURATION
        # failure ("Environment mismatch"), one EXPECTED_BEHAVIOR_CHANGED
        # failure ("Real failure") — each a distinct bucket.
        specs = [
            ("run_a", "AUTOMATION_LOCATOR", "FAILED"),
            ("run_b", "CONFIGURATION", "ERROR"),
            ("run_c", "EXPECTED_BEHAVIOR_CHANGED", "FAILED"),
        ]
        for run_id, classification, status in specs:
            run_id = f"{run_id}_{uuid.uuid4().hex[:6]}"
            await create_execution_run(
                run_id=run_id, project_id=project["id"], tc_entity_id=f"tc_{run_id}", job_id="seed-job",
                tc_id=run_id, environment="FUSION_TEST", oracle_release="26C", adapter="playwright_fusion_v1",
                triggered_by=user["id"],
            )
            await set_run_suite_run_id(run_id, suite_run_id)
            await complete_execution_run(run_id, status, trace_path="x", failure_classification=classification)
        await set_suite_last_run(suite["id"], suite_run_id)

        result = await get_suite_failure_triage(project["id"], suite["id"])
        assert result["suite_run_id"] == suite_run_id
        causes = {g["cause"]: g["count"] for g in result["groups"]}
        assert causes == {"Mapping issue": 1, "Environment mismatch": 1, "Real failure": 1}

    async def test_unrecognized_classification_falls_to_needs_review(self):
        user, project = await _make_user_and_project()
        suite = await _new_suite(project["id"], user["id"])
        suite_run_id = f"suiterun_{uuid.uuid4().hex[:10]}"
        run_id = f"run_{uuid.uuid4().hex[:10]}"
        await create_execution_run(
            run_id=run_id, project_id=project["id"], tc_entity_id="tc_unk", job_id="seed-job",
            tc_id="TC-UNK", environment="FUSION_TEST", oracle_release="26C", adapter="playwright_fusion_v1",
            triggered_by=user["id"],
        )
        await set_run_suite_run_id(run_id, suite_run_id)
        await complete_execution_run(run_id, "FAILED", trace_path="x", failure_classification="UNKNOWN")
        await set_suite_last_run(suite["id"], suite_run_id)

        result = await get_suite_failure_triage(project["id"], suite["id"])
        assert result["groups"] == [{"cause": "Needs review", "count": 1,
                                      "runs": result["groups"][0]["runs"]}]


class TestSuiteEvidenceDistribution:

    async def test_no_run_yet_returns_empty_honest_state(self):
        user, project = await _make_user_and_project()
        suite = await _new_suite(project["id"], user["id"])
        result = await get_suite_evidence_distribution(project["id"], suite["id"])
        assert result == {"suite_run_id": None, "total": 0, "distribution": {}}

    async def test_classifies_each_member_run_individually_not_as_one_batch_verdict(self):
        """The key behavior this exists for: a mock run and a real run sharing
        one suite_run_id must NOT collapse into one UNKNOWN_ADAPTER_NOT_EVIDENCE
        verdict (as the batch-level _derive_execution_evidence would) — each
        member's own state must be counted separately."""
        user, project = await _make_user_and_project()
        suite = await _new_suite(project["id"], user["id"], n_members=2)
        suite_run_id = f"suiterun_{uuid.uuid4().hex[:10]}"

        mock_run = f"run_mock_{uuid.uuid4().hex[:6]}"
        await create_execution_run(
            run_id=mock_run, project_id=project["id"], tc_entity_id="tc_mock", job_id="seed-job",
            tc_id="TC-MOCK", environment="FUSION_TEST", oracle_release="26C", adapter="mock_v1",
            triggered_by=user["id"],
        )
        await set_run_suite_run_id(mock_run, suite_run_id)
        await complete_execution_run(mock_run, "PASSED", trace_path="x")

        real_run = f"run_real_{uuid.uuid4().hex[:6]}"
        await create_execution_run(
            run_id=real_run, project_id=project["id"], tc_entity_id="tc_real", job_id="seed-job",
            tc_id="TC-REAL", environment="FUSION_TEST", oracle_release="26C", adapter="playwright_fusion_v1",
            triggered_by=user["id"],
        )
        await set_run_suite_run_id(real_run, suite_run_id)
        # Real adapter, terminal, PASSED, but no trace_path -> REAL_EXECUTION_ATTEMPT.
        await complete_execution_run(real_run, "PASSED", trace_path="")

        await set_suite_last_run(suite["id"], suite_run_id)

        result = await get_suite_evidence_distribution(project["id"], suite["id"])
        assert result["suite_run_id"] == suite_run_id
        assert result["total"] == 2
        assert result["distribution"] == {"MOCK_SIMULATION": 1, "REAL_EXECUTION_ATTEMPT": 1}


class TestSuitePassRateTrend:

    async def test_no_history_is_honestly_insufficient(self):
        user, project = await _make_user_and_project()
        suite = await _new_suite(project["id"], user["id"])
        result = await get_suite_pass_rate_trend(project["id"], suite["id"])
        assert result == {"points": [], "has_sufficient_history": False}

    async def test_runs_without_suite_id_tag_are_invisible_to_trend(self):
        """Pre-migration runs (suite_run_id set, but suite_id NULL) must not
        silently appear in the trend — only runs tagged via set_run_suite_id
        going forward are visible."""
        user, project = await _make_user_and_project()
        suite = await _new_suite(project["id"], user["id"])
        suite_run_id = f"suiterun_{uuid.uuid4().hex[:10]}"
        run_id = f"run_{uuid.uuid4().hex[:10]}"
        await create_execution_run(
            run_id=run_id, project_id=project["id"], tc_entity_id="tc_untagged", job_id="seed-job",
            tc_id="TC-UNTAGGED", environment="FUSION_TEST", oracle_release="26C", adapter="playwright_fusion_v1",
            triggered_by=user["id"],
        )
        await set_run_suite_run_id(run_id, suite_run_id)
        # Deliberately NOT calling set_run_suite_id.
        await complete_execution_run(run_id, "PASSED", trace_path="x")

        result = await get_suite_pass_rate_trend(project["id"], suite["id"])
        assert result == {"points": [], "has_sufficient_history": False}

    async def test_two_tagged_runs_produce_an_ordered_trend_with_pass_rates(self):
        user, project = await _make_user_and_project()
        suite = await _new_suite(project["id"], user["id"], n_members=2)

        async def _tagged_run(status: str, ts_offset: float):
            run_id = f"run_{uuid.uuid4().hex[:10]}"
            suite_run_id = f"suiterun_{uuid.uuid4().hex[:10]}"
            await create_execution_run(
                run_id=run_id, project_id=project["id"], tc_entity_id=f"tc_{run_id}", job_id="seed-job",
                tc_id=run_id, environment="FUSION_TEST", oracle_release="26C", adapter="playwright_fusion_v1",
                triggered_by=user["id"],
            )
            await set_run_suite_run_id(run_id, suite_run_id)
            await set_run_suite_id(run_id, suite["id"])
            await complete_execution_run(run_id, status, trace_path="x")
            return suite_run_id

        older_suite_run = await _tagged_run("FAILED", 0)
        time.sleep(0.01)
        newer_suite_run = await _tagged_run("PASSED", 1)

        result = await get_suite_pass_rate_trend(project["id"], suite["id"])
        assert result["has_sufficient_history"] is True
        assert [p["suite_run_id"] for p in result["points"]] == [older_suite_run, newer_suite_run]
        assert result["points"][0]["pass_rate"] == 0.0
        assert result["points"][1]["pass_rate"] == 1.0

    async def test_trend_is_scoped_to_the_requesting_suite_only(self):
        user, project = await _make_user_and_project()
        suite_a = await _new_suite(project["id"], user["id"])
        suite_b = await _new_suite(project["id"], user["id"])

        run_id = f"run_{uuid.uuid4().hex[:10]}"
        suite_run_id = f"suiterun_{uuid.uuid4().hex[:10]}"
        await create_execution_run(
            run_id=run_id, project_id=project["id"], tc_entity_id="tc_a", job_id="seed-job",
            tc_id="TC-A", environment="FUSION_TEST", oracle_release="26C", adapter="playwright_fusion_v1",
            triggered_by=user["id"],
        )
        await set_run_suite_run_id(run_id, suite_run_id)
        await set_run_suite_id(run_id, suite_a["id"])
        await complete_execution_run(run_id, "PASSED", trace_path="x")

        result_b = await get_suite_pass_rate_trend(project["id"], suite_b["id"])
        assert result_b == {"points": [], "has_sufficient_history": False}
