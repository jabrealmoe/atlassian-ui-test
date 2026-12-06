"""Browser/context construction shared by the suite and the helper scripts."""

from __future__ import annotations

from typing import Any

from playwright.sync_api import Browser, BrowserContext, Playwright

from .config import AUTH_DIR, STATE_PATH, Settings

CHROME_CHANNEL = "chrome"  # use the installed Chrome build; falls back to bundled Chromium

UA_SUFFIX = ""


def launch(playwright: Playwright, settings: Settings) -> Browser:
    """Headless on CI, headed when debugging (JIRA_HEADLESS=0)."""
    args = [
        "--disable-blink-features=AutomationControlled",
        "--disable-dev-shm-usage",
    ]
    try:
        return playwright.chromium.launch(
            channel=CHROME_CHANNEL, headless=settings.headless, slow_mo=settings.slow_mo, args=args
        )
    except Exception:  # noqa: BLE001 - channel not installed
        return playwright.chromium.launch(headless=settings.headless, slow_mo=settings.slow_mo, args=args)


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
        "ignore_https_errors": False,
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
