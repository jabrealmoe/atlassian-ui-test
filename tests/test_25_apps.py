"""Marketplace / Forge plugin pages, parametrized per configured app.

Run these on their own - all plugins, or just one:

    uv run pytest -m app -v                    # every configured plugin
    uv run pytest -m app -k ScriptRunner -v    # one plugin, by name
    uv run pytest tests/test_25_apps.py -v     # the same thing, by file

Forge apps render inside a sandboxed cross-origin iframe and their URLs embed
per-instance UUIDs, so paths always come from configuration, never from source:

    JIRA_APPS="ScriptRunner=/jira/apps/<appId>/<moduleKey>;Checklists=/jira/apps/<appId>/<moduleKey>"
    JIRA_APP_VIEWS=jql-search-view

A healthy plugin page and a broken one return the same HTTP status, so these
tests assert on the *frame's text*: an unroutable Forge module renders
"404: Error" inside an otherwise 200 page.
"""

from __future__ import annotations

import re

import pytest

from jira_testkit import apps
from jira_testkit import selectors as S
from jira_testkit.config import settings as _settings
from jira_testkit.diagnostics import ConsoleRecorder, NetworkRecorder, settle

pytestmark = [pytest.mark.auth, pytest.mark.app, pytest.mark.read]

# Resolved at import time so `-k` filtering and per-plugin test ids work at collection.
TARGETS = apps.configured_targets(_settings)
if not any(t.is_configured for t in TARGETS):
    # One placeholder keeps "nothing configured yet" a clear skip, not a collection error.
    TARGETS = [apps.AppTarget(name="unconfigured", path="")]


@pytest.fixture(params=TARGETS, ids=[t.name for t in TARGETS])
def plugin(request, settings) -> apps.AppTarget:
    target: apps.AppTarget = request.param
    if not target.is_configured:
        pytest.skip(
            f"no path configured for '{target.name}': set JIRA_APPS or JIRA_APP_PATH "
            "(run scripts/doctor.py to list the app paths your sidebar exposes)"
        )
    return target


def open_view(ui, path: str):
    resp = ui.page.goto(f"{ui.settings.base_url}{path}", wait_until="domcontentloaded")
    settle(ui.page, timeout=20)
    ui.page.wait_for_timeout(4000)
    return resp


def first_url(plugin: apps.AppTarget) -> str:
    urls = plugin.urls()
    assert urls, f"{plugin.name} has no view URLs (path={plugin.path!r}, views={plugin.views})"
    return urls[0]


# ------------------------------------------------------------------ listings
def test_apps_sidebar_section_exists(ui, settings):
    ui.page.goto(f"{settings.base_url}/jira/for-you", wait_until="domcontentloaded")
    settle(ui.page, timeout=15)
    assert S.present(ui.page, "sidebar_apps"), "no Apps entry in the sidebar"


def test_app_sidebar_entries_are_wellformed(ui, settings):
    """Any NAV4_app_* nav item must encode a /jira/apps/... path we can follow."""
    ui.page.goto(f"{settings.base_url}/jira/for-you", wait_until="domcontentloaded")
    settle(ui.page, timeout=15)
    for link in apps.sidebar_app_links(ui.page):
        assert link.path.startswith("/jira/apps/"), f"malformed app path in sidebar: {link.path}"


# --------------------------------------------------------------- per plugin
def test_plugin_module_renders_without_in_app_error(ui, plugin):
    """Core guard: a 200 page whose iframe says '404: Error' is a failure."""
    path = first_url(plugin)
    resp = open_view(ui, path)
    assert resp is None or resp.status < 500, f"{path} returned {resp.status}"

    frame = apps.app_frame(ui.page)
    assert frame is not None, f"no Forge iframe rendered for {plugin.name} at {path}"

    body = apps.frame_body(ui.page)
    assert body, f"{plugin.name} frame rendered no text for {path}"
    assert not apps.has_in_app_error(body), (
        f"{plugin.name} reported an error inside its frame for {path}: "
        f"{apps.app_error_detail(ui.page)!r}"
    )


def test_plugin_view_has_real_content(ui, plugin):
    open_view(ui, first_url(plugin))
    body = apps.frame_body(ui.page)
    assert len(body.strip()) > 40, f"{plugin.name} frame looks empty: {body[:200]!r}"


def test_plugin_is_sandboxed_in_a_frame(ui, plugin, settings):
    open_view(ui, first_url(plugin))
    host = settings.base_url.split("//")[-1]
    frame = apps.app_frame(ui.page)
    assert frame is not None, f"expected {plugin.name} inside an iframe"
    assert "://" in frame.url, f"frame has no real URL: {frame.url!r}"
    assert host not in frame.url, (
        f"{plugin.name} frame is served from {frame.url[:80]}... - if that is the site host, "
        "the plugin is no longer isolated in a Forge sandbox"
    )


def test_plugin_page_has_no_js_exceptions(ui, plugin):
    """No uncaught JavaScript in the plugin or the page hosting it."""
    rec = ConsoleRecorder(ui.page)
    open_view(ui, first_url(plugin))
    ui.page.wait_for_timeout(2000)
    assert rec.exceptions() == [], (
        f"JavaScript exceptions on {plugin.name}:\n" + "\n".join(rec.exceptions()[:8])
    )


# Jira probes optional user-property/flag endpoints that 404 when unset, and a
# plugin's own CDN asset can be unreachable; neither says the page is broken.
EXPECTED_404 = re.compile(r"(dismissed|/user/properties/|mypreferences\?key=)", re.I)


def test_plugin_page_has_no_unexpected_first_party_failures(ui, plugin, settings):
    """Assert 4xx/5xx with URL context, not a blanket console gate.

    Only Jira's known optional-probe endpoints may 404 here. Anything else failing
    on the site's own origin is a real regression, and it names itself.
    """
    net = NetworkRecorder(ui.page)
    open_view(ui, first_url(plugin))
    ui.page.wait_for_timeout(2000)

    assert net.server_errors() == [], f"5xx while loading {plugin.name}: {net.server_errors()[:3]}"
    unexpected = [
        f
        for f in net.first_party_failures(settings.base_url)
        if not EXPECTED_404.search(str(f["url"]))
    ]
    assert not unexpected, f"unexpected first-party failures on {plugin.name}:\n" + "\n".join(
        f"{f['status']} {f['method']} {f['url']}" for f in unexpected[:8]
    )


def test_plugin_deep_links_resolve(ui, plugin):
    """Every configured view must route to a real module, not the plugin's 404 shell."""
    broken = []
    for path in plugin.urls():
        open_view(ui, path)
        if apps.has_in_app_error(apps.frame_body(ui.page)):
            broken.append(f"{path} -> {apps.app_error_detail(ui.page)!r}")
    assert not broken, f"{plugin.name} views that render the in-frame error shell:\n" + "\n".join(broken)


# ------------------------------------------------- product-specific add-ons
SCRIPT_MARKERS = ("enhanced search", "jql", "filter", "scriptrunner")


def test_scriptrunner_specific_ui(ui, plugin):
    """ScriptRunner only: its search view must render its own UI, not an empty shell."""
    if "scriptrunner" not in plugin.name.lower():
        pytest.skip(f"{plugin.name} is not ScriptRunner")
    open_view(ui, first_url(plugin))
    body = apps.frame_body(ui.page).lower()
    assert not apps.has_in_app_error(body), (
        f"ScriptRunner view errored: {apps.app_error_detail(ui.page)!r}"
    )
    assert any(marker in body for marker in SCRIPT_MARKERS), (
        f"ScriptRunner rendered no recognizable content: {body[:200]!r}"
    )
