"""
FSCR session tool boundary (core/fscr/session_tools.py).

Uses a small fake FSCR tree in tmp_path, so these tests need neither the
vendored checkout nor a Fusion pod. Subprocess execution is replaced with a
recording fake (labelled MOCK below); no real FSCR script runs here.
"""
import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from core.fscr import paths
from core.fscr import session_tools as st

ROUTER = """---
skill_id: "router.implementation-router"
depends_on:
  - "router.next-action-planner"
---
Route Departments work to pillars/hcm/global-human-resources/departments/manage-departments
"""
DEPT = """---
skill_id: "hcm.global-human-resources.departments.manage-departments"
uses_core:
  - "core.data-loader"
---
Use core.data-loader.
"""
LOADER = """---
skill_id: "core.data-loader"
---
"""
STRAY = """---
skill_id: "erp.financials.payables.manage-payables-options"
---
"""

CLASSES = {
    "global_deny_flags": ["--access-token", "--token-cache", "--force-login"],
    "scripts": {
        "core/data-loader/scripts/upload_and_initiate.py": {
            "class": "preview", "side_effect_if_flags": ["--approve-upload"], "operation": "DATA_LOAD"},
        "core/fusion-api/rest-api-client/scripts/fusion_rest_client.py": {
            "class": "read", "side_effect_if_method": ["POST", "PATCH", "DELETE"], "operation": "REST_WRITE"},
        "core/project-mgmt/project-workspace-initializer/scripts/create_project_runbook.py": {
            "class": "side_effect", "preview_if_flags": ["--dry-run"], "operation": "RUNBOOK_CREATE"},
    },
}


def _write(root: Path, rel: str, text: str = "") -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


@pytest.fixture
def fscr(tmp_path, monkeypatch):
    root = tmp_path / "fscr"
    _write(root, "AGENTS.md", "agents")
    _write(root, "router/implementation-router/SKILL.md", ROUTER)
    _write(root, "router/next-action-planner/SKILL.md", '---\nskill_id: "router.next-action-planner"\n---\n')
    _write(root, "pillars/hcm/global-human-resources/departments/manage-departments/SKILL.md", DEPT)
    _write(root, "core/data-loader/SKILL.md", LOADER)
    _write(root, "core/data-loader/scripts/upload_and_initiate.py", 'print("x")  # "--properties"')
    _write(root, "core/data-loader/scripts/not_reviewed.py", "")
    _write(root, "core/fusion-api/rest-api-client/SKILL.md", '---\nskill_id: "core.fusion-api.rest-api-client"\n---\n')
    _write(root, "core/fusion-api/rest-api-client/scripts/fusion_rest_client.py", "")
    _write(root, "pillars/erp/payables/SKILL.md", STRAY)
    _write(root, "project/qava_7/state/project-state.json", "{}")
    _write(root, "project/qava_8/secret.json", "{}")
    monkeypatch.setenv("FSCR_TOKEN_ROOT", str(tmp_path / "tokens"))
    return root


def _ctx(root, **kw):
    calls, events, pending = [], [], []

    def fake_run(argv, **kwargs):  # MOCK: stands in for the FSCR subprocess
        calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, stdout='{"access_token": "abc.def", "ok": 1}', stderr="")

    ctx = st.SessionContext(project_id=7, environment_id=3, fscr_root=root, python=Path("/usr/bin/python3"),
                            script_classes=CLASSES, runner=fake_run,
                            record=lambda k, p: events.append((k, p)), on_side_effect=pending.append, **kw)
    return ctx, calls, events, pending


def _route_to_loader(ctx):
    st.read_file(ctx, "router/implementation-router/SKILL.md")
    st.read_file(ctx, "pillars/hcm/global-human-resources/departments/manage-departments/SKILL.md")
    st.read_file(ctx, "core/data-loader/SKILL.md")


def test_skill_before_router_is_refused(fscr):
    ctx, *_ = _ctx(fscr)
    with pytest.raises(st.ToolRefused, match="router"):
        st.read_file(ctx, "core/data-loader/SKILL.md")


def test_unreferenced_skill_is_refused_after_router(fscr):
    ctx, *_ = _ctx(fscr)
    st.read_file(ctx, "router/implementation-router/SKILL.md")
    with pytest.raises(st.ToolRefused, match="not referenced"):
        st.read_file(ctx, "pillars/erp/payables/SKILL.md")


def test_routed_chain_loads(fscr):
    ctx, _, events, _ = _ctx(fscr)
    _route_to_loader(ctx)
    assert "core/data-loader" in ctx.loaded_skill_dirs
    assert [e for e in events if e[0] == "skill_loaded"]


def test_path_jail(fscr, tmp_path):
    ctx, *_ = _ctx(fscr)
    with pytest.raises(st.ToolRefused, match="another project"):
        st.read_file(ctx, "project/qava_8/secret.json")
    with pytest.raises(st.ToolRefused, match="outside"):
        st.read_file(ctx, "../outside.txt")
    (tmp_path / "tokens" / "3").mkdir(parents=True)
    (tmp_path / "tokens" / "3" / "t.json").write_text("{}")
    with pytest.raises(st.ToolRefused, match="token"):
        st.read_file(ctx, str(tmp_path / "tokens" / "3" / "t.json"))
    with pytest.raises(st.ToolRefused, match="workspace"):
        st.write_file(ctx, str(fscr / "AGENTS.md"), "x")
    assert "wrote" in st.write_file(ctx, "artifacts/plan.json", "{}")


def test_script_of_unloaded_skill_is_refused(fscr):
    ctx, calls, *_ = _ctx(fscr)
    st.read_file(ctx, "router/implementation-router/SKILL.md")
    with pytest.raises(st.ToolRefused, match="does not belong"):
        st.run_script(ctx, "core/data-loader/scripts/upload_and_initiate.py", [])
    assert calls == []


def test_unclassified_script_is_side_effect_and_not_run(fscr):
    ctx, calls, _, pending = _ctx(fscr, write_allowed=True)
    _route_to_loader(ctx)
    out = st.run_script(ctx, "core/data-loader/scripts/not_reviewed.py", [])
    assert out["status"] == "APPROVAL_REQUIRED"
    assert calls == [] and pending[0].operation == "UNCLASSIFIED"


def test_preview_runs_with_isolated_env_and_injected_properties(fscr, tmp_path):
    ctx, calls, *_ = _ctx(fscr)
    _route_to_loader(ctx)
    out = st.run_script(ctx, "core/data-loader/scripts/upload_and_initiate.py", ["src.xlsx"])
    assert out["status"] == "RAN" and out["class"] == "preview"
    argv, kwargs = calls[0]
    assert argv[-2] == "--properties" and argv[-1].endswith("tokens/3/fusionEnv.properties")
    assert kwargs["env"]["HOME"].endswith("tokens/3")
    assert "ANTHROPIC_API_KEY" not in kwargs["env"]
    assert "abc.def" not in out["stdout"]  # redacted


def test_side_effect_flag_blocks_and_records_exact_command(fscr):
    ctx, calls, _, pending = _ctx(fscr, write_allowed=True)
    _route_to_loader(ctx)
    env_file = ctx.workspace / "artifacts" / "env.json"
    env_file.parent.mkdir(parents=True, exist_ok=True)
    env_file.write_text('{"zip_sha256": "aa"}')
    args = ["--approved-preflight-envelope", "artifacts/env.json", "--approve-upload"]
    out = st.run_script(ctx, "core/data-loader/scripts/upload_and_initiate.py", args)
    assert out["status"] == "APPROVAL_REQUIRED" and calls == []
    cmd = pending[0]
    assert cmd.args == args and cmd.operation == "DATA_LOAD"
    assert cmd.workspace_files["artifacts/env.json"] == hashlib.sha256(env_file.read_bytes()).hexdigest()


def test_read_only_environment_refuses_side_effects(fscr):
    ctx, calls, _, pending = _ctx(fscr, write_allowed=False)
    _route_to_loader(ctx)
    with pytest.raises(st.ToolRefused, match="read-only"):
        st.run_script(ctx, "core/data-loader/scripts/upload_and_initiate.py", ["--approve-upload"])
    assert calls == [] and pending == []


def test_rest_method_classification_and_denied_flags(fscr):
    ctx, calls, _, pending = _ctx(fscr, write_allowed=True)
    st.read_file(ctx, "router/implementation-router/SKILL.md")
    st.read_file(ctx, "pillars/hcm/global-human-resources/departments/manage-departments/SKILL.md")
    ctx.referenced_paths.add("core/fusion-api/rest-api-client")
    st.read_file(ctx, "core/fusion-api/rest-api-client/SKILL.md")
    s = "core/fusion-api/rest-api-client/scripts/fusion_rest_client.py"
    assert st.run_script(ctx, s, ["/hcmRestApi/resources/latest/departments"])["status"] == "RAN"
    assert st.run_script(ctx, s, ["--method", "POST", "/hcmRestApi/resources/latest/departments"])["status"] == "APPROVAL_REQUIRED"
    with pytest.raises(st.ToolRefused, match="not allowed"):
        st.run_script(ctx, s, ["--access-token", "t"])
    with pytest.raises(st.ToolRefused, match="not allowed"):
        st.run_script(ctx, s, ["--properties", "/elsewhere"])


def test_preview_flag_demotes_runbook_creation():
    assert st.classify("core/project-mgmt/project-workspace-initializer/scripts/create_project_runbook.py",
                       ["--project-root", "x", "--dry-run"], CLASSES)[0] == "preview"
    assert st.classify("core/project-mgmt/project-workspace-initializer/scripts/create_project_runbook.py",
                       ["--project-root", "x"], CLASSES)[0] == "side_effect"


def test_run_approved_command_rejects_changed_artifact(fscr):
    ctx, calls, _, pending = _ctx(fscr, write_allowed=True)
    _route_to_loader(ctx)
    env_file = ctx.workspace / "env.json"
    env_file.write_text("v1")
    st.run_script(ctx, "core/data-loader/scripts/upload_and_initiate.py",
                  ["--approved-preflight-envelope", "env.json", "--approve-upload"])
    cmd = pending[0]
    env_file.write_text("v2")
    with pytest.raises(st.ToolRefused, match="changed"):
        st.run_approved_command(ctx, cmd)
    env_file.write_text("v1")
    assert st.run_approved_command(ctx, cmd)["exit_code"] == 0
    assert len(calls) == 1


@pytest.mark.skipif(not (paths.ROOT / "vendor" / "fscr" / "AGENTS.md").exists(), reason="FSCR not vendored")
def test_real_checkout_classes_reference_existing_scripts():
    data = st.load_script_classes()
    root = paths.ROOT / "vendor" / "fscr"
    missing = [s for s in data["scripts"] if not (root / s).is_file()]
    assert missing == []
    assert data["_meta"]["fscr_commit"] == paths.PINNED_COMMIT
