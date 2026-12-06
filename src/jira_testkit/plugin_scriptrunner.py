"""ScriptRunner Enhanced Search: the JQL field, its '+' helper, and query timing.

Everything here lives inside the plugin's Forge iframe, so this module owns the
frame and exposes intent-level operations (`run("project = ABC")`) rather than
selectors scattered through tests.

Verified against the live plugin UI:

    #jql-search-bar            the JQL field (placeholder "Search with JQL")
    [aria-label="insert function"]   the '+' button beside the field
    #jqlSearch-search-btn      run the query
    #save-filter-btn           save as filter (disabled until the query is valid)
    [aria-label="Valid Query"] validity indicator
    dynamic-table--table       results table; rows are dynamic-table--row-*
    "1-67 of 67" / "100%"      result count and resolved-progress text
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Frame, FrameLocator, Locator, Page
from playwright.sync_api import TimeoutError as PlaywrightTimeout

from . import apps
from .config import Settings
from .diagnostics import settle

# The insert-function (+) dialog: pick a function on the left, fill its form on the
# right, then add it to the query.
INSERT_DIALOG = ".function-form-container"
FUNCTION_ITEM = '[data-testid="{name}"]'
OPTION = "[role='option']"
VERSION_FIELD_SELECT = '[aria-label="Version Field"]'
PROJECT_PICKER = "#projects [role='combobox'], #projects input"
FUNCTION_REGEX_FIELD = 'input[id^="Regular Expression"]'
ADD_TO_QUERY = 'button:has-text("Add to Query")'
CANCEL_DIALOG = 'button:has-text("Cancel")'

FIELD = "#jql-search-bar"
INSERT_FUNCTION = '[aria-label="insert function"]'
SEARCH_BUTTON = "#jqlSearch-search-btn"
SAVE_FILTER = "#save-filter-btn"
VALID_QUERY = '[aria-label="Valid Query"]'
TABLE = '[data-testid="dynamic-table--table"]'
ROWS = '[data-testid^="dynamic-table--row"]'
HEAD_CELL = '[data-testid="dynamic-table--head--cell"]'
ISSUE_KEY = re.compile(r"\b([A-Z][A-Z0-9_]+-\d+)\b")
COUNT = re.compile(r"([\d,]+)\s+of\s+([\d,]+)")
PROGRESS = re.compile(r"(\d{1,3})%")
# The plugin documents this ceiling in its Atlassian-migration notice: filters
# taking 25 seconds or longer to load are flagged as at-risk.
DOCUMENTED_LIMIT_S = 25


@dataclass
class SearchResult:
    elapsed_s: float
    keys: list[str] = field(default_factory=list)
    count: tuple[int, int] | None = None
    error: str = ""

    @property
    def timed_out(self) -> bool:
        return bool(self.error) and bool(re.search(r"(timed? ?out|too long|time limit|25 second)", self.error, re.I))

    @property
    def total(self) -> int:
        return self.count[1] if self.count else len(self.keys)


class EnhancedSearch:
    """The Enhanced Search view of the ScriptRunner plugin."""

    def __init__(self, page: Page, settings: Settings, target: apps.AppTarget | None = None):
        self.page = page
        self.s = settings
        self.target = target or apps.configured_targets(settings)[0]
        self._url = (self.target.urls() or [self.target.path])[0]

    # ------------------------------------------------------------------ clicks
    def _click(self, locator: Locator, what: str, *, timeout: int = 6000) -> None:
        """Click something that Jira/Forge likes to cover with a popover.

        Typing JQL raises a suggestions/validation popover that swallows the click on
        the Search button. Dismissing it with Escape would also close the
        insert-function dialog, so only do that when no dialog is open; then retry,
        and finally fall back to a forced click. Failures name the element.
        """
        try:
            locator.click(timeout=timeout)
            return
        except PlaywrightTimeout:
            if not self.function_form_open():
                self.page.keyboard.press("Escape")
                self.page.wait_for_timeout(500)
        try:
            locator.click(timeout=timeout, force=True)
        except PlaywrightTimeout as exc:
            raise AssertionError(f"could not click {what} - it stayed covered or detached: {exc}") from exc

    # ------------------------------------------------------------- lifecycle
    def open(self, timeout: float = 45000) -> EnhancedSearch:
        """Load the plugin view, retrying once: Forge apps occasionally stall on first paint."""
        for attempt in (1, 2):
            try:
                self.page.goto(
                    f"{self.s.base_url}{self._url}",
                    wait_until="domcontentloaded",
                    timeout=self.s.nav_timeout_ms,
                )
                settle(self.page, timeout=20)
                self.frame_locator().locator(FIELD).first.wait_for(state="visible", timeout=timeout)
                return self
            except PlaywrightTimeout:
                if attempt == 2:
                    raise
                self.page.wait_for_timeout(2500)
        return self

    @property
    def frame(self) -> Frame:
        frame = apps.app_frame(self.page)
        assert frame is not None, f"no plugin frame on {self._url}"
        return frame

    def frame_locator(self) -> FrameLocator:
        return apps.frame_locator(self.page)

    # -------------------------------------------------------------- elements
    def field(self):
        return self.frame_locator().locator(FIELD).first

    def insert_function_button(self):
        """The '+' next to the field; its accessible name is 'insert function'."""
        loc = self.frame_locator().locator(f"button:has({INSERT_FUNCTION})")
        if loc.count():
            return loc.first
        return self.frame_locator().locator(INSERT_FUNCTION).first

    def search_button(self):
        return self.frame_locator().locator(SEARCH_BUTTON).first

    def save_filter_button(self):
        return self.frame_locator().locator(SAVE_FILTER).first

    def placeholder(self) -> str:
        return self.field().get_attribute("placeholder") or ""

    def field_label(self) -> str:
        return self.field().get_attribute("name") or ""

    def has_valid_indicator(self) -> bool:
        return self.frame_locator().locator(VALID_QUERY).count() > 0

    def validity(self) -> str:
        """'valid', 'invalid' or 'unknown', read from the field's own indicator.

        The indicator is an sr-only icon (aria-label, empty innerText), so body text
        scraping cannot see it - read the label.
        """
        frame = self.frame_locator()
        if frame.locator('[aria-label="Invalid Query"]').count():
            return "invalid"
        if frame.locator(VALID_QUERY).count():
            return "valid"
        return "unknown"

    def search_disabled(self) -> bool:
        """Jira disables Search while the JQL does not parse."""
        return self.search_button().is_disabled()

    # ---------------------------------------------------------------- search
    def type_jql(self, jql: str) -> None:
        self._click(self.field(), "the JQL field", timeout=5000)
        self.field().fill(jql)
        self.page.wait_for_timeout(900)

    def run(self, jql: str, deadline_s: float = 60.0) -> SearchResult:
        """Type a query, run it, wait for it to settle, and time the whole thing."""
        self.type_jql(jql)
        started = time.monotonic()
        self.press_search()
        self._wait_settled(deadline_s)
        elapsed = time.monotonic() - started
        return SearchResult(elapsed_s=elapsed, keys=self.result_keys(), count=self.result_count(),
                            error=self.error_text())

    def _wait_settled(self, deadline_s: float) -> None:
        """Wait until the query stops running: 100% resolved, or an error state.

        Returns as soon as either appears; on the deadline it returns anyway so the
        caller reports "did not settle" instead of hanging the test.
        """
        self.page.wait_for_timeout(1200)  # give the click time to take effect
        end = time.monotonic() + deadline_s
        while time.monotonic() < end:
            if self.error_text():
                return
            body = self._body()
            if "100%" in body and self.result_keys():
                return
            self.page.wait_for_timeout(700)

    def _body(self) -> str:
        try:
            return self.frame.locator("body").inner_text()
        except Exception:  # noqa: BLE001 - frame detaching mid-flight
            return ""

    def body(self) -> str:
        return self._body()

    def result_keys(self) -> list[str]:
        """Issue keys in the result table, in row order."""
        js = """() => Array.from(document.querySelectorAll('[data-testid^="dynamic-table--row"]'))
                 .map(r => (r.innerText || '').trim())"""
        keys: list[str] = []
        for row in self.frame.evaluate(js) or []:
            m = ISSUE_KEY.search(row or "")
            if m and m.group(1) not in keys:
                keys.append(m.group(1))
        return keys

    def result_count(self) -> tuple[int, int] | None:
        m = COUNT.search(self._body())
        if not m:
            return None
        return int(m.group(1).replace(",", "")), int(m.group(2).replace(",", ""))

    def progress(self) -> int | None:
        m = PROGRESS.search(self._body())
        return int(m.group(1)) if m else None

    def error_text(self) -> str:
        """Any visible error/timeout state in the plugin frame."""
        js = """() => Array.from(document.querySelectorAll(
                   '[role="alert"], .error, [data-testid*="error"], [data-testid*="empty"], h2, h3'))
                 .map(e => (e.innerText || '').trim())
                 .filter(t => t && t.length < 240)"""
        texts = self.frame.evaluate(js) or []
        joined = " | ".join(texts)
        if re.search(r"(error|invalid|timed? ?out|too long|not (be )?found)", joined, re.I):
            return joined[:400]
        return ""

    def documented_limit_mentioned(self) -> bool:
        return bool(re.search(r"25 seconds", self._body(), re.I))

    # ------------------------------------------------- insert-function (+) dialog
    def open_function_form(self, function: str, attempts: int = 2) -> EnhancedSearch:
        """Click '+', choose a function (e.g. versionMatch), wait for its form.

        Idempotent: an open dialog is cancelled first, because a lingering
        `.function-form-container` portal covers the '+' button and swallows clicks.

        Retried once on a closed/relaunched frame: a Forge app that remounts its
        iframe invalidates every locator bound to the old frame, which surfaces as
        TargetClosedError rather than as a timeout.
        """
        for attempt in range(1, attempts + 1):
            try:
                if self.function_form_open():
                    self.cancel_function_form()
                self._click(self.insert_function_button(), "the '+' insert-function button")
                self.frame_locator().locator(FUNCTION_ITEM.format(name=function)).first.wait_for(
                    state="visible", timeout=20000
                )
                self.frame_locator().locator(FUNCTION_ITEM.format(name=function)).first.click()
                self.frame_locator().locator(INSERT_DIALOG).first.wait_for(state="visible", timeout=20000)
                self.page.wait_for_timeout(1200)
                return self
            except PlaywrightError as exc:
                retryable = isinstance(exc, PlaywrightTimeout) or "closed" in str(exc).lower()
                if attempt == attempts or not retryable:
                    raise
                self.open()  # iframe was torn down; reload the view and try again
        return self

    def function_form_open(self) -> bool:
        return self.frame_locator().locator(INSERT_DIALOG).count() > 0

    def function_form_text(self) -> str:
        try:
            return self.frame.locator(INSERT_DIALOG).first.inner_text()
        except Exception:  # noqa: BLE001
            return ""

    def options(self) -> list[str]:
        """Every currently rendered option of an open picker."""
        return [
            t.strip()
            for t in self.frame.evaluate(
                f"""() => Array.from(document.querySelectorAll("{OPTION}"))
                      .map(e => (e.innerText || '').trim()).filter(Boolean)"""
            )
            or []
        ]

    def press_search(self) -> None:
        """Run the query, surviving the JQL suggestions popover over the button."""
        self._click(self.search_button(), "the Search button")

    def open_result_row(self, key: str) -> Page:
        """Open an issue from the result table; returns the page it opened in.

        The plugin may navigate in place or open a new tab, so both are accepted and
        the caller asserts on the returned page's URL.
        """
        link = self.frame_locator().locator(f'[data-testid^="dynamic-table--row"] a[href*="{key}"]')
        assert link.count() > 0, f"result row for {key} has no issue link"
        try:
            with self.page.context.expect_page(timeout=8000) as opened:
                self._click(link.first, f"the result link for {key}")
            target = opened.value
        except PlaywrightTimeout:
            target = self.page  # same-tab navigation
        try:
            target.wait_for_url(f"**{key}**", timeout=25000)
        except PlaywrightTimeout:
            pass  # caller reports the URL it actually landed on
        return target

    def _choose_option(self, text: str) -> bool:
        """Click the option whose label contains `text`; returns whether it clicked."""
        option = self.frame.locator(OPTION).filter(has_text=text).first
        if option.count():
            self._click(option, f"the option {text!r}")
            self.page.wait_for_timeout(900)
            return True
        return False

    def version_field_options(self) -> list[str]:
        """Open the 'Version Field' picker and return what it offers."""
        box = self.frame_locator().locator(VERSION_FIELD_SELECT).first
        self._click(box, "the Version Field picker")
        self.page.wait_for_timeout(1200)
        return self.options()

    def choose_version_field(self, field: str = "Fix versions") -> str:
        """Pick a value in the versionMatch 'Version Field' picker."""
        available = self.version_field_options()
        assert field in available, f"{field!r} not offered by the Version Field picker: {available}"
        self._choose_option(field)
        return field

    def pick_project(self, project: str) -> str:
        """Pick a project in the project picker, matched by name or key."""
        box = self.frame_locator().locator(PROJECT_PICKER).first
        self._click(box, "the project picker")
        self.page.wait_for_timeout(800)
        box.type(project, delay=60)
        self.page.wait_for_timeout(1800)
        chosen = self._choose_option(project)
        if not chosen:
            self.page.keyboard.press("Enter")
        self.page.wait_for_timeout(800)
        self._close_function_menu()
        return project

    def _close_function_menu(self) -> None:
        """Dismiss an open picker menu.

        Escape closes the whole insert-function dialog, so click a neutral spot
        inside the form instead - that's what a person would do.
        """
        if self.function_form_open():
            self.frame.locator(INSERT_DIALOG).first.click(position={"x": 30, "y": 20})
            self.page.wait_for_timeout(700)

    def set_function_regex(self, text: str) -> None:
        field = self.frame_locator().locator(FUNCTION_REGEX_FIELD).first
        field.click()
        field.fill(text)
        self.page.wait_for_timeout(1000)

    def function_preview(self) -> str:
        """The 'Query that will be inserted' preview, e.g. `in versionMatch("x", "GS")`."""
        text = self.function_form_text()
        m = re.search(r"(\bin\s+\w+\([^)]*\)[^\n]*)", text)
        return m.group(1).strip() if m else ""

    def add_function_to_query(self) -> str:
        """Click 'Add to Query' and return the resulting JQL in the search bar."""
        button = self.frame_locator().locator(ADD_TO_QUERY).first
        assert button.count(), "no 'Add to Query' button in the insert-function dialog"
        self._click(button, "the 'Add to Query' button")
        self.page.wait_for_timeout(2000)
        return self.jql_value()

    def cancel_function_form(self) -> None:
        button = self.frame_locator().locator(CANCEL_DIALOG).first
        if button.count():
            self._click(button, "the Cancel button")
            self.page.wait_for_timeout(1200)

    def jql_value(self) -> str:
        return (
            self.frame.evaluate("() => { const e = document.querySelector('#jql-search-bar'); return e ? e.value : ''; }")
            or ""
        ).strip()

    def build_version_match(
        self, project: str, version: str, field: str = "Fix versions", add: bool = True
    ) -> str:
        """The whole documented scenario, in one call, returning the JQL produced.

        '+ fixVersion in versionMatch("<version>", "<project>")' with the Version Field
        picker set and the release string as the regular expression.
        """
        self.open_function_form("versionMatch")
        self.choose_version_field(field)
        self.pick_project(project)
        self.set_function_regex(version)
        if not add:
            return self.function_preview()
        return self.add_function_to_query()
