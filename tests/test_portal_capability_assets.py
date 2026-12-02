"""Exercise extracted portal capabilities against an isolated real app and browser."""
import asyncio

import pytest

from test_automation_studio_ui import HAVE_PW, _user, qava  # noqa: F401

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(not HAVE_PW, reason="playwright not installed"),
]


async def test_estimate_from_portal_and_select_workbook(qava):
    _, token = await _user("project_admin")
    await asyncio.to_thread(_run_capabilities, qava, token)


def _run_capabilities(base, token):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(accept_downloads=True)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script(f"sessionStorage.setItem('portal_token', {token!r})")
        page.goto(base + "/app")
        expect(page.locator("#auth-overlay")).to_be_hidden(timeout=20_000)
        page.evaluate("() => { navigateTo('est'); estInit(); }")

        module = page.locator('#est-module-selector input[data-l1="Purchasing"]')
        module.check(timeout=20_000)
        def add_display_text(route):
            response = route.fetch()
            data = response.json()
            data["combined"]["team_composition"][0].update(
                role="<b>Analyst</b>", count="<b>2</b>", utilization="<b>50%</b>",
            )
            route.fulfill(response=response, json=data)

        page.route("**/api/estimation/calculate", add_display_text)
        page.locator("#est-calculate-btn").click()
        expect(page.locator("#est-state-results")).to_be_visible(timeout=20_000)
        expect(page.locator("#est-metric-scripts")).not_to_have_text("—")
        sit = page.locator("#est-panel-sit .est-phase-table")
        expect(sit).to_be_visible()
        assert sit.locator("th").first.evaluate("(el) => getComputedStyle(el).backgroundColor") == "rgb(252, 248, 241)"
        expect(sit.locator(".est-phase-number").first).to_have_css("text-align", "right")
        team = page.locator("#est-team-table")
        expect(team.get_by_role("cell", name="<b>Analyst</b>")).to_be_visible()
        expect(team.get_by_role("cell", name="<b>2</b>")).to_be_visible()
        expect(team.get_by_role("cell", name="<b>50%</b>")).to_be_visible()
        with page.expect_download() as download:
            page.get_by_role("button", name="Download Excel").click()
        assert download.value.suggested_filename.endswith(".xlsx")

        page.evaluate("() => navigateTo('config')")
        page.locator("#cr-file-input").set_input_files({
            "name": "isolated.xlsx", "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "buffer": b"fixture-selection-only",
        })
        expect(page.locator("#cr-file-info")).to_contain_text("isolated.xlsx")
        expect(page.locator("#cr-review-btn")).to_be_enabled()
        assert not errors, errors
        browser.close()
