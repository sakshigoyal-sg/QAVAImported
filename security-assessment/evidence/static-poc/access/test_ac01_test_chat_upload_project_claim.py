"""AC-01: /api/test-chat/upload stores a client-supplied project_id on a new chat
session without any visibility check; /api/test-chat/message then grounds that
session in the victim project's KB scope."""
import pytest

import app as app_module
import core.database as _database
from _poc_common import client, iso, project, user  # noqa: F401

pytestmark = pytest.mark.anyio


async def test_attacker_binds_chat_session_to_foreign_project(monkeypatch):
    attacker, ha = await user("analyst")
    victim, _ = await user("project_admin")
    pb = await project(victim, "Victim project", "Victim Client")

    async def fake_extract(parsed):          # no LLM
        return {"business_processes": [{"id": "BP1", "name": "Procure to Pay"}], "functional_requirements": []}
    monkeypatch.setattr(app_module, "_test_chat_extract_with_fallback", fake_extract)

    async with client() as c:
        r = await c.post("/api/test-chat/upload", headers=ha, data={"project_id": str(pb["id"])},
                         files={"file": ("reqs.csv", b"Requirement,Detail\nR1,Pay invoices\n", "text/csv")})
    assert r.status_code == 200, r.text            # no 403/404 for a project the attacker cannot see
    sid = r.json()["session_id"]
    sess = [s for s in await _database.get_chat_sessions(attacker["id"]) if s["id"] == sid][0]
    assert sess["project_id"] == pb["id"]           # attacker-owned session bound to victim project

    # The next turn runs project-scoped generation/KB grounding with the victim's project id.
    captured = {}
    monkeypatch.setattr(app_module, "_test_chat_resolve_provider", lambda: (None, "anthropic", "m"))
    import core.chat_router as cr
    monkeypatch.setattr(cr, "classify_intent", lambda *a, **k: {"action": "generate_all"})
    import core.chat_test_generator as ctg

    def fake_generate_for_scope(c, p, m, inventory, project_cfg, **kw):
        captured["project_cfg"] = project_cfg
        return {"ok": True, "tcs": []}
    monkeypatch.setattr(ctg, "generate_for_scope", fake_generate_for_scope)

    async def direct(fn):
        return fn(None, "anthropic", "m")
    monkeypatch.setattr(app_module, "_test_chat_generate_with_fallback", direct)

    async with client() as c:
        r2 = await c.post("/api/test-chat/message", headers=ha, json={"session_id": sid, "message": "generate all"})
    assert r2.status_code == 200, r2.text
    assert captured["project_cfg"]["project_id"] == pb["id"]   # KB grounding scoped to the VICTIM project


async def test_control_message_route_does_check(monkeypatch):
    """The sibling /message route (no session yet) refuses the same claim."""
    attacker, ha = await user("analyst")
    victim, _ = await user("project_admin")
    pb = await project(victim)
    async with client() as c:
        r = await c.post("/api/test-chat/message", headers=ha, json={"project_id": pb["id"], "message": "hi"})
    assert r.status_code == 404
