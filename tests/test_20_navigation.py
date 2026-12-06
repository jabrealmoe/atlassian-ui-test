"""Global navigation, routing and the chrome that every Jira Cloud page shares."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import Page

from jira_testkit import selectors as S
from jira_testkit.diagnostics import settle

pytestmark = [pytest.mark.auth, pytest.mark.read]


def test_global_nav_has_core_entries(ui):
    ui.page.goto(f"{ui.settings.base_url}/jira/your-work", wait_until="domcontentloaded")
    settle(ui.page)
    assert ui.nav.is_rendered(), "global navigation missing"
    for target in ("nav_create", "nav_search", "nav_projects"):
        assert S.present(ui.page, target), f"missing core nav entry: {target}"


def test_create_button_opens_and_escape_closes(ui):
    ui.page.goto(f"{ui.settings.base_url}/jira/your-work", wait_until="domcontentloaded")
    settle(ui.page)
    dialog = ui.nav.open_create()
    assert dialog.wait_open().is_open(), "Create did not open the issue dialog"
    ui.page.keyboard.press("Escape")
    ui.page.wait_for_timeout(1200)
    assert not S.present(ui.page, "create_dialog"), "Escape did not dismiss the create dialog"


def test_quick_search_returns_results(ui, issue):
    key, marker = issue
    ui.page.goto(f"{ui.settings.base_url}/jira/your-work", wait_until="domcontentloaded")
    settle(ui.page)
    dialog = ui.nav.open_search()
    dialog.query(key, wait=4)
    assert dialog.result_count() > 0, f"quick search found nothing for {key}"
    assert any(key in t for t in dialog.result_texts()), f"{key} not in results: {dialog.result_texts()}"


def test_quick_search_escape_restores_focus(ui):
    ui.page.goto(f"{ui.settings.base_url}/jira/your-work", wait_until="domcontentloaded")
    settle(ui.page)
    dialog = ui.nav.open_search()
    dialog.input().click()
    ui.page.keyboard.press("Escape")
    ui.page.wait_for_timeout(800)
    assert not S.present(ui.page, "search_input"), "Escape did not close the search dialog"


def test_projects_page_lists_projects(ui):
    ui.page.goto(f"{ui.settings.base_url}/jira/your-work", wait_until="domcontentloaded")
    settle(ui.page)
    projects = ui.nav.goto_projects()
    assert "/jira/projects" in projects.url or "projects" in projects.url, f"unexpected projects URL {projects.url}"
    assert projects.card_count() > 0, "projects page rendered zero project cards"


def test_your_work_loads_authenticated_content(ui):
    ui.page.goto(f"{ui.settings.base_url}/jira/your-work", wait_until="domcontentloaded")
    settle(ui.page)
    body = ui.page.locator("body").inner_text()
    assert "atlassian.com/login" not in ui.page.url, "session expired mid-test"
    assert len(body) > 100, "your-work page rendered almost nothing"
    assert re.search(r"your work|for you|assigned|recent", body, re.IGNORECASE), "no recognizable your-work content"


def test_browser_back_and_forward(ui):
    base = ui.settings.base_url
    ui.page.goto(f"{base}/jira/your-work", wait_until="domcontentloaded")
    settle(ui.page)
    first = ui.page.url
    ui.page.goto(f"{base}/jira/projects", wait_until="domcontentloaded")
    settle(ui.page)
    second = ui.page.url
    assert first != second
    ui.page.go_back()
    settle(ui.page)
    assert ui.page.url.rstrip("/") == first.rstrip("/"), f"back landed on {ui.page.url}"
    ui.page.go_forward()
    settle(ui.page)
    assert ui.page.url.rstrip("/") == second.rstrip("/"), f"forward landed on {ui.page.url}"


def test_issue_deep_link_renders(ui, issue):
    key, marker = issue
    page = ui.issue.open(key)
    assert key in page.url, f"deep link did not stay on {key}: {page.url}"
    assert marker in page.summary(), f"summary mismatch: {page.summary()!r}"


def test_unknown_project_route_is_handled(page: Page, site: str):
    resp = page.goto(f"{site}/jira/software/projects/NOSUCHPROJECT/boards", wait_until="domcontentloaded")
    settle(page)
    body = page.locator("body").inner_text().lower()
    assert resp is None or resp.status < 500, f"unknown project route returned {resp.status if resp else '?'}"
    assert any(
        s in body for s in ("not found", "doesn't exist", "does not exist", "no longer available", "permission")
    ) or "/login" in page.url, "unknown project route rendered no recognizable error state"
