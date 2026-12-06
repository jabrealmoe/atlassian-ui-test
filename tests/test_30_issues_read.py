"""Reading issues in the UI, cross-checked against the REST API."""

from __future__ import annotations

import pytest

from jira_testkit import selectors as S
from jira_testkit.api import adf_text
from jira_testkit.diagnostics import settle

pytestmark = [pytest.mark.auth, pytest.mark.api, pytest.mark.read]


def test_issue_summary_matches_api(ui, api, issue):
    key, marker = issue
    expected = api.issue(key)["fields"]["summary"]
    page = ui.issue.open(key)
    assert page.summary() == expected, f"UI summary {page.summary()!r} != API {expected!r}"


def test_issue_status_matches_api(ui, api, issue):
    key, _ = issue
    expected = api.issue(key)["fields"]["status"]["name"]
    page = ui.issue.open(key)
    assert expected.lower() in page.status().lower(), f"UI status {page.status()!r} != API {expected!r}"


def test_issue_description_renders_adf(ui, api, factory):
    key, marker = factory("desc", description="First line of the description body.")
    page = ui.issue.open(key)
    body = page.description()
    assert "First line of the description body." in body, f"description not rendered: {body!r}"
    api_desc = adf_text(api.issue(key)["fields"].get("description"))
    assert "First line of the description body." in api_desc


def test_issue_key_breadcrumb_shows_key(ui, issue):
    key, _ = issue
    page = ui.issue.open(key)
    text = S.first(page.page, "issue_key_breadcrumb", 15000).inner_text()
    assert key in text or key in page.url, f"{key} not surfaced in breadcrumb: {text!r}"


def test_reload_keeps_issue_context(ui, issue):
    key, marker = issue
    page = ui.issue.open(key)
    before = page.summary()
    page.page.reload(wait_until="domcontentloaded")
    settle(page.page)
    assert page.summary() == before, "summary changed after reload"
    assert key in page.url


def test_comments_tab_lists_api_comment(ui, api, issue):
    key, _ = issue
    text = "Comment created through the REST API."
    api.add_comment(key, text)
    page = ui.issue.open(key)
    page.open_tab("comments")
    bodies = page.comment_bodies()
    assert any("Comment created through the REST API." in b for b in bodies), f"comment not shown: {bodies}"


def test_missing_issue_shows_not_found(ui, project_key):
    ui.page.goto(f"{ui.settings.base_url}/browse/{project_key}-999999", wait_until="domcontentloaded")
    settle(ui.page)
    body = ui.page.locator("body").inner_text().lower()
    assert any(
        s in body
        for s in ("not found", "doesn't exist", "does not exist", "no longer available", "can't be found")
    ), f"missing issue produced no not-found state (url={ui.page.url})"


def test_issue_activity_tab_renders(ui, issue):
    key, _ = issue
    page = ui.issue.open(key)
    page.open_tab("history")
    assert S.present(page.page, "issue_activity"), "activity panel did not render on the History tab"
