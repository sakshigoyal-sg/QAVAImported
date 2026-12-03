"""Installation/readiness check for the bundled managed-browser runtime."""

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Dict


def check_browser_runtime() -> Dict[str, object]:
    from playwright.sync_api import sync_playwright

    with TemporaryDirectory(prefix="fusion-studio-browser-") as tmp:
        screenshot = Path(tmp) / "smoke.png"
        with sync_playwright() as runtime:
            browser = runtime.chromium.launch(headless=True)
            page = browser.new_page()
            markup = (
                '<label>Supplier<input aria-label="Supplier"></label>'
                "<button>Submit</button><output></output>"
                '<script>document.querySelector("button").onclick=()=>'
                'document.querySelector("output").textContent="Saved"</script>'
            )
            page.set_content(markup)
            page.get_by_label("Supplier").fill("Synthetic Supplier")
            page.get_by_role("button", name="Submit").click()
            passed = page.locator("output").text_content() == "Saved"
            page.screenshot(path=str(screenshot))
            result = {
                "ready": passed and screenshot.exists(),
                "browser": runtime.chromium.name,
                "browser_version": browser.version,
                "accessibility_locator": "label+role",
                "screenshot_capture": screenshot.exists(),
            }
            browser.close()
            return result


if __name__ == "__main__":
    print(check_browser_runtime())
