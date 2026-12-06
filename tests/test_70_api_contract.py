"""REST API contract: payload shapes, status codes, lifecycle and pagination.

No browser involved — these tests protect the contract the UI depends on, so a
breaking API change fails here with a readable diff instead of a flaky UI test.
"""

from __future__ import annotations

import uuid

import pytest

from jira_testkit.api import JiraApi, adf_text

pytestmark = [pytest.mark.api]


# ------------------------------------------------------------------ identity
def test_myself_shape(api: JiraApi):
    me = api.myself()
    for field in ("accountId", "displayName", "active"):
        assert field in me, f"/myself missing {field}"
    assert me["active"] is True, "token belongs to an inactive account"
    assert me.get("emailAddress"), "token response has no emailAddress (privacy setting?)"


def test_server_info_reachable(api: JiraApi):
    status, body = api.request("GET", "/serverInfo", fail=False)
    assert status == 200, f"/serverInfo returned {status}"
    assert body.get("version"), "server info has no version"


def test_fields_include_core_fields(api: JiraApi):
    names = {f["id"]: f["name"] for f in api.fields()}
    assert "summary" in names, "summary field missing from /field"
    assert "status" in names


def test_projects_pagination_is_consistent(api: JiraApi):
    page1 = api.get("/project/search", params={"maxResults": 1, "startAt": 0})
    assert "values" in page1 and "total" in page1
    assert page1["maxResults"] == 1, "server ignored maxResults"
    if page1["total"] > 1:
        page2 = api.get("/project/search", params={"maxResults": 1, "startAt": 1})
        assert page2["values"][0]["key"] != page1["values"][0]["key"], "pagination returned the same row"


# ----------------------------------------------------------------- lifecycle
def test_issue_lifecycle(api: JiraApi, project_key: str, new_issue_type: str):
    marker = f"api-life-{uuid.uuid4().hex[:8]}"
    created = api.create_issue(project_key, f"[{marker}] api lifecycle", new_issue_type, "line one\nline two")
    key = created["key"]
    try:
        assert key.startswith(f"{project_key}-"), f"unexpected key {key}"

        issue = api.issue(key)
        assert issue["fields"]["summary"] == f"[{marker}] api lifecycle"
        assert "line one" in adf_text(issue["fields"]["description"])
        assert issue["fields"]["project"]["key"] == project_key

        status_before = issue["fields"]["status"]["name"]
        api.update_issue(key, {"summary": f"[{marker}] renamed"})
        assert api.issue(key)["fields"]["summary"].endswith("renamed")

        comment = api.add_comment(key, f"hello {marker}")
        assert comment["id"], "comment response has no id"
        assert any(f"hello {marker}" in adf_text(c["body"]) for c in api.comments(key))

        hits = api.search(f'text ~ "{marker}"')["issues"]
        assert key in [h["key"] for h in hits], "issue not found by text search"

        transitions = api.transitions(key)
        assert transitions, "no transitions available on a new issue"
        api.transition(key, transitions[0]["id"])
        assert api.issue(key)["fields"]["status"]["name"] != status_before, "transition had no effect"
    finally:
        assert api.delete_issue(key) == 204, "delete did not return 204"
    status, body = api.request("GET", f"/issue/{key}", fail=False)
    assert status == 404, f"deleted issue still readable ({status})"
    assert body.get("errorMessages"), "404 body has no errorMessages"


def test_create_rejects_missing_summary(api: JiraApi, project_key: str, new_issue_type: str):
    status, body = api.request(
        "POST",
        "/issue",
        data={"fields": {"project": {"key": project_key}, "issuetype": {"name": new_issue_type}}},
        fail=False,
    )
    assert status == 400, f"missing summary returned {status}"
    assert body.get("errors", {}).get("summary") or body.get("errorMessages"), "no field error returned"


def test_create_rejects_unknown_issue_type(api: JiraApi, project_key: str):
    status, body = api.request(
        "POST",
        "/issue",
        data={
            "fields": {
                "project": {"key": project_key},
                "issuetype": {"name": "Definitely Not A Type"},
                "summary": "should fail",
            }
        },
        fail=False,
    )
    assert status == 400, f"bogus issue type returned {status}"


def test_bad_token_is_401(playwright_instance, settings):
    from jira_testkit.api import api_client

    bad, ctx = api_client(playwright_instance, settings, token="definitely-not-a-real-token")
    try:
        status, _ = bad.request("GET", "/myself", fail=False)
        assert status == 401, f"invalid credentials returned {status}"
    finally:
        ctx.dispose()


def test_unknown_issue_404_shape(api: JiraApi, project_key: str):
    status, body = api.request("GET", f"/issue/{project_key}-999999", fail=False)
    assert status == 404
    assert isinstance(body, dict) and (body.get("errorMessages") or body.get("errors")), "empty 404 payload"


def test_invalid_jql_is_400(api: JiraApi):
    status, body = api.request("GET", "/search/jql", params={"jql": "project = AND"}, fail=False)
    if status == 404:  # site without the new endpoint
        status, body = api.request("GET", "/search", params={"jql": "project = AND"}, fail=False)
    assert status == 400, f"invalid JQL returned {status}"
    assert isinstance(body, dict) and body.get("errorMessages"), "invalid JQL returned no errorMessages"


def test_jql_default_page_is_bounded(api: JiraApi, project_key: str):
    body = api.search(f'project = "{project_key}"')
    assert body["maxResults"] <= 100, f"maxResults default {body['maxResults']} is too large"
    assert len(body["issues"]) <= body["maxResults"], "more issues returned than maxResults"


def test_issue_types_endpoint_matches_project(api: JiraApi, project_key: str):
    types = api.issue_types(project_key)
    assert types, f"no issue types for {project_key}"
    assert any("name" in t for t in types), "issue type payloads have no name"
