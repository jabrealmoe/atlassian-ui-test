"""Thin, resilient page objects over the Jira Cloud web UI.

Rule of thumb: page objects own *navigation and element handling*; tests own
*expectations*. Nothing here asserts inside a helper except where the assertion
is the point of the helper (e.g. `open()` failing loudly).
"""

from __future__ import annotations

import re

from playwright.sync_api import Locator, Page, Response

from .. import selectors as S
from ..config import Settings
from ..diagnostics import settle


class PageBase:
    path = "/"

    def __init__(self, page: Page, settings: Settings):
        self.page = page
        self.s = settings

    # ------------------------------------------------------------- navigation
    def goto(self, path: str | None = None, *, wait: str = "domcontentloaded") -> Response | None:
        url = path or self.path
        if not url.startswith("http"):
            url = f"{self.s.base_url}{url if url.startswith('/') else '/' + url}"
        resp = self.page.goto(url, wait_until=wait, timeout=self.s.nav_timeout_ms)
        settle(self.page)
        return resp

    def expect_path(self, fragment: str, timeout: float = 20000) -> None:
        self.page.wait_for_url(re.compile(re.escape(fragment)), timeout=timeout * 1000)

    @property
    def url(self) -> str:
        return self.page.url

    @property
    def title(self) -> str:
        return self.page.title()

    # ---------------------------------------------------------------- elements
    def target(self, name: str, timeout: float = 0) -> Locator:
        return S.first(self.page, name, timeout)

    def has(self, name: str) -> bool:
        return S.present(self.page, name)

    def text(self, name: str) -> str:
        return self.target(name).inner_text().strip()

    def body(self) -> str:
        return self.page.locator("body").inner_text()

    def dom(self) -> str:
        return self.page.content()


class NavBar:
    """Global Atlassian navigation bar: create, search, projects, your work."""

    def __init__(self, page: Page, settings: Settings):
        self.page = page
        self.s = settings

    def is_rendered(self) -> bool:
        return S.present(self.page, "global_nav")

    def create_button(self) -> Locator:
        return S.first(self.page, "nav_create", 15000)

    def open_create(self) -> CreateDialog:
        self.create_button().click()
        return CreateDialog(self.page, self.s)

    def open_search(self) -> SearchDialog:
        S.first(self.page, "nav_search", 15000).click()
        return SearchDialog(self.page, self.s)

    def projects_link(self) -> Locator:
        return S.first(self.page, "nav_projects", 15000)

    def goto_projects(self) -> ProjectsPage:
        self.projects_link().click()
        settle(self.page)
        return ProjectsPage(self.page, self.s)

    def goto_your_work(self) -> YourWorkPage:
        S.first(self.page, "nav_your_work", 15000).click()
        settle(self.page)
        return YourWorkPage(self.page, self.s)


class LoginPage(PageBase):
    path = "/login.jsp"

    def email_field(self) -> Locator:
        return S.first(self.page, "login_email", 20000)

    def password_field(self) -> Locator:
        return S.first(self.page, "login_password", 20000)

    def submit(self) -> Locator:
        return S.first(self.page, "login_submit", 10000)

    def submit_empty(self) -> None:
        self.submit().click()
        self.page.wait_for_timeout(2000)

    def error_text(self) -> str:
        loc = S.first(self.page, "login_error", 8000)
        return loc.inner_text().strip()


class YourWorkPage(PageBase):
    path = "/jira/your-work"

    def heading(self) -> str:
        return self.page.locator("h1").first.inner_text().strip()

    def has_content(self) -> bool:
        body = self.body()
        return len(body) > 50 and "your work" in body.lower() or "assigned to you" in body.lower()


class ProjectsPage(PageBase):
    path = "/jira/projects"

    def cards(self) -> Locator:
        return S.first(self.page, "project_card", 20000)

    def card_count(self) -> int:
        try:
            return self.page.locator(S.css("project_card")[0]).count()
        except Exception:  # noqa: BLE001
            return self.page.locator(S.css("project_card")[-1]).count()

    def card_names(self) -> list[str]:
        loc = self.page.locator(S.css("project_card")[0])
        if not loc.count():
            loc = self.page.locator(S.css("project_card")[-1])
        return [t.strip() for t in loc.all_inner_texts() if t.strip()]

    def search(self, term: str) -> None:
        field = S.first(self.page, "projects_search", 10000)
        field.fill(term)
        self.page.keyboard.press("Enter")
        settle(self.page)


class CreateDialog(PageBase):
    """The global Create issue modal."""

    def is_open(self) -> bool:
        return S.present(self.page, "create_dialog")

    def wait_open(self) -> CreateDialog:
        S.first(self.page, "create_dialog", 20000)
        return self

    def pick_project(self, name_or_key: str) -> None:
        """The project picker is a typeahead: focus, type, then choose the option."""
        field = S.first(self.page, "create_project_picker", 15000)
        field.click()
        field.fill(name_or_key)
        self.page.wait_for_timeout(1200)
        option = self.page.locator(f'[role="option"]:has-text("{name_or_key}")').first
        if option.count():
            option.click()
        else:
            self.page.keyboard.press("Enter")
        self.page.wait_for_timeout(1200)

    def pick_issue_type(self, name: str) -> None:
        field = S.first(self.page, "create_issuetype_picker", 15000)
        field.click()
        field.fill(name)
        self.page.wait_for_timeout(900)
        option = self.page.locator(f'[role="option"]:has-text("{name}")').first
        if option.count():
            option.click()
        else:
            self.page.keyboard.press("Enter")
        self.page.wait_for_timeout(900)

    def summary_field(self) -> Locator:
        loc = S.first(self.page, "create_summary", 15000)
        # the testid may point at a wrapper; drill to the focusable control
        if loc.evaluate("el => el.tagName.toLowerCase()") not in {"input", "textarea"}:
            inner = loc.locator("input, textarea, [contenteditable='true']").first
            if inner.count():
                return inner
        return loc

    def fill_summary(self, text: str) -> None:
        self.summary_field().click()
        self.summary_field().fill(text)

    def fill_description(self, text: str) -> None:
        editor = S.first(self.page, "create_description", 15000)
        editor.click()
        self.page.keyboard.type(text)

    def submit_text(self) -> str:
        return S.first(self.page, "create_submit", 10000).inner_text().strip()

    def submit(self) -> IssuePage:
        S.first(self.page, "create_submit", 10000).click()
        settle(self.page)
        return IssuePage(self.page, self.s)

    def cancel(self) -> None:
        S.first(self.page, "create_cancel", 10000).click()
        self.page.wait_for_timeout(800)

    def validation_errors(self) -> list[str]:
        return [
            t.strip()
            for t in self.page.locator(
                '[role="dialog"] [role="alert"], [data-testid*="error"], .error'
            ).all_inner_texts()
            if t.strip()
        ]


class IssuePage(PageBase):
    path = "/browse/"

    def open(self, key: str) -> IssuePage:  # type: ignore[override]
        self.goto(f"/browse/{key}", wait="domcontentloaded")
        S.first(self.page, "issue_summary", 30000)
        return self

    def summary(self) -> str:
        return S.first(self.page, "issue_summary", 20000).inner_text().strip()

    def status(self) -> str:
        return S.first(self.page, "issue_status", 15000).inner_text().strip()

    def assignee(self) -> str:
        return S.first(self.page, "issue_assignee", 10000).inner_text().strip()

    def reporter(self) -> str:
        return S.first(self.page, "issue_reporter", 10000).inner_text().strip()

    def description(self) -> str:
        return S.first(self.page, "issue_description", 10000).inner_text().strip()

    def open_tab(self, which: str) -> None:
        target = "issue_tab_comments" if which == "comments" else "issue_tab_history"
        S.first(self.page, target, 15000).click()
        settle(self.page, timeout=8)

    def comment_bodies(self) -> list[str]:
        loc = self.page.locator(S.css("issue_comment_body")[0])
        if not loc.count():
            loc = self.page.locator(', '.join(S.css("issue_comment_body")[1:]))
        return [t.strip() for t in loc.all_inner_texts() if t.strip()]

    def add_comment(self, text: str) -> IssuePage:
        """Jira collapses the composer until asked; open it, type, save."""
        try:
            S.first(self.page, "issue_comment_editor", 4000)
        except AssertionError:
            opener = S.first(self.page, "issue_comment_open_composer", 15000)
            opener.click()
            self.page.wait_for_timeout(1200)
        editor = S.first(self.page, "issue_comment_editor", 20000)
        editor.click()
        self.page.keyboard.type(text)
        S.first(self.page, "issue_comment_submit", 10000).click()
        settle(self.page, timeout=12)
        return self

    def open_status_menu(self) -> Locator:
        S.first(self.page, "issue_status", 15000).click()
        self.page.wait_for_timeout(1200)
        return self.page.locator('[role="option"], [role="menuitem"], [data-testid*="transition"]').first

    def transition_to(self, status_name: str) -> None:
        self.open_status_menu()
        self.page.locator(
            f'[role="option"]:has-text("{status_name}"), [role="menuitem"]:has-text("{status_name}")'
        ).first.click()
        settle(self.page, timeout=10)

    def available_transitions(self) -> list[str]:
        self.open_status_menu()
        opts = self.page.locator('[role="option"], [role="menuitem"]')
        names = [t.strip() for t in opts.all_inner_texts() if t.strip()]
        self.page.keyboard.press("Escape")
        return names

    def key(self) -> str:
        m = re.search(r"/browse/([A-Z][A-Z0-9_]+-\d+)", self.url)
        return m.group(1) if m else ""


class SearchDialog:
    """The nav search dialog (quick search, not JQL)."""

    def __init__(self, page: Page, settings: Settings):
        self.page = page
        self.s = settings

    def input(self) -> Locator:
        return S.first(self.page, "search_input", 20000)

    def query(self, text: str, wait: float = 2500) -> None:
        field = self.input()
        field.click()
        field.fill(text)
        self.page.wait_for_timeout(int(wait * 1000))

    def result_count(self) -> int:
        return self.page.locator(S.css("search_result")[0]).count()

    def result_texts(self) -> list[str]:
        return [t.strip() for t in self.page.locator(S.css("search_result")[0]).all_inner_texts() if t.strip()]

    def open_first_result(self) -> None:
        self.page.locator(S.css("search_result")[0]).first.click()
        settle(self.page)

    def close(self) -> None:
        self.page.keyboard.press("Escape")
        self.page.wait_for_timeout(600)


class IssueSearchPage(PageBase):
    """JQL search results view (/jira/issues/?jql=...)."""

    path = "/jira/issues/"

    def search(self, jql: str) -> IssueSearchPage:
        from urllib.parse import quote

        self.goto(f"/jira/issues/?jql={quote(jql)}", wait="domcontentloaded")
        settle(self.page, timeout=15)
        return self

    def row_keys(self) -> list[str]:
        keys: list[str] = []
        loc = self.page.locator('a[href*="/browse/"]')
        for href in loc.evaluate_all("els => els.map(e => e.getAttribute('href'))"):
            m = re.search(r"/browse/([A-Z][A-Z0-9_]+-\d+)", href or "")
            if m and m.group(1) not in keys:
                keys.append(m.group(1))
        return keys

    def has_no_results(self) -> bool:
        body = self.body().lower()
        return any(s in body for s in ("no issues were found", "no matching issues", "no results"))

    def has_error(self) -> bool:
        body = self.body().lower()
        return any(s in body for s in ("the jql query is invalid", "unable to parse", "jql", "error"))


class BoardPage(PageBase):
    path = "/jira/software/projects/"

    def columns(self) -> list[str]:
        loc = self.page.locator(S.css("board_column")[0])
        if not loc.count():
            loc = self.page.locator(', '.join(S.css("board_column")[1:]))
        return [t.strip() for t in loc.all_inner_texts() if t.strip()]

    def card_count(self) -> int:
        return self.page.locator(S.css("board_card")[0]).count() if self.page.locator(
            S.css("board_card")[0]
        ).count() else self.page.locator(', '.join(S.css("board_card")[1:])).count()
