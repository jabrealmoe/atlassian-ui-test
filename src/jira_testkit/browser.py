"""Browser/context construction shared by the suite and the helper scripts."""

from __future__ import annotations

from typing import Any

from playwright.sync_api import Browser, BrowserContext, Playwright

from .config import AUTH_DIR, STATE_PATH, Settings


def launch(playwright: Playwright, settings: Settings) -> Browser:
    """Launch the configured browser channel, headless on CI (JIRA_HEADLESS=0 for headed).

    Default is the installed Google Chrome, because that is what users run. Bundled
    Chromium is a *fallback*, not the default - and the fallback announces itself,
    since a silent switch to a different engine is exactly the kind of difference that
    turns a green suite into a lying one.
    """
    args = [
        "--disable-blink-features=AutomationControlled",
        "--disable-dev-shm-usage",
    ]
    channel = settings.browser_channel
    if channel:
        try:
            return playwright.chromium.launch(
                channel=channel, headless=settings.headless, slow_mo=settings.slow_mo, args=args
            )
        except Exception as exc:  # noqa: BLE001 - channel not installed on this machine
            if not settings.browser_fallback:
                raise RuntimeError(
                    f"browser channel {channel!r} is not available on this machine.\n"
                    "  Recommended: install Google Chrome (the suite needs no Playwright "
                    "browser download).\n"
                    "  Alternative: JIRA_BROWSER_CHANNEL=chromium plus a one-off "
                    "`uv run playwright install chromium`, then JIRA_BROWSER_FALLBACK=1."
                ) from exc
            print(
                f"\n[browser] channel={channel!r} unavailable ({type(exc).__name__}) - "
                "falling back to bundled Chromium. Install Chrome, or run "
                "`uv run playwright install chromium` and set JIRA_BROWSER_CHANNEL=chromium.",
                flush=True,
            )
    return playwright.chromium.launch(headless=settings.headless, slow_mo=settings.slow_mo, args=args)


def describe(browser: Browser) -> tuple[str, str]:
    """(product, version) reported by the browser itself, via CDP.

    `browser.browser_type.executable_path` is NOT evidence: with a channel set it
    still reports the bundled path. `Browser.getVersion` answers `Chrome/158...`
    versus `HeadlessChrome/159...` - i.e. installed Chrome versus bundled Chromium.
    """
    ctx = browser.new_context()
    try:
        page = ctx.new_page()
        cdp = ctx.new_cdp_session(page)
        return cdp.send("Browser.getVersion")["product"], browser.version
    finally:
        ctx.close()


def context(
    browser: Browser,
    settings: Settings,
    *,
    storage_state: str | None = None,
    viewport: tuple[int, int] | None = None,
    use_state: bool = True,
) -> BrowserContext:
    kwargs: dict[str, Any] = {
        "base_url": settings.base_url or None,
        "locale": settings.locale,
        "timezone_id": settings.tz,
        "viewport": viewport or {"width": settings.viewport_w, "height": settings.viewport_h},
        "ignore_https_errors": settings.ignore_https_errors,
        "java_script_enabled": True,
        "extra_http_headers": {"Accept-Language": f"{settings.locale},en;q=0.9"},
    }
    state = storage_state or (str(STATE_PATH) if use_state and STATE_PATH.exists() else None)
    if state:
        kwargs["storage_state"] = state
    if settings.video:
        (AUTH_DIR / "video").mkdir(parents=True, exist_ok=True)
        kwargs["record_video_dir"] = str(AUTH_DIR / "video")
        kwargs["record_video_size"] = {"width": 1280, "height": 720}
    return browser.new_context(**kwargs)


def start_trace(ctx: BrowserContext, settings: Settings, name: str = "trace") -> None:
    if settings.trace:
        ctx.tracing.start(screenshots=True, snapshots=True, sources=True)


def stop_trace(ctx: BrowserContext, settings: Settings, name: str = "trace") -> None:
    if settings.trace:
        (AUTH_DIR / "traces").mkdir(parents=True, exist_ok=True)
        ctx.tracing.stop(path=str(AUTH_DIR / "traces" / f"{name}.zip"))
