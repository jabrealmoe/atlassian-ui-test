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

from playwright.sync_api import Frame, FrameLocator, Page

from . import apps
from .config import Settings
from .diagnostics import settle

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

    # ------------------------------------------------------------- lifecycle
    def open(self, timeout: float = 30000) -> EnhancedSearch:
        self.page.goto(f"{self.s.base_url}{self._url}", wait_until="domcontentloaded")
        settle(self.page, timeout=20)
        self.frame_locator().locator(FIELD).first.wait_for(state="visible", timeout=timeout)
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

    # ---------------------------------------------------------------- search
    def type_jql(self, jql: str) -> None:
        self.field().click()
        self.field().fill(jql)
        self.page.wait_for_timeout(900)

    def run(self, jql: str, deadline_s: float = 60.0) -> SearchResult:
        """Type a query, run it, wait for it to settle, and time the whole thing."""
        self.type_jql(jql)
        started = time.monotonic()
        self.search_button().click()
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
