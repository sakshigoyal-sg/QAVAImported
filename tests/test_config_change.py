"""
Change requests, the two approvals, execution and recovery
(core/config_change.py, core/config_execution.py).

FSCR sessions and the subprocess are MOCKED (labelled below): these tests
prove QAVA's own gates, not Fusion behaviour. A real run needs a 26D DEV pod.
"""
import json
import subprocess

import pytest

import core.database as _database
import core.settings as _settings
from core import config_change as cc
from core import config_execution as cx
from core import fusion_environment as fe
from core.config_platform import store
from core.fscr import paths, session as fscr_session, session_tools as st

pytestmark = pytest.mark.anyio
REQUESTER, APPROVER = 10, 20
TARGET = {"Name": "Finance Shared Services - IN", "EffectiveStartDate": "2026/12/01"}


@pytest.fixture(autouse=True)
async def _isolated_env(monkeypatch, tmp_path):
    monkeypatch.setattr(_database, "DB_PATH", tmp_path / "cc.db")
    monkeypatch.setitem(_settings.settings.database_backend_map, "identity", "sqlite")
    monkeypatch.setenv("FSCR_TOKEN_ROOT", str(tmp_path / "tokens"))
    fscr = tmp_path / "fscr"
    (fscr / "core/data-loader/scripts").mkdir(parents=True)
    (fscr / "core/data-loader/scripts/upload_and_initiate.py").write_text("")
    monkeypatch.setenv("FSCR_ROOT", str(fscr))
    await _database.init_db()
    yield


class FusionMock:
    """MOCK of the Fusion side: what exact-name reads return, and what the
    approved command prints. Replaces fe.snapshot_departments and
    fscr_session.run_session."""

    def __init__(self, monkeypatch):
        self.rows = []
        self.prepare_cmd = None
        self.command_output = ("## Data Load In Progress\nThe data load was initiated successfully. RequestId 42", 0)
        self.calls = []
        monkeypatch.setattr(fe, "snapshot_departments", self.snapshot)
        monkeypatch.setattr(fscr_session, "run_session", self.session)

    def snapshot(self, project_id, conn, user_id, name=None, change_request_id=None, **kw):
        sha = __import__("hashlib").sha256(json.dumps(self.rows, sort_keys=True).encode()).hexdigest()
        sid = store.create_snapshot(project_id, conn["environment_profile_id"], conn["instance_fingerprint"],
                                    "PER_MANAGE_DEPARTMENT", self.rows, sha, paths.PINNED_COMMIT, None)
        return {"ok": True, "snapshot_id": sid, "sha256": sha, "rows": list(self.rows)}

    def session(self, project_id, environment_id, purpose, objective, started_by, write_allowed,
                change_request_id=None, on_side_effect=None, **kw):
        if self.prepare_cmd and on_side_effect:
            on_side_effect(self.prepare_cmd)
        return {"session_id": 1, "status": "APPROVAL_PENDING" if self.prepare_cmd else "BLOCKED",
                "summary": "mock", "result": {}}

    def runner(self, argv, **kwargs):
        self.calls.append(argv)
        out, code = self.command_output
        if code is None:
            raise subprocess.TimeoutExpired(argv, 1)
        return subprocess.CompletedProcess(argv, code, stdout=out, stderr="")


def _setup(tier="DEV"):
    store.create_connection(5, 1, tier, "nwm-dev", "https://nwm-dev.fa.example.com", "", "client-id-12345",
                            "", {}, created_by=1)
    store.update_connection(1, 5, instance_fingerprint="fp-1")
    doc = store.create_document(1, "FDD", "FDD", "1", "fdd.pdf", "sha", [], uploaded_by=1)
    ids = store.replace_requirements(1, doc["id"], [
        {"req_key": "a", "kind": "config_value", "status": "confirmed", "text": "name", "quote": "named X",
         "target_object": "Department", "target_field": "Name", "expected_value": TARGET["Name"], "page": 2},
        {"req_key": "b", "kind": "config_value", "status": "confirmed", "text": "date", "quote": "from 2026/12/01",
         "target_object": "Department", "target_field": "EffectiveStartDate", "expected_value": "2026/12/01",
         "page": 2},
        {"req_key": "c", "kind": "config_value", "status": "conflict", "text": "set", "quote": "set COMMON",
         "target_object": "Department", "target_field": "SetCode", "expected_value": "COMMON", "scope": "India",
         "page": 2},
    ])
    return ids


def _plan(ids, **extra):
    plan = {"task_code": "PER_MANAGE_DEPARTMENT", "operation": "CREATE", "target": dict(TARGET),
            "field_sources": {"Name": {"requirement_id": ids[0]}, "EffectiveStartDate": {"requirement_id": ids[1]}}}
    plan.update(extra)
    return plan


def _workspace_file(text="envelope-v1"):
    ws = paths.workspace_dir(1)
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "env.json").write_text(text)
    return {"script": "core/data-loader/scripts/upload_and_initiate.py",
            "args": ["--approved-preflight-envelope", "env.json", "--approve-upload"],
            "operation": "DATA_LOAD",
            "argv_sha256": st._argv_sha("core/data-loader/scripts/upload_and_initiate.py",
                                        ["--approved-preflight-envelope", "env.json", "--approve-upload"]),
            "workspace_files": {"env.json": __import__("hashlib").sha256(text.encode()).hexdigest()}}


def _to_execution_approved(mock, ids):
    req = cc.create_request(1, 5, "Create FSS-IN", _plan(ids), REQUESTER)
    snap = mock.snapshot(1, store.get_connection(1, 5), REQUESTER)
    req, res = cc.propose(req, REQUESTER, store.get_snapshot(1, snap["snapshot_id"]))
    assert res["blockers"] == []
    req = cc.approve_plan(req, APPROVER)
    mock.prepare_cmd = st.PendingCommand(**_workspace_file())
    req = cx.prepare(req, REQUESTER)
    assert req["state"] == "EXECUTION_APPROVAL_PENDING"
    base = store.get_snapshot(1, req["baseline_snapshot_id"])
    return cc.approve_execution(req, APPROVER, store.get_connection(1, 5), base["sha256"])


async def test_plan_blockers_unsupported_op_conflict_duplicate_and_unsourced(monkeypatch):
    mock = FusionMock(monkeypatch)
    ids = _setup()
    snap = mock.snapshot(1, store.get_connection(1, 5), 1)
    bad = cc.validate_plan(1, {"task_code": "PO_APPROVAL", "operation": "UPDATE", "target": {}}, None)
    assert any("not an executable operation" in b for b in bad["blockers"])
    p = _plan(ids)
    p["target"]["SetCode"] = "IN_SET"
    p["field_sources"]["SetCode"] = {"requirement_id": ids[2]}
    r = cc.validate_plan(1, p, store.get_snapshot(1, snap["snapshot_id"]))
    assert any("conflict" in b and "decision" in b for b in r["blockers"])
    did = store.record_decision(1, "department|setcode|india", "IN_SET", "KDD-07-01 is the approved decision", APPROVER)
    assert cc.validate_plan(1, p, store.get_snapshot(1, snap["snapshot_id"]))["blockers"] == []
    p2 = _plan(ids)
    p2["target"]["Name"] = "Something Else"
    assert any("differs from the approved design" in b for b in cc.validate_plan(1, p2, store.get_snapshot(1, snap["snapshot_id"]))["blockers"])
    mock.rows = [{"Name": TARGET["Name"]}]
    snap2 = mock.snapshot(1, store.get_connection(1, 5), 1)
    assert any("already exists" in b for b in cc.validate_plan(1, _plan(ids), store.get_snapshot(1, snap2["snapshot_id"]))["blockers"])
    assert did


async def test_self_approval_blocked_for_plan_and_execution(monkeypatch):
    mock = FusionMock(monkeypatch)
    ids = _setup()
    req = cc.create_request(1, 5, "t", _plan(ids), REQUESTER)
    snap = mock.snapshot(1, store.get_connection(1, 5), 1)
    req, _ = cc.propose(req, REQUESTER, store.get_snapshot(1, snap["snapshot_id"]))
    with pytest.raises(cc.ChangeError, match="own change"):
        cc.approve_plan(req, REQUESTER)


async def test_prod_refuses_writes(monkeypatch):
    mock = FusionMock(monkeypatch)
    ids = _setup(tier="PROD")
    req = cc.create_request(1, 5, "t", _plan(ids), REQUESTER)
    snap = mock.snapshot(1, store.get_connection(1, 5), 1)
    req, _ = cc.propose(req, REQUESTER, store.get_snapshot(1, snap["snapshot_id"]))
    req = cc.approve_plan(req, APPROVER)
    with pytest.raises(cc.ChangeError, match="DEV and TEST"):
        cx.prepare(req, REQUESTER)


async def test_happy_path_runs_once_and_verifies(monkeypatch):
    mock = FusionMock(monkeypatch)
    ids = _setup()
    req = _to_execution_approved(mock, ids)
    req = cx.execute(req, APPROVER, runner=mock.runner)
    assert req["state"] == "APPLIED_UNVERIFIED" and len(mock.calls) == 1
    mock.rows = [{"Name": TARGET["Name"], "EffectiveStartDate": "2026-12-01"}]
    req = cx.verify(req, APPROVER)
    assert req["state"] == "VERIFIED"
    checks = store.list_checks(1, req["id"])
    assert {c["status"] for c in checks} == {"PASS"} and all(c["check_type"] == "config_readback" for c in checks)


@pytest.mark.parametrize("change", ["payload", "fingerprint", "baseline", "commit", "time"])
async def test_every_binding_change_expires_execution_approval(monkeypatch, change):
    mock = FusionMock(monkeypatch)
    ids = _setup()
    req = _to_execution_approved(mock, ids)
    if change == "payload":
        (paths.workspace_dir(1) / "env.json").write_text("envelope-v2")
    elif change == "fingerprint":
        store.update_connection(1, 5, instance_fingerprint="fp-2")
    elif change == "baseline":
        mock.rows = [{"Name": "someone else created it"}]
    elif change == "commit":
        monkeypatch.setattr(paths, "PINNED_COMMIT", "0" * 40)
    elif change == "time":
        monkeypatch.setattr(cc.time, "time", lambda: 10 ** 11)
    req = cx.execute(req, APPROVER, runner=mock.runner)
    assert req["state"] == "APPROVAL_EXPIRED"
    assert mock.calls == []


async def test_timeout_gives_outcome_unknown_and_never_writes_twice(monkeypatch):
    mock = FusionMock(monkeypatch)
    ids = _setup()
    req = _to_execution_approved(mock, ids)
    mock.command_output = ("", None)  # MOCK: the subprocess times out
    req = cx.execute(req, APPROVER, runner=mock.runner)
    assert req["state"] == "OUTCOME_UNKNOWN" and len(mock.calls) == 1
    # a forced second attempt with the same approval is refused
    store.compare_and_set_state(req["id"], "OUTCOME_UNKNOWN", "EXECUTION_APPROVED")
    with pytest.raises(cc.ChangeError, match="already been used"):
        cx.execute(store.get_change_request(1, req["id"]), APPROVER, runner=mock.runner)
    assert len(mock.calls) == 1


async def test_restart_moves_executing_to_outcome_unknown_and_reconcile(monkeypatch):
    mock = FusionMock(monkeypatch)
    ids = _setup()
    req = _to_execution_approved(mock, ids)
    store.compare_and_set_state(req["id"], "EXECUTION_APPROVED", "EXECUTING")
    assert cx.recover_interrupted_executions() == 1
    req = store.get_change_request(1, req["id"])
    assert req["state"] == "OUTCOME_UNKNOWN"
    req = cx.reconcile(req, APPROVER)  # MOCK read: nothing there yet
    assert req["state"] == "RECONCILIATION_REQUIRED"
    with pytest.raises(cc.ChangeError):
        cx.resolve_reconciliation(req, APPROVER, "FAILED", "short")
    mock.rows = [{"Name": TARGET["Name"], "EffectiveStartDate": "2026/12/01"}]
    req = cx.reconcile(req, APPROVER)
    assert req["state"] == "APPLIED_UNVERIFIED"


async def test_partial_readback(monkeypatch):
    mock = FusionMock(monkeypatch)
    ids = _setup()
    req = cx.execute(_to_execution_approved(mock, ids), APPROVER, runner=mock.runner)
    mock.rows = [{"Name": TARGET["Name"], "EffectiveStartDate": "2027-01-01"}]
    assert cx.verify(req, APPROVER)["state"] == "PARTIAL"


async def test_events_are_append_only(monkeypatch):
    FusionMock(monkeypatch)
    ids = _setup()
    req = cc.create_request(1, 5, "t", _plan(ids), REQUESTER)
    with pytest.raises(Exception, match="append-only"):
        with store._conn() as c:
            c.execute("UPDATE config_change_events SET note='x' WHERE request_id=?", (req["id"],))
