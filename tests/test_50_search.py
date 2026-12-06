"""JQL search: correctness, result fidelity, and failure behaviour."""

from __future__ import annotations

import pytest

from jira_testkit import selectors as S

pytestmark = [pytest.mark.auth, pytest.mark.api]

INVALID_JQL_SIGNS = ("unable to parse", "invalid", "expected", "unexpected", "jql query")


def test_jql_key_lookup_returns_exactly_one(ui, issue):
    key, _ = issue
    page = ui.issues.search(f"key = {key}")
    keys = page.row_keys()
    assert key in keys, f"{key} missing from its own JQL result: {keys[:5]}"
    assert len([k for k in keys if k == key]) == 1, "key lookup returned duplicates"


def test_jql_project_scope_is_respected(ui, project_key):
    page = ui.issues.search(f'project = "{project_key}" ORDER BY created DESC')
    keys = page.row_keys()
    assert keys, "project JQL returned no rows for a project with issues"
    foreign = [k for k in keys if not k.startswith(f"{project_key}-")]
    assert not foreign, f"rows outside project {project_key}: {foreign[:5]}"


def test_jql_text_search_finds_marker(ui, issue):
    key, marker = issue
    page = ui.issues.search(f'text ~ "{marker}"')
    assert key in page.row_keys(), f"text search for {marker} did not return {key}"


def test_jql_missing_key_returns_empty_state(ui, project_key):
    page = ui.issues.search(f"key = {project_key}-999999")
    assert page.has_no_results() or not page.row_keys(), "bogus key returned rows"


def test_invalid_jql_shows_error_not_crash(ui):
    page = ui.issues.search("project = AND AND ORDER BY")
    body = page.body().lower()
    assert any(s in body for s in INVALID_JQL_SIGNS), (
        "invalid JQL produced neither results nor an error message"
    )


def test_jql_assignee_current_user(ui, me):
    page = ui.issues.search("assignee = currentUser() ORDER BY updated DESC")
    body = page.body().lower()
    assert not any(s in body for s in INVALID_JQL_SIGNS), "currentUser() was rejected as invalid JQL"


def test_result_row_links_to_issue(ui, issue):
    key, _ = issue
    page = ui.issues.search(f"key = {key}")
    assert S.present(page.page, "issue_search_view") or page.row_keys(), "search view never rendered"
    page.row_keys()
    page.page.locator(f'a[href*="/browse/{key}"]').first.click()
    page.page.wait_for_url(f"**/browse/{key}**", timeout=20000)
    assert key in page.url


def test_search_view_survives_reload(ui, issue):
    key, _ = issue
    url = f'{ui.settings.base_url}/jira/issues/?jql=key%20%3D%20{key}'
    ui.page.goto(url, wait_until="domcontentloaded")
    ui.page.wait_for_timeout(3000)
    ui.page.reload(wait_until="domcontentloaded")
    ui.page.wait_for_timeout(4000)
    assert key in ui.page.locator("body").inner_text(), "JQL results lost after reload (not deep-linkable)"


def test_api_search_matches_ui_search(ui, api, issue, project_key):
    key, marker = issue
    api_hits = api.search(f'text ~ "{marker}"', fields="summary")["issues"]
    ui_keys = ui.issues.search(f'text ~ "{marker}"').row_keys()
    assert keys_of(api_hits) == ui_keys or set(keys_of(api_hits)) == set(ui_keys), (
        f"API {keys_of(api_hits)} != UI {ui_keys}"
    )


def keys_of(issues) -> list[str]:
    return [i["key"] for i in issues]
