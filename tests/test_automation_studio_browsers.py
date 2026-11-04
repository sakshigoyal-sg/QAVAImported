"""Browser compatibility of the QAVA execution runtime.

One recorded business flow (sign in through the built-in component, an
Oracle-Fusion-style list of values, a select, a data-changing Submit, two
verifications) is executed by the real worker in each browser the runtime
supports, against the local fixture app (not Oracle Fusion). A browser that is
not installed on this machine is SKIPPED with the reason, never reported as
supported.
"""
import pytest

from core.automation_studio import store
from test_automation_studio_e2e import (RECORDED, _client, _drain, _explain, _isolated, _setup,  # noqa: F401
                                        _sign_in_component, _sign_in_node, fixture_url)

pytestmark = pytest.mark.anyio
try:
    from playwright.sync_api import sync_playwright
    HAVE_PW = True
except ImportError:
    HAVE_PW = False

BROWSERS = ["chromium", "firefox", "webkit", "msedge", "chrome"]
_AVAILABLE = {}


def _available(name):
    if name not in _AVAILABLE:
        if not HAVE_PW:
            _AVAILABLE[name] = "playwright not installed"
        else:
            try:
                with sync_playwright() as pw:
                    kind = "chromium" if name in ("msedge", "chrome") else name
                    kw = {"channel": name} if name in ("msedge", "chrome") else {}
                    getattr(pw, kind).launch(**kw).close()
                _AVAILABLE[name] = ""
            except Exception as e:
                _AVAILABLE[name] = f"{name} is not installed or cannot start here: {str(e).splitlines()[0][:160]}"
    return _AVAILABLE[name]


@pytest.mark.parametrize("browser", BROWSERS)
async def test_recorded_business_flow_runs_in(browser, fixture_url):
    import asyncio
    why = await asyncio.to_thread(_available, browser)
    if why:
        pytest.skip(why)
    owner, h, p, base, env = await _setup(fixture_url)
    async with _client() as c:
        s = (await c.post(base + "/recorder/sessions", headers=h, json={"environment_id": env["id"]})).json()
        tok = {"Authorization": "Bearer " + (await c.post("/api/studio/recorder/claim", json={"pairing_code": s["pairing_code"]})).json()["token"]}
        await c.post("/api/studio/recorder/events", headers=tok, json={"events": RECORDED(fixture_url)})
        t = (await c.post(base + f"/recorder/sessions/{s['id']}/finish", headers=h, json={"name": f"Invoice on {browser}"})).json()["test"]
        comp = await _sign_in_component(c, base, h)
        d = t["definition"]
        d["nodes"].insert(0, _sign_in_node(comp["id"]))
        await c.post(base + f"/tests/{t['id']}/versions", headers=h, json={"definition": d, "change_note": "sign in"})
        run = (await c.post(base + f"/tests/{t['id']}/run", headers=h, json={"environment_id": env["id"], "browser": browser})).json()["run"]
        assert run["browser"] == browser
    assert await _drain() == ["PASSED"], _explain(p["id"], run["id"])
    steps = store.list_run_steps(p["id"], run["id"])
    assert sum(1 for x in steps if x["is_assertion"] and x["status"] == "PASSED") == 2
    assert any(x["screenshot"] for x in steps)
    assert store.get_run(p["id"], run["id"])["summary"]["browser"] == browser
