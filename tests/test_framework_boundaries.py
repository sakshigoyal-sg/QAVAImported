"""Composition contracts for extracted HTTP and portal presentation boundaries."""
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app
from core.auth import get_current_user

ROOT = Path(__file__).resolve().parents[1]
ENDPOINTS = (
    ("GET", "/api/configuration-review/projects", "configuration_review"),
    ("GET", "/api/feature-adoption/releases", "feature_adoption"),
    ("GET", "/api/copilot/projects/{project_id}/configuration-review", "configuration_review"),
    ("POST", "/api/copilot/projects/{project_id}/configuration-review/run", "configuration_review"),
    ("POST", "/api/copilot/projects/{project_id}/configuration-review/export", "configuration_review"),
    ("GET", "/api/copilot/projects/{project_id}/feature-adoption", "feature_adoption"),
)


@pytest.mark.parametrize("method,path,module", ENDPOINTS)
def test_extracted_endpoint_is_mounted_with_shared_auth(method, path, module):
    # FastAPI versions can keep included routers nested in app.routes.
    # Mounted OpenAPI contracts and real HTTP auth both exercise registration.
    router = getattr(app, f"_{module}_router")
    routes = [route for route in router.routes if route.path == path and method in route.methods]
    assert len(routes) == 1
    assert routes[0].endpoint.__module__ == f"core.api_routes.{module}"
    assert get_current_user in [dep.call for dep in routes[0].dependant.dependencies]
    assert method.lower() in app.app.openapi()["paths"][path]
    url = path.format(project_id=1)
    response = TestClient(app.app).request(method, url, json={"reference": "US01"} if method == "POST" else None)
    assert response.status_code == 401


class _PageAssets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.assets = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "link" and attrs.get("rel") == "stylesheet":
            self.assets.append(attrs["href"].split("?", 1)[0])
        elif tag == "script" and "src" in attrs:
            self.assets.append(attrs["src"].split("?", 1)[0])


@pytest.mark.parametrize("page", ["config-review", "feature-adoption"])
def test_extracted_page_loads_its_own_styles_after_the_shared_stylesheet(page):
    parser = _PageAssets()
    parser.feed((ROOT / "static/index.html").read_text(encoding="utf-8"))
    local_stylesheet = f"/pages/{page}.css"
    assert parser.assets.count(local_stylesheet) == 1
    assert parser.assets.index("/style.css") < parser.assets.index(local_stylesheet)
    assert f"/pages/{page}.js" in parser.assets
    css = (ROOT / "static" / local_stylesheet.lstrip("/")).read_text(encoding="utf-8")
    assert f"#page-{page}" in css
    assert f"#page-{page}" not in (ROOT / "static/style.css").read_text(encoding="utf-8")


def test_project_health_and_shared_cards_load_before_portal_consumers():
    parser = _PageAssets()
    parser.feed((ROOT / "static/index.html").read_text(encoding="utf-8"))
    assets = ["/shared-dashboard-cards.js", "/pages/project-health.js", "/portal.js", "/pages/impact-detail.js"]
    assert all(parser.assets.count(asset) == 1 for asset in assets)
    order = [parser.assets.index(asset) for asset in assets]
    assert order == sorted(order)
