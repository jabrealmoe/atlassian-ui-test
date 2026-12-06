"""Marketplace / Forge app pages inside Jira.

Forge apps render in a cross-origin iframe (`hosted-resources-iframe`), and their
URLs contain per-instance UUIDs:

    /jira/apps/<appId>/<moduleKey>/<view>

Those UUIDs differ on every tenant, so nothing here is hardcoded. The app path is
either supplied by config (`JIRA_APP_PATH`) or discovered from the sidebar, whose
nav items carry the module path inside their `data-testid`:

    NAV4_app_/jira/apps/<appId>/<moduleKey>/jql-search-view
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from playwright.sync_api import Frame, FrameLocator, Page

from . import selectors as S
from .config import Settings
from .diagnostics import settle

APP_TESTID = re.compile(r"^NAV4_app_(?P<path>/jira/apps/[^\s]+)$")
IN_APP_ERROR = re.compile(r"(404\s*:\s*error|an error occurred|something went wrong|not found)", re.I)


@dataclass(frozen=True)
class AppTarget:
    """One plugin under test: a name, its module path, and the views to exercise."""

    name: str
    path: str
    views: tuple[str, ...] = ()

    @property
    def is_configured(self) -> bool:
        return bool(self.path)

    def urls(self) -> list[str]:
        return view_urls(self.path, self.views) if self.path else []


def configured_targets(settings: Settings) -> list[AppTarget]:
    """Apps to exercise, from JIRA_APPS (multi) or JIRA_APP_NAME/PATH (single).

    JIRA_APPS="ScriptRunner=/jira/apps/<id>/<key>;Checklists=/jira/apps/<id>/<key>"
    A bare path is accepted too, and named that way it becomes the app's label.
    """
    raw = (settings.apps or "").strip()
    targets: list[AppTarget] = []
    if raw:
        for chunk in raw.split(";"):
            chunk = chunk.strip()
            if not chunk:
                continue
            name, _, path = chunk.partition("=")
            if path:
                targets.append(AppTarget(name=name.strip(), path=path.strip(), views=settings.app_views))
            else:
                targets.append(AppTarget(name=chunk, path=chunk, views=settings.app_views))
    if not targets:
        targets.append(
            AppTarget(
                name=settings.app_name or "app",
                path=settings.app_path,
                views=settings.app_views,
            )
        )
    return targets


def target_or_skip(settings: Settings, name: str) -> AppTarget:
    for target in configured_targets(settings):
        if target.name.lower() == name.lower():
            return target
    raise KeyError(f"no configured app named {name!r}")


@dataclass(frozen=True)
class AppLink:
    path: str
    label: str = ""

    @property
    def module(self) -> str:
        return self.path.rstrip("/").rsplit("/", 1)[-1]

    @property
    def url_path(self) -> str:
        return self.path


def sidebar_app_links(page: Page) -> list[AppLink]:
    """Every app entry the sidebar exposes, as (path, label)."""
    raw = page.evaluate(
        """() => Array.from(document.querySelectorAll("[data-testid^='NAV4_app_']"))
             .map(e => ({tid: e.getAttribute('data-testid'),
                         text: (e.innerText || '').trim().replace(/\\s+/g, ' ')}))"""
    )
    links: list[AppLink] = []
    for item in raw or []:
        m = APP_TESTID.match((item.get("tid") or "").strip())
        if not m:
            continue
        label = re.sub(APP_TESTID.pattern, "", item.get("tid", "")).strip()
        links.append(AppLink(path=m.group("path"), label=(item.get("text") or label)[:80]))
    # de-duplicate, keeping order
    seen: set[str] = set()
    unique = []
    for link in links:
        if link.path not in seen:
            seen.add(link.path)
            unique.append(link)
    return unique


def discover_app(page: Page, settings: Settings, name: str | None = None) -> AppLink | None:
    """Find an app: a configured path wins, otherwise search the sidebar by name."""
    wanted = (name or settings.app_name or "").lower()
    for target in configured_targets(settings):
        if target.path and (name is None or target.name.lower() == wanted):
            return AppLink(path=target.path, label=target.name)
    for link in sidebar_app_links(page):
        haystack = f"{link.label} {link.path}".lower()
        if wanted and wanted in haystack:
            return link
    return None


def open_any_app_page(page: Page, settings: Settings, name: str | None = None) -> AppLink | None:
    """Load a page that renders the sidebar, then locate the app."""
    page.goto(f"{settings.base_url}/jira/for-you", wait_until="domcontentloaded", timeout=settings.nav_timeout_ms)
    settle(page, timeout=15)
    return discover_app(page, settings, name)


def view_urls(path: str, views: tuple[str, ...]) -> list[str]:
    """Append configured view names to a module path, without doubling the segment.

    `/jira/apps/<id>/<key>` + `jql-search-view` -> `/jira/apps/<id>/<key>/jql-search-view`
    `/jira/apps/<id>/<key>/jql-search-view` + the same view -> unchanged.
    """
    base = path.rstrip("/")
    if views and base.rsplit("/", 1)[-1] in views:
        base = base.rsplit("/", 1)[0]
    return [f"{base}/{view}" for view in views] or [base]


def app_frame(page: Page) -> Frame | None:
    """The Forge iframe hosting app UI, if the page has one."""
    for frame in page.frames[1:]:
        if "atlassian" in frame.url and page.url.split("/jira/apps/")[-1][:8] in frame.url:
            return frame
    for frame in page.frames[1:]:
        if "cdn.prod.atlassian" in frame.url or "forge" in frame.url:
            return frame
    return None


def frame_locator(page: Page) -> FrameLocator:
    """Locator rooted in the Forge iframe, for use with get_by_* calls."""
    for sel in S.css("forge_iframe"):
        if page.locator(sel).count():
            return page.frame_locator(sel)
    return page.frame_locator("iframe")


def frame_body(page: Page) -> str:
    frame = app_frame(page)
    if frame is None:
        return ""
    try:
        return frame.locator("body").inner_text()
    except Exception:  # noqa: BLE001 - frame may be detaching
        return ""


def has_in_app_error(text: str) -> bool:
    return bool(IN_APP_ERROR.search(text))


def app_error_detail(page: Page) -> str:
    """The app's own error banner text, if any (Forge 404s look like this)."""
    return " | ".join(line.strip() for line in frame_body(page).splitlines() if line.strip())[:400]
