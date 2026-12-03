"""Guard dependency parity across portal and separately shipped Studio agent."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _pinned_version(path, package):
    pattern = rf"^{re.escape(package)}==([^ #\s]+)"
    versions = re.findall(pattern, (ROOT / path).read_text(encoding="utf-8"), re.MULTILINE)
    assert len(versions) == 1, (path, package, versions)
    return versions[0]


def test_shared_runtime_pins_match():
    for package in ("httpx", "defusedxml"):
        assert _pinned_version("requirements.txt", package) == _pinned_version("requirements-worker.txt", package)


def test_agent_container_browser_revision_matches_playwright_pin():
    version = _pinned_version("requirements-worker.txt", "playwright")
    dockerfile = (ROOT / "Dockerfile.agent").read_text(encoding="utf-8")
    assert re.search(rf"^FROM mcr\.microsoft\.com/playwright/python:v{re.escape(version)}-\S+$", dockerfile, re.MULTILINE)
