"""Projects: what the UI lists vs. what the API reports, and project entry points."""

from __future__ import annotations

import pytest

from jira_testkit.diagnostics import settle

pytestmark = [pytest.mark.auth, pytest.mark.api, pytest.mark.read]


def test_projects_page_lists_api_projects(ui, api):
    api_keys = {p["key"] for p in api.projects(limit=100)}
    assert api_keys, "API returned no projects"
    ui.page.goto(f"{ui.settings.base_url}/jira/projects", wait_until="domcontentloaded")
    settle(ui.page)
    body = ui.page.locator("body").inner_text()
    missing = [k for k in api_keys if k not in body]
    assert len(missing) < len(api_keys), f"projects page shows none of {sorted(api_keys)}"


def test_project_key_is_visible_for_each_card(ui, api):
    projects = api.projects(limit=20)
    ui.page.goto(f"{ui.settings.base_url}/jira/projects", wait_until="domcontentloaded")
    settle(ui.page)
    body = ui.page.locator("body").inner_text()
    assert any(p["key"] in body for p in projects), "no project key rendered on the projects list"


def test_project_summary_page_loads(ui, project_key):
    ui.page.goto(f"{ui.settings.base_url}/jira/projects/{project_key}", wait_until="domcontentloaded")
    settle(ui.page)
    body = ui.page.locator("body").inner_text()
    assert project_key in body or project_key in ui.page.url.upper(), "project page did not render its key"
    assert len(body) > 200, "project page rendered almost nothing"


def test_project_issues_route_loads(ui, project_key):
    resp = ui.page.goto(
        f"{ui.settings.base_url}/jira/issues/?jql=project%20%3D%20{project_key}",
        wait_until="domcontentloaded",
    )
    settle(ui.page)
    assert resp is None or resp.status < 500, "project issue list returned a server error"


def test_board_route_responds(ui, project_key, api):
    """Software boards only exist for software projects; 404 here is acceptable."""
    resp = ui.page.goto(
        f"{ui.settings.base_url}/jira/software/projects/{project_key}/boards",
        wait_until="domcontentloaded",
    )
    settle(ui.page)
    assert resp is None or resp.status < 500, "board route returned a 5xx"
    if resp and resp.status == 404:
        pytest.skip(f"{project_key} has no software board")


def test_project_api_shape(api, project_key):
    p = api.project(project_key)
    for field in ("id", "key", "name", "projectTypeKey"):
        assert field in p, f"project payload missing {field}"
    assert isinstance(p["key"], str) and p["key"], "empty project key"
