"""
Packet 1E — scope-provenance capture (Impact Analysis Detail page).

Tests A-G per the plan's test list:
  A. Manual modules recorded separately.
  B. Workbook modules recorded separately.
  C. Both remain separate despite the active_modules union.
  D. No-scope provenance is empty.
  E. No API key/workbook content/temp path is persisted.
  F. /impact/analyze and /enterprise/impact behave consistently.
  G. Nested safe provenance survives the job/output path (persisted JSON +
     the new durable /api/jobs/{job_id}/summary route) as intended.

Isolated temp-DB pattern throughout (monkeypatches core.database.DB_PATH) —
never touches the real data/portal.db. The AI pipeline itself
(create_ai_client/analyze_release_impact) and the Excel/Word builders are
stubbed for the route-level tests (F, G) so these run fast and offline;
build_impact_json is left real since that's exactly the persistence path
being verified.
"""
import json
import os
import uuid

import httpx
import pytest

import app as _app
import core.database as _database
import core.settings as _settings
from core.database import create_user_with_role, init_db

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    db_path = tmp_path / "test_impact_scope_provenance_portal.db"
    monkeypatch.setattr(_database, "DB_PATH", db_path)
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    output_dir = tmp_path / "outputs"
    output_dir.mkdir()
    monkeypatch.setattr(_app, "OUTPUT_DIR", output_dir)
    # run_impact_job auto-saves a KB entry and links the job into the project's
    # presentation config — redirect both so a test run leaves the repo's tracked
    # knowledge_base/ and data/project_presentation/ untouched.
    import core.knowledge_base as _kb_module
    import core.project_config as _project_config
    monkeypatch.setattr(_kb_module, "SUBDIR_IA", tmp_path / "kb" / "impact_analysis")
    monkeypatch.setattr(_project_config, "_PRESENTATION_DIR", tmp_path / "presentation")
    await init_db()
    yield


# ── A-E: _compute_scope_provenance() — the pure split logic ────────────────

class TestComputeScopeProvenance:
    """Correction pass (independent review, finding #2) — _compute_scope_
    provenance() now routes every candidate through the governed Oracle
    module/alias registry (core.knowledge_service.resolve_module()) rather
    than persisting raw input text verbatim. Expectations below use the
    registry's real canonicalization ("Payables" -> "Accounts Payable")."""

    async def test_A_manual_modules_recorded_separately(self):
        result = _app._compute_scope_provenance("Payables, Receivables", set())
        assert result["user_selected_modules"] == ["Accounts Payable", "Accounts Receivable"]
        assert result["user_selected_unverified_labels"] == []
        assert result["workbook_detected_modules"] == []

    async def test_B_workbook_modules_recorded_separately(self):
        result = _app._compute_scope_provenance("", {"Order Management", "Inventory Management"})
        assert result["user_selected_modules"] == []
        assert result["workbook_detected_modules"] == ["Inventory Management", "Order Management"]
        assert result["workbook_detected_unverified_labels"] == []

    async def test_C_both_remain_separate_despite_union(self):
        active_modules_raw = "Payables"
        config_derived_modules = {"Order Management"}
        result = _app._compute_scope_provenance(active_modules_raw, config_derived_modules)
        assert result["user_selected_modules"] == ["Accounts Payable"]
        assert result["workbook_detected_modules"] == ["Order Management"]

        # Simulate the existing merge that happens AFTER this call — confirms
        # the two provenance lists don't get corrupted by it. The merge
        # itself still operates on the RAW active_modules text (unchanged
        # analysis behavior, per finding #2's "do not change active_modules
        # behavior" requirement) — only the persisted provenance is
        # canonicalized.
        existing = {m.strip() for m in active_modules_raw.split(",") if m.strip()}
        merged_active_modules = ", ".join(sorted(existing | config_derived_modules))
        assert merged_active_modules == "Order Management, Payables"
        assert result["user_selected_modules"] == ["Accounts Payable"]
        assert result["workbook_detected_modules"] == ["Order Management"]

    async def test_D_no_scope_is_empty(self):
        result = _app._compute_scope_provenance("", set())
        assert result == {
            "user_selected_modules": [], "user_selected_unverified_labels": [],
            "workbook_detected_modules": [], "workbook_detected_unverified_labels": [],
            "project_selected_modules": [], "project_selected_unverified_labels": [],
        }

    async def test_canonicalizes_recognized_aliases(self):
        result = _app._compute_scope_provenance("Payables", set())
        assert result["user_selected_modules"] == ["Accounts Payable"]

    async def test_deduplicates_case_insensitively(self):
        result = _app._compute_scope_provenance("payables, PAYABLES, Payables, Accounts Payable", set())
        assert result["user_selected_modules"] == ["Accounts Payable"]

    async def test_unknown_customer_label_kept_separately_not_as_verified_module(self):
        result = _app._compute_scope_provenance("TotallyMadeUpCustomerLabel", set())
        assert result["user_selected_modules"] == []
        assert result["user_selected_unverified_labels"] == ["TotallyMadeUpCustomerLabel"]

    async def test_item_count_limit_enforced(self):
        many = ", ".join(f"UnverifiedLabel{i}" for i in range(100))
        result = _app._compute_scope_provenance(many, set())
        assert len(result["user_selected_unverified_labels"]) == _app._SCOPE_PROVENANCE_MAX_ITEMS

    async def test_per_value_length_limit_enforced(self):
        oversized = "A" * 500
        result = _app._compute_scope_provenance(oversized, set())
        assert result["user_selected_modules"] == []
        assert result["user_selected_unverified_labels"] == []

    async def test_E_no_credential_shaped_value_in_persisted_provenance(self):
        """Real negative assertion (replaces the prior weak test, which
        never actually checked the leaked-looking values were absent): an
        API-key-shaped and an Authorization-header-shaped value must not
        appear anywhere in the persisted provenance — not as a verified
        module, not as an unverified label."""
        api_key_value = "sk-live-abcdef1234567890"
        auth_value = "Authorization: Bearer some-real-looking-token-xyz"
        result = _app._compute_scope_provenance(f"Payables, {api_key_value}, {auth_value}", set())
        serialized = json.dumps(result)
        assert api_key_value not in serialized
        assert "Bearer" not in serialized
        assert "Authorization" not in serialized
        assert result["user_selected_unverified_labels"] == []
        assert result["user_selected_modules"] == ["Accounts Payable"]

    async def test_E_no_filesystem_path_in_persisted_provenance(self):
        path_value = "/tmp/uploaded_workbook_8f3a.xlsx"
        windows_path_value = "C:\\Users\\someone\\AppData\\workbook.xlsx"
        result = _app._compute_scope_provenance("", {path_value, windows_path_value, "Order Management"})
        serialized = json.dumps(result)
        assert path_value not in serialized
        assert windows_path_value not in serialized
        assert "AppData" not in serialized
        assert result["workbook_detected_unverified_labels"] == []
        assert result["workbook_detected_modules"] == ["Order Management"]

    async def test_E_no_url_in_persisted_provenance(self):
        url_value = "https://internal.example.com/secret-callback?token=abc123"
        result = _app._compute_scope_provenance(url_value, set())
        serialized = json.dumps(result)
        assert url_value not in serialized
        assert "token=abc123" not in serialized

    async def test_E_oversized_value_never_persisted(self):
        oversized = "X" * 1000
        result = _app._compute_scope_provenance(f"Payables, {oversized}", set())
        serialized = json.dumps(result)
        assert oversized not in serialized
        assert result["user_selected_modules"] == ["Accounts Payable"]

    async def test_E_call_sites_never_pass_credentials_or_paths(self):
        """Structural guarantee: grep both route handlers' source for the
        call to _compute_scope_provenance and confirm the arguments are
        always active_modules/config_derived_modules/(Packet 1F) the
        already-authorized project's own modules_scope — never api_key,
        file_path, or raw workbook data, and never a fresh/unscoped lookup
        by project_id alone.

        Correction pass (2026-09-01): /enterprise/impact now ALSO supports
        project-derived scope on the same terms as /impact/analyze — both
        call sites must use the identical already-authorized-project
        pattern, not a bare 2-arg form for one of them.

        Quarterly Release Cycle pilot (2026-09-27) added a third call site,
        in _release_cycle_trigger_auto_analysis — a server-side auto-trigger
        with no active_modules/config_derived_modules input at all (both
        always empty), scoped only from the already-authorized project's own
        modules_scope (fetched earlier by the route via get_project_for_user,
        same authorization discipline as the other two, just a different
        local variable name: `project`, not `_authorized_project`). Checked
        with its own assertion below rather than folded into the shared
        pattern the other two share, since its exact source text differs."""
        import inspect
        src = inspect.getsource(_app)
        lines = src.splitlines()
        call_starts = [i for i, line in enumerate(lines)
                       if "_compute_scope_provenance(" in line and "def " not in line]
        assert len(call_starts) == 3, f"expected exactly 3 call sites, found at lines {call_starts}"

        call_blocks = []
        for start in call_starts:
            block, depth = [], 0
            for line in lines[start:]:
                block.append(line)
                depth += line.count("(") - line.count(")")
                if depth <= 0:
                    break
            call_blocks.append("\n".join(block))

        for block in call_blocks:
            assert "api_key" not in block
            assert "file_path" not in block

        # The two form-based routes must source project scope from the SAME
        # already-authorized project record fetched earlier in that route —
        # never a second/independent lookup by project_id alone.
        form_route_blocks = [b for b in call_blocks
                              if 'project_modules_scope=(_authorized_project or {}).get("modules_scope")' in b]
        assert len(form_route_blocks) == 2, call_blocks

        # The release-cycle auto-trigger's call site: no free-text scope
        # input at all, project scope only, from the route's own already-
        # authorized `project` dict.
        auto_trigger_blocks = [b for b in call_blocks
                               if 'project_modules_scope=project.get("modules_scope")' in b]
        assert len(auto_trigger_blocks) == 1, call_blocks


# ── F, G: full route -> job -> persisted JSON -> durable summary route ─────

def _fake_create_ai_client(provider, api_key):
    # Called via asyncio.to_thread(create_ai_client, ...) in app.py — must be
    # a plain sync callable, not a coroutine function, or to_thread just
    # hands back an unawaited coroutine object.
    return object()


def _fake_analyze_release_impact(client, provider, model, release_text, params, kb_examples=None,
                                  scope_provenance=None, project_integration_rows=None, stop_check=None):
    active_modules_source = "explicit" if (params.get("active_modules") or "").strip() else "kg_test_coverage (proxy)"
    return {
        "impacted_modules": [],
        "impacted_configurations": [],
        "impacted_integrations": [],
        "ai_capabilities": [],
        "deprecated_features": [],
        "coverage_gaps": [],
        "recommended_actions": [],
        "redwood_impacts": [],
        "opt_in_tracker": [],
        "client_context": {"active_modules_source": active_modules_source},
        "overall_risk": "Low",
        "risk_score": 10,
        "executive_summary": "Stubbed analysis for scope-provenance testing.",
        "stats": {
            "total_impacted_modules": 0, "high_severity_count": 0, "critical_count": 0,
            "ai_capabilities_count": 0, "opt_in_required_count": 0, "redwood_changes_count": 0,
            "breaking_changes": 0,
        },
    }


def _fake_build_binary(analysis, params, job_id, output_dir):
    path = os.path.join(output_dir, f"{job_id}.stub")
    with open(path, "w") as f:
        f.write("stub")
    return path


async def _ctx_user():
    from core.auth import create_access_token
    user = await create_user_with_role(
        f"scope-prov-{uuid.uuid4().hex[:8]}@example.com", "scopeprov", "not-a-real-hash", role="analyst",
    )
    token = create_access_token(user["id"], user["email"])
    return user, token


class TestRouteToPersistedProvenance:
    @pytest.fixture(autouse=True)
    def _stub_pipeline(self, monkeypatch):
        monkeypatch.setattr(_app, "create_ai_client", _fake_create_ai_client)
        monkeypatch.setattr(_app, "analyze_release_impact", _fake_analyze_release_impact)
        monkeypatch.setattr(_app, "build_impact_excel", _fake_build_binary)
        monkeypatch.setattr(_app, "build_impact_word", _fake_build_binary)
        # build_impact_json is left real — that's the persistence path under test.
        # run_impact_job's side effects on REAL repo files (a KB entry per run under
        # knowledge_base/impact_analysis/ and the tracked project presentation file
        # data/project_presentation/{id}.json) are not under test — stop dirtying the tree.
        monkeypatch.setattr(_app.kb, "save_impact_analysis", lambda *a, **k: None)
        monkeypatch.setattr("core.project_config.save_presentation_config", lambda *a, **k: None)

    @staticmethod
    async def _post(path, token, active_modules):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
            return await c.post(
                path,
                data={
                    "oracle_release": "26C", "module": "All", "release_text": "",
                    "provider": "anthropic", "api_key": "test-key-not-real", "model": "",
                    "active_modules": active_modules,
                },
                headers={"Authorization": f"Bearer {token}"},
            )

    async def test_F_impact_analyze_persists_scope_provenance(self):
        user, token = await _ctx_user()
        res = await self._post("/impact/analyze", token, "Payables, Receivables")
        assert res.status_code == 202, res.text
        job_id = res.json()["job_id"]

        job = _app.JOB_STORE[job_id]
        assert job.status == _app.JobStatus.COMPLETE, job.message
        assert job.params["scope_provenance"] == {
            "user_selected_modules": ["Accounts Payable", "Accounts Receivable"],
            "user_selected_unverified_labels": [],
            "workbook_detected_modules": [],
            "workbook_detected_unverified_labels": [],
            "project_selected_modules": [],
            "project_selected_unverified_labels": [],
        }

        with open(job.output_json_path) as f:
            persisted = json.load(f)
        assert persisted["analysis"]["scope_provenance"] == job.params["scope_provenance"]

    async def test_H_raw_active_modules_secret_and_path_never_persisted(self):
        """Correction pass, finding #1 — a secret/path/Authorization-shaped
        value pasted directly into the active_modules FORM FIELD (not a
        workbook) must never survive into any persisted location, even
        though the raw text is still passed to the analyzer at runtime
        unchanged (verified separately below)."""
        api_key_value = "sk-live-abcdef1234567890"
        path_value = "/tmp/uploaded_workbook_8f3a.xlsx"
        auth_value = "Authorization: Bearer some-real-looking-token-xyz"
        raw_active_modules = f"Payables, {api_key_value}, {path_value}, {auth_value}"

        captured_runtime_params = {}
        real_analyze = _fake_analyze_release_impact

        def _capturing_analyze(client, provider, model, release_text, params, kb_examples=None,
                                scope_provenance=None, project_integration_rows=None, stop_check=None):
            captured_runtime_params.update(params)
            return real_analyze(client, provider, model, release_text, params, kb_examples,
                                 scope_provenance, project_integration_rows, stop_check)

        import app as _app_mod
        import unittest.mock as _mock
        with _mock.patch.object(_app_mod, "analyze_release_impact", _capturing_analyze):
            user, token = await _ctx_user()
            res = await self._post("/impact/analyze", token, raw_active_modules)
        assert res.status_code == 202, res.text
        job_id = res.json()["job_id"]
        job = _app.JOB_STORE[job_id]
        assert job.status == _app.JobStatus.COMPLETE, job.message

        # 1. Runtime analyzer behavior is UNCHANGED — it still received the
        # raw, unsanitized text (this packet must not alter analysis input).
        assert captured_runtime_params["active_modules"] == raw_active_modules

        # 2. job.params (in-memory, and what upsert_job persists) must not
        # contain any of the secret-shaped values anywhere, including in
        # whatever active_modules display string (if any) got persisted.
        persisted_params_serialized = json.dumps(job.params)
        for leaked in (api_key_value, path_value, auth_value, "Bearer", "Authorization"):
            assert leaked not in persisted_params_serialized, f"{leaked!r} leaked into job.params: {persisted_params_serialized}"
        assert job.params["scope_provenance"]["user_selected_modules"] == ["Accounts Payable"]

        # 3. job_history.params_json (the actual DB row upsert_job writes)
        # — same assertions against the real persisted column, not just
        # the in-memory mirror.
        row = await _database.get_job_by_id(job_id)
        assert row is not None
        for leaked in (api_key_value, path_value, auth_value, "Bearer", "Authorization"):
            assert leaked not in row["params_json"], f"{leaked!r} leaked into job_history.params_json: {row['params_json']}"

        # 4. scope_provenance in the persisted output JSON — same guarantee
        # via the independent file-based path (build_impact_json).
        with open(job.output_json_path) as f:
            persisted_json = json.load(f)
        scope_provenance_serialized = json.dumps(persisted_json["analysis"]["scope_provenance"])
        for leaked in (api_key_value, path_value, auth_value, "Bearer", "Authorization"):
            assert leaked not in scope_provenance_serialized

    async def test_F_enterprise_impact_behaves_consistently(self, monkeypatch):
        monkeypatch.setattr(_app, "is_enterprise_available", lambda: True)
        monkeypatch.setattr(_app, "get_enterprise_providers", lambda video=False: [("anthropic", "test-key-not-real", "")])
        user, token = await _ctx_user()

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
            res = await c.post(
                "/enterprise/impact",
                data={"oracle_release": "26C", "module": "All", "release_text": "",
                      "active_modules": "Payables, Receivables"},
                headers={"Authorization": f"Bearer {token}"},
            )
        assert res.status_code == 202, res.text
        job_id = res.json()["job_id"]
        job = _app.JOB_STORE[job_id]
        assert job.status == _app.JobStatus.COMPLETE, job.message
        assert job.params["scope_provenance"] == {
            "user_selected_modules": ["Accounts Payable", "Accounts Receivable"],
            "user_selected_unverified_labels": [],
            "workbook_detected_modules": [],
            "workbook_detected_unverified_labels": [],
            "project_selected_modules": [],
            "project_selected_unverified_labels": [],
        }
        # No project_id was supplied — behavior identical to before this
        # correction pass, and job.project_id must remain unset.
        assert job.project_id is None

    async def test_enterprise_impact_persists_project_scope_independently(self, monkeypatch):
        """Correction pass — /enterprise/impact must ALSO support
        project-derived scope, sourced from the same owner-scoped
        authorization check as /impact/analyze, persisted independently of
        user/workbook scope."""
        from core.database import create_project

        monkeypatch.setattr(_app, "is_enterprise_available", lambda: True)
        monkeypatch.setattr(_app, "get_enterprise_providers", lambda video=False: [("anthropic", "test-key-not-real", "")])
        user, token = await _ctx_user()
        project = await create_project(user["id"], "Enterprise Scope Project", "Acme", ["Payroll", "Benefits"])

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
            res = await c.post(
                "/enterprise/impact",
                data={"oracle_release": "26C", "module": "All", "release_text": "",
                      "active_modules": "", "project_id": str(project["id"])},
                headers={"Authorization": f"Bearer {token}"},
            )
        assert res.status_code == 202, res.text
        job_id = res.json()["job_id"]
        job = _app.JOB_STORE[job_id]
        assert job.status == _app.JobStatus.COMPLETE, job.message
        assert job.project_id == project["id"]
        assert sorted(job.params["scope_provenance"]["project_selected_modules"]) == ["Benefits", "Payroll"]
        assert job.params["scope_provenance"]["user_selected_modules"] == []
        assert job.params["scope_provenance"]["workbook_detected_modules"] == []

    async def test_enterprise_impact_rejects_unauthorized_project(self, monkeypatch):
        """A project_id the caller does not own must 404, matching
        /impact/analyze's exact rejection behavior — never an unscoped
        lookup that would leak another user's modules_scope."""
        from core.database import create_project

        monkeypatch.setattr(_app, "is_enterprise_available", lambda: True)
        monkeypatch.setattr(_app, "get_enterprise_providers", lambda video=False: [("anthropic", "test-key-not-real", "")])
        owner, _owner_token = await _ctx_user()
        project = await create_project(owner["id"], "Not Yours", "Acme", ["Payroll"])

        _other_user, other_token = await _ctx_user()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
            res = await c.post(
                "/enterprise/impact",
                data={"oracle_release": "26C", "module": "All", "release_text": "",
                      "active_modules": "", "project_id": str(project["id"])},
                headers={"Authorization": f"Bearer {other_token}"},
            )
        assert res.status_code == 404, res.text

    async def test_impact_analyze_and_enterprise_impact_share_six_key_provenance_schema(self, monkeypatch):
        """Both entry points must produce the identical 6-key scope_provenance
        shape whether or not a project is supplied — schema parity, not just
        value parity."""
        from core.database import create_project

        monkeypatch.setattr(_app, "is_enterprise_available", lambda: True)
        monkeypatch.setattr(_app, "get_enterprise_providers", lambda video=False: [("anthropic", "test-key-not-real", "")])
        user, token = await _ctx_user()
        project = await create_project(user["id"], "Schema Parity Project", "Acme", ["Payroll"])

        res_normal = await self._post("/impact/analyze", token, "Payables")
        job_normal = _app.JOB_STORE[res_normal.json()["job_id"]]

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
            res_enterprise = await c.post(
                "/enterprise/impact",
                data={"oracle_release": "26C", "module": "All", "release_text": "",
                      "active_modules": "Payables", "project_id": str(project["id"])},
                headers={"Authorization": f"Bearer {token}"},
            )
        job_enterprise = _app.JOB_STORE[res_enterprise.json()["job_id"]]

        expected_keys = {
            "user_selected_modules", "user_selected_unverified_labels",
            "workbook_detected_modules", "workbook_detected_unverified_labels",
            "project_selected_modules", "project_selected_unverified_labels",
        }
        assert set(job_normal.params["scope_provenance"].keys()) == expected_keys
        assert set(job_enterprise.params["scope_provenance"].keys()) == expected_keys

    async def test_G_summary_route_survives_simulated_restart(self):
        user, token = await _ctx_user()
        res = await self._post("/impact/analyze", token, "Payables")
        job_id = res.json()["job_id"]
        job = _app.JOB_STORE[job_id]
        assert job.status == _app.JobStatus.COMPLETE

        # Simulate a server restart: JOB_STORE is in-memory only.
        del _app.JOB_STORE[job_id]

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
            res2 = await c.get(f"/api/jobs/{job_id}/summary", headers={"Authorization": f"Bearer {token}"})
        assert res2.status_code == 200, res2.text
        body = res2.json()
        assert body["job_type"] == "impact_analysis"
        assert body["status"] == "complete"
        assert body["has_json"] is True

        # Full JSON is still independently fetchable via the existing
        # download route (DB-backed path, same as before this packet).
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
            res3 = await c.get(f"/download/{job_id}?format=json", headers={"Authorization": f"Bearer {token}"})
        assert res3.status_code == 200
        full = res3.json()
        assert full["analysis"]["scope_provenance"] == {
            "user_selected_modules": ["Accounts Payable"], "user_selected_unverified_labels": [],
            "workbook_detected_modules": [], "workbook_detected_unverified_labels": [],
            "project_selected_modules": [], "project_selected_unverified_labels": [],
        }

    async def test_G_summary_route_rejects_other_users_job(self):
        user, token = await _ctx_user()
        res = await self._post("/impact/analyze", token, "Payables")
        job_id = res.json()["job_id"]
        del _app.JOB_STORE[job_id]

        _other_user, other_token = await _ctx_user()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
            res2 = await c.get(f"/api/jobs/{job_id}/summary", headers={"Authorization": f"Bearer {other_token}"})
        assert res2.status_code == 403

    async def test_G_summary_route_404_for_unknown_job(self):
        _user, token = await _ctx_user()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=_app.app), base_url="http://test") as c:
            res = await c.get(f"/api/jobs/{uuid.uuid4()}/summary", headers={"Authorization": f"Bearer {token}"})
        assert res.status_code == 404
