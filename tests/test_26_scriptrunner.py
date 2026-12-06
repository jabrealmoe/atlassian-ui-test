"""ScriptRunner Enhanced Search: the JQL field, its '+' helper, and the query budget.

The interesting parts of this plugin are functional, not cosmetic:

* the field carries the "Search with JQL" help text and a '+' button that inserts
  helper functions - both are asserted by their accessible names, not by class names
* a query has a documented ceiling (25 seconds); these tests time real queries
  against it instead of trusting the copy
* results must be real Jira issue keys, and they must be openable

Needs only a saved browser session. Skipped unless `JIRA_APP_NAME`/`JIRA_APPS`
points at ScriptRunner:

    uv run pytest -m app -k scriptrunner -v
    uv run pytest tests/test_26_scriptrunner.py -v
"""

from __future__ import annotations

import re

import pytest

from jira_testkit import apps
from jira_testkit.plugin_scriptrunner import DOCUMENTED_LIMIT_S, EnhancedSearch

pytestmark = [pytest.mark.auth, pytest.mark.app, pytest.mark.read]

SIDEBAR_PROJECT = re.compile(r"^NAV4_proj_([A-Z][A-Z0-9_]+)$")


def scriptrunner_target(settings) -> apps.AppTarget:
    for target in apps.configured_targets(settings):
        if "scriptrunner" in target.name.lower() or "scriptrunner" in target.path.lower():
            if target.is_configured:
                return target
    pytest.skip(
        "ScriptRunner is not configured: set JIRA_APP_NAME/JIRA_APP_PATH (or JIRA_APPS) "
        "- scripts/doctor.py lists the app paths your sidebar exposes"
    )


@pytest.fixture()
def sr(ui, settings) -> EnhancedSearch:
    return EnhancedSearch(ui.page, settings, scriptrunner_target(settings))


@pytest.fixture()
def jql_project(ui, settings) -> str:
    """A project key taken from the Jira sidebar, so no API token is required."""
    ui.page.goto(f"{settings.base_url}/jira/for-you", wait_until="domcontentloaded")
    ui.page.wait_for_timeout(3500)
    testids = ui.page.evaluate(
        "() => Array.from(document.querySelectorAll(\"[data-testid^='NAV4_proj_']\"))"
        ".map(e => e.getAttribute('data-testid'))"
    )
    keys = [m.group(1) for m in (SIDEBAR_PROJECT.match(t or "") for t in testids) if m]
    if not keys:
        pytest.skip("no project visible in the sidebar to scope a JQL query to")
    return keys[0]


# ------------------------------------------------------------------- the field
def test_jql_field_is_present_with_help_text(sr: EnhancedSearch):
    sr.open()
    assert sr.field().is_visible(), "JQL search field is not visible"
    assert "search with jql" in sr.placeholder().lower(), (
        f"field help text changed: placeholder={sr.placeholder()!r}"
    )
    assert sr.field_label(), "the JQL field has no name/label for accessibility"


def test_insert_function_button_sits_beside_the_field(sr: EnhancedSearch):
    sr.open()
    button = sr.insert_function_button()
    assert button.count() > 0, "no '+' (insert function) button next to the JQL field"
    assert button.is_visible(), "the '+' button is present but not visible"

    field_box = sr.field().bounding_box()
    button_box = button.bounding_box()
    assert field_box and button_box, "could not measure field/button positions"
    assert abs(button_box["y"] - field_box["y"]) < max(field_box["height"], 80), (
        "the '+' button is not on the same row as the JQL field"
    )


def test_insert_function_opens_helper_menu(sr: EnhancedSearch):
    sr.open()
    sr.insert_function_button().click()
    sr.page.wait_for_timeout(1200)
    opened = sr.frame.evaluate(
        """() => {
             const menus = document.querySelectorAll("[role='menu'], [role='listbox'], [role='dialog']");
             return Array.from(menus).map(m => (m.innerText || '').trim().slice(0, 200)).filter(Boolean);
           }"""
    )
    sr.page.keyboard.press("Escape")
    assert opened, "the '+' button opened no menu/listbox of helper functions"


def test_invalid_jql_is_flagged_and_blocks_search(sr: EnhancedSearch):
    """An unparseable query must show the invalid indicator and disable Search.

    Both signals are DOM state, not body text: the indicator is an sr-only icon
    (aria-label) and Search is simply disabled - so clicking it produces no error
    message to scrape, which is why this asserts state rather than copy.
    """
    sr.open()
    sr.type_jql("project = AND AND ORDER BY")
    sr.page.wait_for_timeout(1500)
    assert sr.validity() == "invalid", f"invalid JQL was not flagged: {sr.validity()!r}"
    assert sr.search_disabled(), "Search stayed enabled for an unparseable query"


def test_unsupported_field_is_flagged_invalid(sr: EnhancedSearch):
    """ScriptRunner validates with its own JQL parser: `key` is not supported there.

    Native Jira accepts `key is not empty`; the plugin's validator marks it invalid.
    Encoded here because it explains why a query that works in Jira search returns
    nothing in Enhanced Search.
    """
    sr.open()
    sr.type_jql("key is not empty ORDER BY created DESC")
    sr.page.wait_for_timeout(1500)
    assert sr.validity() == "invalid", (
        "plugin accepted `key is not empty` - if the validator now supports it, drop this test"
    )


def test_valid_jql_is_flagged_valid(sr: EnhancedSearch, jql_project: str):
    sr.open()
    sr.type_jql(f'project = "{jql_project}" ORDER BY created DESC')
    sr.page.wait_for_timeout(1500)
    assert sr.validity() == "valid", "a valid query was not marked valid"
    assert not sr.search_disabled(), "Search was disabled for a valid query"


# ----------------------------------------------------------------- the search
def test_search_returns_real_issue_keys(sr: EnhancedSearch, jql_project: str):
    sr.open()
    result = sr.run(f'project = "{jql_project}" ORDER BY created DESC')
    assert not result.error, f"search reported an error: {result.error!r}"
    assert result.keys, f"search returned no rows for {jql_project} (body: {sr.body()[:200]!r})"
    foreign = [k for k in result.keys if not k.startswith(f"{jql_project}-")]
    assert not foreign, f"results outside project {jql_project}: {foreign[:5]}"


def test_result_count_matches_rows_shown(sr: EnhancedSearch, jql_project: str):
    sr.open()
    result = sr.run(f'project = "{jql_project}"')
    assert result.count, f"no 'x of y' result count in the plugin UI: {sr.body()[:200]!r}"
    first, total = result.count
    assert total >= len(result.keys) >= 1, f"count {result.count} disagrees with {len(result.keys)} rows"


def test_search_completes_within_documented_limit(sr: EnhancedSearch, jql_project: str):
    """A normal query must land inside the plugin's own 25-second ceiling."""
    sr.open()
    result = sr.run(f'project = "{jql_project}" ORDER BY created DESC')
    assert not result.error or not result.timed_out, f"normal query hit the limit: {result.error!r}"
    assert result.elapsed_s < DOCUMENTED_LIMIT_S, (
        f"query took {result.elapsed_s:.1f}s, at or over the documented {DOCUMENTED_LIMIT_S}s ceiling"
    )


def test_heavy_query_responds_inside_a_bounded_window(sr: EnhancedSearch):
    """A heavy query must stop, not hang - and if it fails it must say why.

    Observed on a live tenant: a query ScriptRunner cannot validate (e.g. over the
    25s ceiling, or using a field its parser rejects) can settle with no rows, no
    result count and no error, ~50s later. That silent settle is recorded as a known
    issue below; this test keeps the operational contract honest.
    """
    sr.open()
    result = sr.run("key is not empty ORDER BY created DESC", deadline_s=45)
    assert result.elapsed_s < 120, f"query ran for {result.elapsed_s:.0f}s without settling"
    if result.error:
        assert result.timed_out or re.search(r"(invalid|error)", result.error, re.I), (
            f"unrecognised failure state: {result.error!r}"
        )


@pytest.mark.xfail(
    reason="known issue: an unvalidatable query settles with no rows, no count and no error "
    "(observed ~50s); the plugin should report that it gave up",
    strict=False,
)
def test_unvalidatable_query_is_reported_not_silent(sr: EnhancedSearch):
    sr.open()
    result = sr.run("key is not empty ORDER BY created DESC", deadline_s=45)
    assert result.error or result.keys or result.count is not None, (
        "query settled with no rows, no count and no error - it silently did nothing"
    )


def test_plugin_documents_the_query_ceiling(sr: EnhancedSearch):
    """The 25-second ceiling is a documented constraint; the UI must still say so."""
    sr.open()
    assert sr.documented_limit_mentioned(), (
        "the Enhanced Search view no longer mentions the 25-second query ceiling - "
        "if the constraint moved, update DOCUMENTED_LIMIT_S and this test together"
    )


def test_result_row_opens_the_issue(sr: EnhancedSearch, jql_project: str):
    sr.open()
    result = sr.run(f'project = "{jql_project}" ORDER BY created DESC')
    if not result.keys:
        pytest.skip(f"no results to open for {jql_project}")
    key = result.keys[0]
    target = sr.open_result_row(key)
    assert key in target.url, f"clicking {key} did not open the issue (url={target.url})"
    if target is not sr.page:
        target.close()


def test_normal_query_settles_into_a_result_count(sr: EnhancedSearch, jql_project: str):
    """A completed query must land on a result count, not on a spinner.

    The plugin only renders a percentage for some result sizes, so the count is
    the dependable signal that the query finished.
    """
    sr.open()
    result = sr.run(f'project = "{jql_project}"')
    assert not result.error, f"query failed: {result.error!r}"
    assert result.count is not None or result.keys, "query left no result count and no rows"
    assert sr.progress() in (None, 100), f"query left the plugin mid-flight at {sr.progress()}%"
