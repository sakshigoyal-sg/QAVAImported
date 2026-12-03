"""Structural guardrails for the production Release Assurance workspace.

These tests deliberately avoid browser or database dependencies. They protect
the shared journey and the honest customer-facing labels that connect the
three existing production surfaces.
"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
SHELL = (ROOT / "static" / "pages" / "product-shell.js").read_text(encoding="utf-8")


def test_three_assurance_surfaces_share_the_journey_shell():
    # Since navigation Stage A the bar is rendered by QavaUI.renderBreadcrumb
    # into one mount per surface (see tests/test_shared_breadcrumb.py).
    assert INDEX.count('class="assurance-journey-mount"') == 3
    assert 'id="page-platform-intel" class="page hidden assurance-page"' in INDEX
    assert 'id="page-taxonomy-coverage" class="page hidden assurance-page"' in INDEX
    assert 'id="page-automation" class="page hidden assurance-page"' in INDEX


def test_navigation_uses_customer_facing_workspace_names():
    assert "Release Command Centre" in INDEX
    assert "Business Process Coverage" in INDEX
    assert "Release coverage and comparison" in INDEX


def test_release_workspace_explains_customer_impact_boundary():
    assert "Customer applicability is established separately through Impact Analysis" in INDEX
    assert "Analyse customer impact" in INDEX


def test_coverage_workspace_keeps_unassessed_distinct_from_gap():
    assert "without treating unassessed scope as a gap" in INDEX
    assert "Missing assessment and confirmed coverage gaps remain separate" in INDEX


def test_shared_assurance_styles_include_responsive_and_focus_states():
    assert ".assurance-page" in CSS
    assert ".qv-steps button:focus-visible" in CSS
    assert "@media (max-width: 1060px)" in CSS
    assert "@media (max-width: 680px)" in CSS
    assert "width: calc(100% - var(--sidebar-w))" in CSS


def test_every_page_is_supported_by_the_shared_product_shell():
    assert 'id="product-topbar"' in INDEX
    assert 'id="product-command-overlay"' in INDEX
    assert 'pages/product-shell.js' in INDEX
    for page in ("projects", "impact", "testgen", "config", "fdd", "copilot", "kb", "platform-dash", "history"):
        assert f'{page}:' in SHELL or f'"{page}":' in SHELL


def test_sidebar_is_grouped_by_customer_workflow():
    # Workspace navigation (2026-11-29): Projects, then collapsible workspaces.
    assert 'data-page="projects"' in INDEX
    for sid, label in (("release-validation", "Release Validation"), ("implementation", "Implementation"),
                       ("automation", "Automation"), ("knowledge", "Knowledge"), ("administration", "Administration")):
        assert f'data-section="{sid}"' in INDEX and f"<span>{label}</span>" in INDEX, sid


def test_command_palette_uses_visible_authorized_navigation_only():
    assert '.nav-item[data-page]:not(.hidden)' in SHELL
    assert "visiblePages.has(command[2])" in SHELL


def test_product_shell_initializes_after_feature_scoped_landing_navigation():
    portal = (ROOT / "static" / "portal.js").read_text(encoding="utf-8")
    auth_success = portal.split("function _onAuthSuccess", 1)[1].split("function _hasApproveAutomationRole", 1)[0]
    assert auth_success.index("_applyFeatureScope(user)") < auth_success.index("productShellInit(user)")
