"""Pure-function checks: no browser, no credentials, no network.

These guard the parsing and URL logic the browser tests lean on, so a broken
regex fails here in milliseconds instead of as a mysterious UI timeout.
"""

from __future__ import annotations

import pytest

from jira_testkit import apps
from jira_testkit.api import adf_text
from jira_testkit.config import Settings
from jira_testkit.plugin_scriptrunner import COUNT, ISSUE_KEY


# ------------------------------------------------------------------- parsing
@pytest.mark.parametrize(
    ("text", "expected"),
    [("1-67 of 67", (67, 67)), ("1,234 of 5,678", (1234, 5678)), ("no counts here", None)],
)
def test_result_count_pattern(text: str, expected: tuple[int, int] | None):
    m = COUNT.search(text)
    parsed = None if m is None else (int(m.group(1).replace(",", "")), int(m.group(2).replace(",", "")))
    assert parsed == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("LOC-67", "LOC-67"),
        ("key ABC-1 summary", "ABC-1"),
        ("MY_PROJ_2-341 reported", "MY_PROJ_2-341"),
        ("no key here", None),
    ],
)
def test_issue_key_pattern(text: str, expected: str | None):
    m = ISSUE_KEY.search(text)
    assert (m.group(1) if m else None) == expected


def test_adf_flattens_to_text():
    doc = {
        "type": "doc",
        "version": 1,
        "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": "first line"}]},
            {"type": "paragraph", "content": [{"type": "text", "text": "second line"}]},
        ],
    }
    flat = adf_text(doc)
    assert "first line" in flat and "second line" in flat
    assert adf_text("already a string") == "already a string"


# ---------------------------------------------------------------- app paths
def test_view_urls_appends_and_deduplicates():
    base = "/jira/apps/app-id/module-key"
    assert apps.view_urls(base, ("jql-search-view",)) == [f"{base}/jql-search-view"]
    assert apps.view_urls(base, ()) == [base]
    # an already-suffixed path must not double the view segment
    suffixed = f"{base}/jql-search-view"
    assert apps.view_urls(suffixed, ("jql-search-view",)) == [suffixed]


def test_configured_targets_multi_and_single():
    multi = Settings(apps="ScriptRunner=/jira/apps/a/b;Checklists=/jira/apps/c/d", app_views=("v",))
    targets = apps.configured_targets(multi)
    assert [t.name for t in targets] == ["ScriptRunner", "Checklists"]
    assert targets[0].urls() == ["/jira/apps/a/b/v"]

    single = Settings(apps="", app_name="ScriptRunner", app_path="/jira/apps/x/y", app_views=("v",))
    one = apps.configured_targets(single)
    assert len(one) == 1 and one[0].path == "/jira/apps/x/y"

    unset = Settings(apps="", app_name="ScriptRunner", app_path="", app_views=("v",))
    assert apps.configured_targets(unset)[0].is_configured is False


# --------------------------------------------------- forge error detection
@pytest.mark.parametrize(
    ("body", "broken"),
    [
        ("ScriptRunner for Jira Cloud\n404: Error\nAn error occurred", True),
        ("Something went wrong", True),
        # "no longer available" is a Jira-level message, not the frame's error shell
        ("no longer available", False),
        ("ScriptRunner Enhanced Search\nJQL Sync Status\n100%\n1-67 of 67", False),
        ("Rate limits\nQueries\nFunctions", False),
    ],
)
def test_in_app_error_detection(body: str, broken: bool):
    assert apps.has_in_app_error(body) is broken


def test_sidebar_app_path_extraction():
    assert apps.APP_TESTID.match("NAV4_app_/jira/apps/app-id/module-key/jql-search-view").group("path") == (
        "/jira/apps/app-id/module-key/jql-search-view"
    )
    assert apps.APP_TESTID.match("NAV4_proj_LOC") is None
