"""Ambiguous locators: the matches are offered as anchored choices a person can pick from.

Real Chromium against a static page (no network). The driver never chooses between matches;
each offered option must match exactly one element on the live page.
"""
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("playwright.sync_api")

from core.automation_studio.playwright_driver import PlaywrightDriver  # noqa: E402

PAGE = """<!doctype html><html><body>
<section aria-label="Plan A"><h2>Plan A</h2><a href="#a">Get started</a></section>
<section aria-label="Plan B"><h2>Plan B</h2><a href="#b">Get started</a></section>
<section aria-label="Plan C"><h2>Plan C</h2><a href="#c">Get started</a></section>
</body></html>"""

SITE = """<!doctype html><html><body style="margin:0">
<header data-testid="site-header"><nav><ul><li><a href="/p">Pricing</a></li><li><a href="/x">Products</a></li></ul></nav></header>
<div style="height:300px"><div><h2>Get insights from your target market in days</h2><div><a href="#1">Get started</a></div></div></div>
<div style="height:1500px"></div>
<div><div><p>Pick a plan that fits</p><div><a href="#2">Get started</a></div></div></div>
<div style="height:1500px"></div>
<div><div><h2>Ready to start using data-driven insight</h2><div><a href="#3">Get started</a></div></div></div>
<div style="height:600px"></div>
<footer data-testid="site-footer"><div role="region"><a href="/p">Pricing</a></div></footer>
</body></html>"""

FLAT = """<!doctype html><html><body><a href="#1">Get started</a><a href="#2">Get started</a></body></html>"""


@pytest.fixture()
def driver(tmp_path: Path):
    d = PlaywrightDriver(base_url="http://127.0.0.1:9", allowed_hosts=["127.0.0.1"], evidence_dir=tmp_path,
                         headless=True)
    yield d
    d.close()


def test_each_offered_option_matches_exactly_one_element(driver, tmp_path):
    driver.page.set_content(PAGE)
    amb = {"strategy": "role", "value": "link:Get started"}
    pick = driver._pick_options(SimpleNamespace(frame_path=""), amb)
    assert pick and len(pick["options"]) == 3
    anchors = sorted(o["anchor"] for o in pick["options"])
    assert anchors == ['in the region "Plan A"', 'in the region "Plan B"', 'in the region "Plan C"']
    for o in pick["options"]:
        assert o["candidate"]["strategy"] == "landmark"
        assert driver._locator(o["candidate"], driver.page).count() == 1
    assert (tmp_path / pick["screenshot"]).exists()


def test_matches_without_any_anchor_are_offered_by_position_and_guarded(driver):
    driver.page.set_content(FLAT)
    amb = {"strategy": "role", "value": "link:Get started"}
    pick = driver._pick_options(SimpleNamespace(frame_path=""), amb)
    assert [o["candidate"]["value"] for o in pick["options"]] == ["link:Get started::0/2", "link:Get started::1/2"]
    assert pick["options"][1]["anchor"] == "2nd of 2"
    # the position only holds while the page has exactly that many: otherwise nothing matches (no silent pick)
    nth = pick["options"][0]["candidate"]
    assert driver._locator(nth, driver.page).count() == 1
    driver.page.evaluate("() => document.body.insertAdjacentHTML('beforeend', '<a href=\"#3\">Get started</a>')")
    assert driver._locator(nth, driver.page).count() == 0


def test_a_real_site_shape_header_testid_unnamed_nav_footer_and_plain_div_repeats(driver):
    """The structure that defeated the first version: no accessible names, no roles on the repeats."""
    driver.page.set_content(SITE)
    pricing = driver._pick_options(SimpleNamespace(frame_path=""), {"strategy": "role", "value": "link:Pricing"})
    got = {o["candidate"]["value"] for o in pricing["options"]}
    assert "navigation::link:Pricing" in got or '[data-testid="site-header"]::link:Pricing' in got
    assert len(pricing["options"]) == 2
    for o in pricing["options"]:
        assert driver._locator(o["candidate"], driver.page).count() == 1
    started = driver._pick_options(SimpleNamespace(frame_path=""), {"strategy": "role", "value": "link:Get started"})
    assert [o["candidate"]["strategy"] for o in started["options"]] == ["nth", "nth", "nth"]
    assert [o["candidate"]["value"] for o in started["options"]] == [f"link:Get started::{i}/3" for i in range(3)]
    assert started["options"][0]["anchor"] == "1st of 3" and started["options"][0]["near"].startswith("Get insights")
    assert started["page"]["height"] > 3000 and started["full_page"] and all(o["rect"] for o in started["options"])


def test_the_numbers_are_drawn_down_a_long_page(driver, tmp_path):
    from PIL import Image
    driver.page.set_content(SITE)
    pick = driver._pick_options(SimpleNamespace(frame_path=""), {"strategy": "role", "value": "link:Get started"})
    w, h = Image.open(tmp_path / pick["screenshot"]).size
    assert h > 3000, (w, h)        # the whole page, not just the first screen


def test_within_rejects_anything_but_a_test_id_or_id(driver):
    import pytest as _p
    driver.page.set_content(SITE)
    ok = {"strategy": "within", "value": '[data-testid="site-header"]::link:Pricing'}
    assert driver._locator(ok, driver.page).count() == 1
    with _p.raises(RuntimeError):
        driver._locator({"strategy": "within", "value": "div > a::link:Pricing"}, driver.page)


def test_overlay_is_removed_after_the_screenshot(driver):
    driver.page.set_content(PAGE)
    driver._pick_options(SimpleNamespace(frame_path=""), {"strategy": "role", "value": "link:Get started"})
    assert driver.page.evaluate("() => !document.getElementById('qava-pick-overlay')")


# ── text that the recorder saw with a space but the page has no space (two neighbouring elements) ──

COST = """<!doctype html><html><body><div class="row" style="display:flex;justify-content:space-between;width:400px">
<span>Estimated cost</span><span>₹95,000</span></div><div id="other"><span>Subtotal</span><span>₹95,000</span></div></body></html>"""


def test_text_and_names_match_across_neighbouring_elements(driver):
    from core.automation_studio.playwright_driver import _matches
    driver.page.set_content(COST)
    exact = {"strategy": "text", "value": "Estimated cost ₹95,000"}
    assert driver._locator(exact, driver.page).count() == 1          # was 0: the page text has no space between them
    assert driver._locator({"strategy": "text_contains", "value": "Estimated cost"}, driver.page).count() == 1
    assert driver._locator({"strategy": "text", "value": "Missing text here"}, driver.page).count() == 0
    # what the check compares: the page has a line break where the recording has a space
    shown = driver.page.locator(".row").inner_text()
    assert _matches(shown, "Estimated cost ₹95,000", "equals") and _matches(shown, "Estimated cost", "contains")
    assert not _matches(shown, "Estimated cost ₹96,000", "equals")


# ── live pick: the driver turns a click into a locator that finds only that element ──

def test_live_pick_returns_a_locator_for_exactly_the_clicked_element(driver):
    driver.page.set_content(PAGE)
    box = driver.page.locator("section[aria-label='Plan B'] a").bounding_box()
    res = driver.live_pick(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    assert res["option"]["candidate"] == {"strategy": "landmark", "value": "region:Plan B::link:Get started"}
    assert res["option"]["anchor"] == 'in the region "Plan B"'


def test_live_pick_without_structure_uses_position_and_refuses_what_it_should_not_offer(driver):
    driver.page.set_content(FLAT)
    box = driver.page.locator("a").first.bounding_box()
    res = driver.live_pick(box["x"] + 2, box["y"] + 2)
    assert res["option"]["candidate"]["value"] == "link:Get started::0/2"   # no structure: position, guarded
    driver.page.set_content('<input type="password" aria-label="Password" style="position:absolute;left:10px;top:10px">')
    assert "Password" in driver.live_pick(20, 20)["error"]              # never offered
    driver.page.set_content("<p style='margin:0'>&nbsp;</p>")
    assert "error" in driver.live_pick(900, 600)                        # nothing there / nothing usable


def test_live_snapshot_is_the_whole_page_and_a_click_far_down_it_works(driver, tmp_path):
    driver.page.set_content(SITE)
    snap = driver.live_snapshot()
    assert (tmp_path / snap["screenshot"]).exists()
    assert snap["full_page"] and snap["page"]["height"] > 3000
    # a point near the 3rd "Get started", far below the first screen, in page coordinates
    box = driver.page.locator("a", has_text="Get started").nth(2).bounding_box()
    y = box["y"] + driver.page.evaluate("() => window.scrollY") + 5
    res = driver.live_pick(box["x"] + 5, y)
    assert res["option"]["candidate"]["value"] == "link:Get started::2/3", res


# ── end to end: a failed run, the live window, a click, a new draft version ──

import json  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402

from test_automation_studio_ui import HAVE_PW, _api, _user, fixture_url, qava  # noqa: E402,F401

from core.automation_studio import store, worker  # noqa: E402
from core.database import create_project  # noqa: E402


@pytest.mark.skipif(not HAVE_PW, reason="playwright not installed")
@pytest.mark.anyio
async def test_pick_on_the_live_page_end_to_end(qava, fixture_url, monkeypatch):
    monkeypatch.setattr(worker, "LIVE_PICK_SECONDS", 30)
    owner, token = await _user("project_admin")
    proj = await create_project(owner["id"], "Pick", "Client", ["AP"])
    P = f"/api/studio/projects/{proj['id']}"
    defn = {"schema": "qava.flow/1", "application": "generic_web", "parameters": [], "nodes": [
        {"id": "a", "type": "step", "action": "navigate", "value": {"kind": "literal", "value": "plans.html"}},
        {"id": "b", "type": "step", "action": "click",
         "target": {"candidates": [{"strategy": "role", "value": "link:Get started"}], "description": "Get started"}}]}
    with _api(qava, token) as c:
        env = c.post(P + "/environments", json={"name": "Fixture", "base_url": fixture_url, "auth_type": "none",
                                                "tier": "TEST"}).json()
        tid = c.post(P + "/tests", json={"name": "Pick", "kind": "test", "application": "generic_web",
                                         "definition": defn}).json()["id"]
        r = c.post(P + f"/tests/{tid}/run", json={"environment_id": env["id"]})
        assert r.status_code in (200, 201, 202), r.text
        rid = r.json().get("id") or r.json()["run"]["id"]
    run = store.claim_next_run("pick-worker", ("local",))
    assert run and run["id"] == rid
    out = []
    th = threading.Thread(target=lambda: out.append(worker.execute_run(run, "pick-worker")), daemon=True)
    th.start()

    def ask(c, body):
        q = c.post(P + f"/runs/{rid}/live-picks", json=body)
        assert q.status_code == 200, q.text
        for _ in range(60):
            res = c.get(P + f"/runs/{rid}/live-picks/{q.json()['id']}").json()
            if res["status"] != "PENDING":
                return res
            time.sleep(0.5)
        raise AssertionError("no answer")

    with _api(qava, token) as c:
        for _ in range(120):                                             # the run fails, then the window opens
            if c.get(P + f"/runs/{rid}/live").json()["open"]:
                break
            time.sleep(0.5)
        else:
            raise AssertionError("the live window never opened")
        steps = store.list_run_steps(proj["id"], rid)
        assert [s["status"] for s in steps] == ["PASSED", "FAILED"] and "Ambiguous" in steps[1]["message"]
        offered = [h for h in c.get(P + "/healing?status=PROPOSED").json()["proposals"] if h["kind"] == "pick_element"]
        assert len(offered) == 1 and len(offered[0]["evidence"]["options"]) == 3

        snap = ask(c, {"kind": "snapshot"})
        assert snap["status"] == "DONE" and snap["result"]["viewport"]["width"] > 0, snap
        miss = ask(c, {"kind": "click", "x": 5, "y": 5})                  # empty corner of the page
        assert miss["status"] == "FAILED" and miss["result"]["error"]
        hit = ask(c, {"kind": "click", "x": 351, "y": 149})               # the link in Plan B
        assert hit["status"] == "DONE", hit
        assert hit["result"]["option"]["candidate"]["value"] == "region:Plan B::link:Get started"
        c.post(P + f"/runs/{rid}/live-picks", json={"kind": "close"})
        th.join(30)
        assert out == ["FAILED"]
        assert c.get(P + f"/runs/{rid}/live").json()["open"] is False
        # the window is gone: a later request is refused, not left waiting
        assert c.post(P + f"/runs/{rid}/live-picks", json={"kind": "snapshot"}).status_code == 409

        # accepting the clicked element creates a new draft version anchored to Plan B
        res = c.post(P + f"/healing/{hit['result']['healing_id']}/accept", json={"option": 0})
        assert res.status_code == 200, res.text
        d = store.get_version(proj["id"], tid)["definition"]
        node = next(n for n in d["nodes"] if n["id"] == "b")
        assert node["target"]["candidates"][0] == {"strategy": "landmark", "value": "region:Plan B::link:Get started"}
        # an option can only be accepted by choosing one
        again = c.post(P + f"/healing/{offered[0]['id']}/accept", json={})
        assert again.status_code == 409
