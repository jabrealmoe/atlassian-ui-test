"""Error states, hostile input, and unicode round-trips."""

from __future__ import annotations

import uuid

import pytest

from jira_testkit.diagnostics import settle

pytestmark = [pytest.mark.auth, pytest.mark.api]


def test_markup_in_summary_is_escaped(ui, api, factory, project_key, new_issue_type):
    """A summary containing HTML/JS must render as text, never execute."""
    payload = f'<img src=x onerror="window.__xss=1">xss-{uuid.uuid4().hex[:6]}'
    key = api.create_issue(project_key, payload[:250], new_issue_type)["key"]
    factory.track(key)

    page = ui.issue.open(key)
    page.page.wait_for_timeout(1500)
    executed = page.page.evaluate("() => window.__xss === 1")
    assert not executed, "summary markup executed in the page (stored XSS)"
    body = page.page.locator("body").inner_text()
    assert "onerror" in body or "<img" in body, "markup was swallowed instead of rendered as text"


def test_unicode_summary_round_trips(ui, api, project_key, new_issue_type):
    summary = f"日本語 — İstanbul — 🚀 — {uuid.uuid4().hex[:6]}"
    created = api.create_issue(project_key, summary, new_issue_type)
    key = created["key"]
    try:
        assert api.issue(key)["fields"]["summary"] == summary, "API mangled unicode on round-trip"
        page = ui.issue.open(key)
        shown = page.summary()
        assert "日本語" in shown and "🚀" in shown, f"UI dropped unicode: {shown!r}"
    finally:
        api.delete_issue(key)


def test_long_summary_does_not_break_layout(ui, api, project_key, new_issue_type):
    summary = ("long summary word " * 12).strip()[:250]
    created = api.create_issue(project_key, summary, new_issue_type)
    key = created["key"]
    try:
        page = ui.issue.open(key)
        overflow = page.page.evaluate(
            "() => document.documentElement.scrollWidth - window.innerWidth"
        )
        assert overflow <= 2, f"long summary caused {overflow}px of horizontal overflow"
    finally:
        api.delete_issue(key)


def test_unknown_route_shows_not_found(ui):
    resp = ui.page.goto(f"{ui.settings.base_url}/jira/no-such-route-xyz", wait_until="domcontentloaded")
    settle(ui.page)
    body = ui.page.locator("body").inner_text().lower()
    assert resp is None or resp.status < 500, "unknown route returned a server error"
    assert any(s in body for s in ("not found", "doesn't exist", "no longer available", "page you")) or (
        "/login" in ui.page.url
    ), f"unknown route rendered no error state (url={ui.page.url})"


def test_invalid_issue_key_format_is_rejected(ui):
    resp = ui.page.goto(f"{ui.settings.base_url}/browse/not-a-key", wait_until="domcontentloaded")
    settle(ui.page)
    assert resp is None or resp.status < 500, "invalid key returned 5xx"
    body = ui.page.locator("body").inner_text().lower()
    assert any(s in body for s in ("not found", "invalid", "doesn't exist", "no longer available"))


def test_missing_attachment_does_not_500(ui):
    """Attachment ids are guessable; a bad id must 404, not 500.

    Fetched from inside the page so the check works on networks that TLS-intercept
    (Playwright's Node-side client would fail the handshake; Chrome succeeds).
    """
    ui.page.goto(f"{ui.settings.base_url}/jira/for-you", wait_until="domcontentloaded")
    status = ui.page.evaluate(
        """async () => {
             try {
               const r = await fetch('/rest/api/3/attachment/999999999', {headers: {Accept: 'application/json'}});
               return r.status;
             } catch (e) { return 0; }
           }"""
    )
    assert status, "the attachment request never completed from inside the page"
    assert status < 500, f"bogus attachment returned {status}"
