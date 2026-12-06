"""Session handling: detect, save and reuse a logged-in Jira Cloud session.

Jira Cloud's web UI cannot be driven by an API token (the token only authenticates
REST), so browser tests need a saved storage_state produced by one manual login:

    uv run python scripts/login.py          # opens a window, you log in once
    uv run pytest -m "auth and smoke"

`scripts/login.py` writes .auth/state.json; the suite picks it up automatically.
"""

from __future__ import annotations

import time

from playwright.sync_api import BrowserContext, Page

from .config import AUTH_DIR, STATE_PATH, Settings

LOGIN_HOST = "id.atlassian.com"
SESSION_COOKIES = ("cloud.session.token", "tenant.session.token", "JSESSIONID")


def is_login_url(url: str) -> bool:
    return LOGIN_HOST in url or "/login" in url or "/join/user-access" in url


def has_session_cookie(ctx: BrowserContext, base_url: str) -> bool:
    cookies = ctx.cookies(base_url)
    names = {c["name"] for c in cookies}
    return any(n in names for n in SESSION_COOKIES)


def is_logged_in(page: Page, settings: Settings) -> bool:
    """Cheap check: hit /jira/your-work and see whether we bounce to the IdP."""
    page.goto(f"{_base(page)}/jira/your-work", wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(2500)
    return not is_login_url(page.url)


def _base(page: Page) -> str:
    return (page.context.base_url or "").rstrip("/")


def save_state(ctx: BrowserContext) -> str:
    AUTH_DIR.mkdir(parents=True, exist_ok=True)
    path = str(STATE_PATH)
    ctx.storage_state(path=path)
    return path


def wait_for_login(page: Page, timeout_s: int = 300) -> bool:
    """Poll until the user finishes logging in manually (headed helper only)."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if has_session_cookie(page.context, _base(page)):
            page.wait_for_timeout(1500)
            return True
        page.wait_for_timeout(2000)
        try:
            if not page.is_closed():
                continue
        except Exception:  # noqa: BLE001 - window closed by the user
            return False
    return False
