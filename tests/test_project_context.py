"""
Stage A project-context contract (static/project-context.js, docs/architecture/navigation/07-project-context-contract.md).

The contract is exercised in isolation in a Node vm with a DOM stub (tests/js/project_context_harness.js) — no
browser and no consuming page — plus source-level guards that the topbar owner is wired through it and that the
script loads before portal.js. Skipped when node is not installed.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


@pytest.fixture(scope="module")
def pc():
    if NODE is None:
        pytest.skip("node is not installed")
    res = subprocess.run([NODE, os.path.join(ROOT, "tests", "js", "project_context_harness.js"), ROOT],
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


@needs_node
@pytest.mark.parametrize("rel", ["static/project-context.js", "tests/js/project_context_harness.js"])
def test_script_passes_node_check(rel):
    res = subprocess.run([NODE, "--check", os.path.join(ROOT, rel)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_read_and_write(pc):
    assert pc["initialGet"] is None  # "All projects"
    assert pc["afterSet"] == {"get": 22, "selectValue": "22"}


def test_notify_payload_event_and_subscriber_agree(pc):
    assert pc["firstNotify"] == {"projectId": 22, "previousProjectId": None, "source": "test"}
    assert pc["eventMatchesSubscriber"] is True


def test_no_duplicate_notifications(pc):
    assert pc["dupSuppressed"] is True
    assert pc["restoreAfterNewSilent"] is True  # product-shell restoring the value after "+ New project…"
    assert pc["syncIdempotent"] is True


def test_direct_user_change_on_the_select_notifies(pc):
    assert pc["userPick"] == {"projectId": 33, "previousProjectId": 22, "source": "topbar"}
    assert pc["allProjects"] == {"get": None, "detail": {"projectId": None, "previousProjectId": 33, "source": "topbar"}}
    assert pc["newActionIgnored"] is True


def test_unsubscribe_and_subscriber_isolation(pc):
    assert pc["unsubscribed"] is True
    assert pc["throwingSubscriberIsolated"] is True


def test_invalid_reference_falls_back_to_first_visible(pc):
    assert pc["invalidSetApplied"] == 11 and pc["invalidSetSelect"] == "11"
    assert pc["junkSet"] is None
    assert pc["visibleIds"] == [11, 22, 33]


def test_precedence_topbar_then_remembered_then_first_visible(pc):
    assert pc["resolve"] == {
        "topbarWins": 22, "topbarInvalidUsesRemembered": 33, "bothInvalidUsesFirst": 11,
        "nothingSetUsesFirst": 11, "noneVisible": None, "stringIds": 22,
    }
    assert pc["validate"] == {"ok": 22, "missing": None, "junk": None, "negative": None, "none": None}
    assert pc["resolveLiveNoOptions"] is None


def test_persistence_is_per_user_and_ids_only(pc):
    assert pc["noUserNoPersist"] == 0  # no signed-in identity -> nothing stored
    assert pc["persistKey"] == ["qava.projectContext.u7"]
    assert pc["persistValue"] == "22" and pc["rememberedSameUser"] == 22
    assert pc["storesOnlyIds"] is True
    assert pc["rememberedOtherUser"] is None  # a second account never inherits the first's choice
    assert pc["allProjectsClearsMemory"] is False


def test_auth_reset_notifies_null(pc):
    assert pc["authResetDetail"] == {"projectId": None, "previousProjectId": 22, "source": "auth"}


def test_blocked_storage_and_missing_select_still_work(pc):
    assert pc["blockedStorage"] == {"set": 22, "get": 22, "remembered": None}
    assert pc["noSelect"] == {"set": 5, "get": 5, "notified": 1, "frozen": True}


def test_loaded_before_portal_js():
    html = _read("static/index.html")
    pc_at = html.find('<script src="/project-context.js?v=')
    portal_at = html.find('<script src="/portal.js?v=')
    assert 0 < pc_at < portal_at


def test_topbar_owner_writes_through_the_contract():
    shell = _read("static/pages/product-shell.js")
    init = shell[shell.index("async function productShellInit"):shell.index("function productCommandOpen")]
    assert "_productShellSelectProject(" in init
    assert not re.search(r"select\.value\s*=(?!=)", init)  # no direct writes left in the owner
    assert "QavaProjectContext.reset(" in _read("static/portal.js")
    assert "location" not in _read("static/project-context.js")  # never puts the project in a URL
