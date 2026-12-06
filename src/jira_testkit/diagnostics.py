"""Page-state observability: console errors, failed requests, DOM snapshots."""

from __future__ import annotations

import json
import re
import time

from playwright.sync_api import Page, Request, Response

from .config import ARTIFACTS

NOISE = re.compile(
    r"(Download the React DevTools|ResizeObserver loop|"
    r"favicon\.ico|net::ERR_BLOCKED_BY_CLIENT|"
    r"was preloaded using link preload but not used|"
    r"third-party cookie|Deprecation|violates the following Content Security Policy|"
    r"Permissions policy violation: unload is not allowed)",
    re.I,
)

# A console entry that merely reports an HTTP status has no URL attached; the
# NetworkRecorder is the precise instrument for those, so console assertions here
# are about JavaScript exceptions and genuine error text.
RESOURCE_LOAD = re.compile(r"Failed to load resource", re.I)

ANALYTICS = re.compile(
    r"(google-analytics|googletagmanager|doubleclick|segment\.io|mixpanel|"
    r"heap\.io|fullstory|optimizely|hotjar|datadoghq|sentry\.io|amplitude)"
)


class ConsoleRecorder:
    """Collect console errors/page errors, ignoring known vendor noise."""

    def __init__(self, page: Page):
        self.page = page
        self.errors: list[str] = []
        self.warnings: list[str] = []
        page.on("console", self._on_console)
        page.on("pageerror", self._on_pageerror)

    def _on_console(self, msg) -> None:
        text = msg.text
        if NOISE.search(text):
            return
        if msg.type == "error":
            self.errors.append(text)
        elif msg.type == "warning" and len(self.warnings) < 200:
            self.warnings.append(text)

    def _on_pageerror(self, err) -> None:
        text = str(err)
        if not NOISE.search(text):
            self.errors.append(f"pageerror: {text}")

    def clear(self) -> None:
        self.errors.clear()
        self.warnings.clear()

    def exceptions(self) -> list[str]:
        """Uncaught JavaScript exceptions and non-resource console errors.

        Resource 404s are excluded on purpose: assert those through `NetworkRecorder`,
        which knows the URL. A blanket "no console errors" gate on a vendor plugin
        page fails on Jira's own optional flag probes and gets deleted within a week.
        """
        return [e for e in self.errors if not RESOURCE_LOAD.search(e)]


class NetworkRecorder:
    """Collect 4xx/5xx responses and hard failures, excluding telemetry."""

    def __init__(self, page: Page, ignore: re.Pattern[str] = ANALYTICS):
        self.page = page
        self.ignore = ignore
        self.failures: list[dict[str, object]] = []
        page.on("response", self._on_response)
        page.on("requestfailed", self._on_failed)

    def _url(self, req: Request) -> str:
        return req.url

    def _on_response(self, resp: Response) -> None:
        url = self._url(resp.request)
        if resp.status < 400 or self.ignore.search(url):
            return
        if resp.url.startswith("data:"):
            return
        self.failures.append({"status": resp.status, "method": resp.request.method, "url": url})

    def _on_failed(self, req: Request) -> None:
        if self.ignore.search(req.url) or req.url.startswith("data:"):
            return
        self.failures.append({"status": "FAILED", "method": req.method, "url": req.url})

    def clear(self) -> None:
        self.failures.clear()

    def server_errors(self) -> list[dict[str, object]]:
        return [f for f in self.failures if isinstance(f["status"], int) and f["status"] >= 500]

    def first_party_failures(self, base_url: str) -> list[dict[str, object]]:
        return [f for f in self.failures if str(f["url"]).startswith(base_url)]


def settle(page: Page, timeout: float = 12.0, quiet_ms: int = 700) -> None:
    """Wait for Jira to stop moving: network quiet, skeletons gone, no spinners."""
    deadline = time.monotonic() + timeout
    try:
        page.wait_for_load_state("networkidle", timeout=timeout * 1000)
    except Exception:  # noqa: BLE001 - long-polling keeps sockets open forever
        pass
    for sel in ('[data-testid*="skeleton"]', '[aria-busy="true"]', ".aui-icon-wait", '[class*="loading"]'):
        try:
            page.locator(sel).first.wait_for(state="detached", timeout=2500)
        except Exception:  # noqa: BLE001
            continue
    remaining = max(0.0, deadline - time.monotonic())
    page.wait_for_timeout(min(quiet_ms, remaining * 1000))


def snapshot(page: Page, name: str) -> dict[str, str]:
    """Persist a DOM dump, a screenshot and basic metrics for a failing test."""
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^\w.-]+", "_", name)[:80]
    html_path = ARTIFACTS / f"{safe}.html"
    png_path = ARTIFACTS / f"{safe}.png"
    html_path.write_text(page.content(), encoding="utf-8")
    try:
        page.screenshot(path=str(png_path), full_page=False)
    except Exception:  # noqa: BLE001 - page may be closing
        pass
    meta = {
        "url": page.url,
        "title": page.title(),
        "viewport": f"{page.viewport_size}",
        "artifacts": [str(html_path), str(png_path)],
    }
    (ARTIFACTS / f"{safe}.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return {"html": str(html_path), "png": str(png_path), **meta}
