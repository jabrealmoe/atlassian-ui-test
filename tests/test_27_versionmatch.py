"""ScriptRunner versionMatch: the '+' helper driven end to end, in several scenarios.

The scenario under test, exactly as a person performs it in Enhanced Search:

  1. click '+' beside the JQL field
  2. choose `versionMatch` from the function list
  3. set Version Field -> "Fix versions"
  4. set the project picker -> the release's project (by key, e.g. GS)
  5. put the release version string in "Regular Expression to Match" (e.g. Q1 2027)
  6. 'Add to Query' -> the helper writes `fixVersion in versionMatch("Q1 2027", "GS")`

Values come from configuration so the same scenarios run on any tenant:

    JIRA_VM_FIELD=Fix versions
    JIRA_VM_PROJECT=GS
    JIRA_VM_VERSION=Q1 2027

Run just these:  uv run pytest tests/test_27_versionmatch.py -v
"""

from __future__ import annotations

import re

import pytest

from jira_testkit import apps
from jira_testkit.plugin_scriptrunner import EnhancedSearch

pytestmark = [pytest.mark.auth, pytest.mark.app, pytest.mark.read]


@pytest.fixture()
def sr(ui, settings) -> EnhancedSearch:
    target = next(
        (t for t in apps.configured_targets(settings) if "scriptrunner" in f"{t.name}{t.path}".lower()),
        None,
    )
    if target is None or not target.is_configured:
        pytest.skip("ScriptRunner is not configured (set JIRA_APP_NAME/JIRA_APP_PATH or JIRA_APPS)")
    return EnhancedSearch(ui.page, settings, target)


class Scenario:
    def __init__(self, settings):
        self.field = settings.vm_field
        self.project = settings.vm_project
        self.version = settings.vm_version

    @property
    def expected_jql(self) -> str:
        """What ScriptRunner's own helper writes for this scenario."""
        prefix = {"Fix versions": "fixVersion", "Affects versions": "affectedVersion"}.get(
            self.field, self.field
        )
        return f'{prefix} in versionMatch("{self.version}", "{self.project}")'


@pytest.fixture()
def scenario(settings) -> Scenario:
    return Scenario(settings)


# ------------------------------------------------------------------ the build
def test_version_match_helper_builds_the_expected_jql(sr: EnhancedSearch, scenario: Scenario):
    """The full '+' flow must produce exactly the documented helper JQL."""
    sr.open()
    jql = sr.build_version_match(scenario.project, scenario.version, scenario.field)
    assert re.fullmatch(re.escape(scenario.expected_jql), jql), (
        f"helper produced {jql!r}, expected {scenario.expected_jql!r}"
    )


def test_version_match_preview_matches_what_gets_inserted(sr: EnhancedSearch, scenario: Scenario):
    """The form's 'Query that will be inserted' preview must not lie."""
    sr.open()
    preview = sr.build_version_match(
        scenario.project, scenario.version, scenario.field, add=False
    )
    assert "versionMatch" in preview, f"preview does not name the function: {preview!r}"
    assert scenario.version in preview, f"preview lost the version string: {preview!r}"
    assert scenario.project in preview, f"preview lost the project: {preview!r}"

    inserted = sr.add_function_to_query()
    assert scenario.version in inserted and scenario.project in inserted, (
        f"inserted query {inserted!r} differs from its own preview {preview!r}"
    )


def test_version_field_choice_switches_the_jql_prefix(sr: EnhancedSearch, scenario: Scenario):
    """Choosing a different Version Field must change the JQL prefix, not just the label."""
    sr.open()
    sr.open_function_form("versionMatch")
    available = sr.choose_version_field(scenario.field)
    assert available == scenario.field

    sr.open_function_form("versionMatch")  # reopen a clean form
    try:
        sr.choose_version_field("Affects versions")
    except AssertionError as exc:
        pytest.skip(f"this tenant's versionMatch form does not offer 'Affects versions': {exc}")
    sr.pick_project(scenario.project)
    sr.set_function_regex(scenario.version)
    jql = sr.add_function_to_query()
    assert jql.startswith("affectedVersion in versionMatch("), (
        f"'Affects versions' should produce an affectedVersion query, got {jql!r}"
    )


# --------------------------------------------------------------- the pickers
def test_version_field_picker_offers_both_version_fields(sr: EnhancedSearch):
    sr.open()
    sr.open_function_form("versionMatch")
    sr.frame_locator().locator('[aria-label="Version Field"]').first.click()
    sr.page.wait_for_timeout(1200)
    options = sr.options()
    assert "Fix versions" in options, f"Version Field picker lost 'Fix versions': {options}"
    assert "Affects versions" in options, f"Version Field picker lost 'Affects versions': {options}"


def test_project_picker_filters_to_the_configured_project(sr: EnhancedSearch, scenario: Scenario):
    """Typing the project key must narrow the picker to that project."""
    sr.open()
    sr.open_function_form("versionMatch")
    box = sr.frame_locator().locator("#projects [role='combobox'], #projects input").first
    box.click()
    sr.page.wait_for_timeout(800)
    box.type(scenario.project, delay=60)
    sr.page.wait_for_timeout(2000)
    options = sr.options()
    assert any(scenario.project in opt for opt in options), (
        f"project picker did not surface {scenario.project!r}: {options[:8]}"
    )
    sr.cancel_function_form()
    assert not sr.function_form_open(), "Cancel did not close the insert-function dialog"


# --------------------------------------------------------------- the outcome
def test_version_match_query_is_valid_and_saveable(sr: EnhancedSearch, scenario: Scenario):
    """Helper-built JQL must compile: valid indicator on, Save-as-Filter enabled."""
    sr.open()
    sr.build_version_match(scenario.project, scenario.version, scenario.field)
    sr.page.wait_for_timeout(1200)
    assert sr.has_valid_indicator(), f"helper-built query is not valid: {sr.jql_value()!r}"
    assert sr.save_filter_button().is_enabled(), "Save as Filter stayed disabled for a valid query"


def test_version_match_query_runs_and_settles(sr: EnhancedSearch, scenario: Scenario):
    """Running the built query must settle cleanly, with rows or an honest empty state."""
    sr.open()
    jql = sr.build_version_match(scenario.project, scenario.version, scenario.field)
    result = sr.run(jql, deadline_s=45)
    assert not result.error, f"query {jql!r} reported an error: {result.error!r}"
    # A settled result means rows and a "x of y" count; the plugin only prints a
    # percentage on some result sizes, so the count is the reliable signal.
    assert result.keys, f"versionMatch for {scenario.version!r} returned no rows: {sr.body()[:200]!r}"
    assert result.count is not None, f"no result count in the plugin UI: {sr.body()[:200]!r}"
    if result.keys:
        foreign = [k for k in result.keys if not k.startswith(f"{scenario.project}-")]
        assert not foreign, f"versionMatch returned rows outside {scenario.project}: {foreign[:5]}"


def test_version_match_cancel_leaves_the_query_untouched(sr: EnhancedSearch, scenario: Scenario):
    """Cancelling the helper must not leak a half-built function into the query."""
    sr.open()
    before = sr.jql_value()
    sr.open_function_form("versionMatch")
    sr.choose_version_field(scenario.field)
    sr.cancel_function_form()
    assert not sr.function_form_open(), "Cancel left the dialog open"
    assert sr.jql_value() == before, f"a cancelled helper changed the query: {sr.jql_value()!r}"
