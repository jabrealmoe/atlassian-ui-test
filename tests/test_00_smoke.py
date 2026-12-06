"""Smoke: the site answers, serves a real Jira shell, and does not error out."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

from jira_testkit import selectors as S
from jira_testkit.auth import is_login_url
from jira_testkit.diagnostics import settle
from jira_testkit.pages import NavBar

pytestmark = [pytest.mark.smoke]


@pytest.mark.anon
def test_site_responds_without_server_error(anon_page: Page, site: str, net):
    resp = anon_page.goto(site, wait_until="domcontentloaded", timeout=60000)
    assert resp is not None, "no HTTP response for the site root"
    assert resp.status < 500, f"site root returned {resp.status}"
    assert net.server_errors() == [], f"5xx during load: {net.server_errors()}"


@pytest.mark.anon
def test_root_sends_anonymous_visitor_to_login(anon_page: Page, site: str):
    anon_page.goto(site, wait_until="domcontentloaded", timeout=60000)
    anon_page.wait_for_timeout(3000)
    assert is_login_url(anon_page.url), f"anonymous visitor not redirected to login: {anon_page.url}"


@pytest.mark.anon
def test_login_page_is_a_real_form(anon_page: Page, site: str):
    anon_page.goto(f"{site}/login.jsp", wait_until="domcontentloaded", timeout=60000)
    settle(anon_page)
    assert anon_page.locator(S.css("login_email")[0]).first.is_visible() or anon_page.locator(
        S.css("login_email")[1]
    ).first.is_visible(), "no email/username input on the login page"


@pytest.mark.auth
def test_authenticated_shell_renders(page: Page, site: str, settings, net):
    page.goto(f"{site}/jira/your-work", wait_until="domcontentloaded", timeout=60000)
    settle(page)
    assert not is_login_url(page.url), f"session in .auth/state.json is stale: {page.url}"
    assert page.title() != "", "blank document title"
    assert NavBar(page, settings).is_rendered(), "global navigation bar never rendered"
    assert net.server_errors() == [], f"5xx during load: {net.server_errors()}"


@pytest.mark.auth
def test_page_has_lang_and_title(page: Page, site: str):
    page.goto(f"{site}/jira/your-work", wait_until="domcontentloaded", timeout=60000)
    settle(page)
    lang = page.locator("html").get_attribute("lang")
    assert lang, "<html> has no lang attribute (a11y + i18n regression signal)"
    assert page.title().strip(), "empty document title"
