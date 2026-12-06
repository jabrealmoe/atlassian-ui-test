"""Mutating UI flows: create, comment, transition, edit — each verified via REST.

Skipped unless JIRA_ALLOW_WRITE=1. Every issue created here is deleted in
session teardown by the `factory` fixture (`factory.track(key)` for UI-created ones).
"""

from __future__ import annotations

import re
import uuid

import pytest

from jira_testkit import selectors as S
from jira_testkit.diagnostics import settle

pytestmark = [pytest.mark.auth, pytest.mark.api, pytest.mark.write]


def extract_key(url: str) -> str:
    m = re.search(r"([A-Z][A-Z0-9_]+-\d+)", url)
    return m.group(1) if m else ""


def test_create_issue_through_ui(ui, api, factory, project_key):
    marker = f"ui-create-{uuid.uuid4().hex[:8]}"
    summary = f"[{marker}] created through the browser"

    ui.page.goto(f"{ui.settings.base_url}/jira/your-work", wait_until="domcontentloaded")
    settle(ui.page)
    dialog = ui.nav.open_create().wait_open()
    dialog.pick_project(project_key)
    dialog.fill_summary(summary)
    page = dialog.submit()

    key = page.key() or extract_key(page.url)
    if not key:
        body = " ".join(ui.page.locator('[role="dialog"]').all_inner_texts())
        pytest.fail(f"issue was not created; dialog says: {body[:500]!r}")
    factory.track(key)

    assert api.issue(key)["fields"]["summary"] == summary, "UI-created issue summary differs in the API"


def test_created_issue_opens_from_dialog(ui, api, factory, project_key):
    marker = f"ui-open-{uuid.uuid4().hex[:8]}"
    ui.page.goto(f"{ui.settings.base_url}/jira/your-work", wait_until="domcontentloaded")
    settle(ui.page)
    dialog = ui.nav.open_create().wait_open()
    dialog.pick_project(project_key)
    dialog.fill_summary(f"[{marker}] open after create")
    page = dialog.submit()
    key = page.key() or extract_key(page.url)
    if not key:
        pytest.fail("no issue key after submit")
    factory.track(key)
    assert ui.page.locator("body").inner_text().find(project_key) >= 0
    assert marker in page.summary() or marker in ui.page.content()


def test_comment_through_issue_view(ui, api, issue):
    key, _ = issue
    text = f"browser comment {uuid.uuid4().hex[:8]}"
    page = ui.issue.open(key)
    page.open_tab("comments")
    page.add_comment(text)
    bodies = [str(c.get("body")) for c in api.comments(key)]
    assert any(text in b for b in bodies), f"UI comment not persisted for {key}"


def test_transition_through_status_menu(ui, api, issue):
    key, _ = issue
    page = ui.issue.open(key)
    before = api.issue(key)["fields"]["status"]["name"]
    options = [o.split("\n")[0].strip() for o in page.available_transitions() if o.strip()]
    target = next((o for o in options if o and o.lower() != before.lower()), None)
    if target is None:
        pytest.skip(f"workflow offers no alternate transition from {before!r}: {options}")

    page.transition_to(target)
    after = api.issue(key)["fields"]["status"]["name"]
    assert after != before, f"status unchanged after choosing {target!r} (API still {after})"
    assert after.lower() in page.status().lower(), f"UI {page.status()!r} != API {after!r}"


def test_edit_summary_inline(ui, api, issue):
    key, _ = issue
    new_summary = f"[renamed-{uuid.uuid4().hex[:6]}] edited in the browser"
    page = ui.issue.open(key)
    heading = S.first(page.page, "issue_summary", 15000)
    heading.click()
    page.page.wait_for_timeout(1200)

    field = S.first(page.page, "issue_edit_summary", 8000)
    if field.evaluate("el => el.tagName.toLowerCase()") not in {"input", "textarea"}:
        pytest.skip("summary is not inline-editable in this layout")
    field.fill(new_summary)
    page.page.keyboard.press("Enter")
    settle(page.page, timeout=10)
    assert api.issue(key)["fields"]["summary"] == new_summary, "inline summary edit did not persist"
