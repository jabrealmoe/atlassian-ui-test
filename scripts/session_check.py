#!/usr/bin/env python
"""Minimal check: is the saved session still usable? One request, ~5 seconds.

    uv run python scripts/session_check.py                 # default site
    JIRA_ENV=dev uv run python scripts/session_check.py    # dev tenant

Exits 0 when the session authenticates, 1 when it does not, 2 on a configuration
problem. The check runs inside the browser (Chrome's trust store), so it also works
on networks that TLS-intercept - see scripts/tls_check.py for that.

Why this rather than just looking at .auth/state.json: the file can be present and
well-formed while the server has already revoked the token (a real logout does
exactly that), so only a request settles it.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from playwright.sync_api import sync_playwright  # noqa: E402

from jira_testkit import browser as bm  # noqa: E402
from jira_testkit.config import STATE_PATH  # noqa: E402
from jira_testkit.config import settings as _settings


def main() -> int:
    if not _settings.base_url:
        print("JIRA_BASE_URL is not set (see .env.example)", file=sys.stderr)
        return 2
    if not STATE_PATH.exists():
        print(f"no session file at {STATE_PATH}")
        print(
            f"run: {'JIRA_ENV=' + _settings.env_name + ' ' if _settings.env_name else ''}"
            "uv run python scripts/login.py"
        )
        return 1

    print(f"site    : {_settings.base_url}")
    print(f"session : {STATE_PATH}")
    print(f"env     : {_settings.env_name or 'default'}")

    with sync_playwright() as pw:
        browser = bm.launch(pw, _settings)
        ctx = bm.context(browser, _settings, use_state=True)
        page = ctx.new_page()
        try:
            page.goto(f"{_settings.base_url}/jira/for-you", wait_until="domcontentloaded", timeout=60000)
            landed_url = page.url
            result = page.evaluate(
                """async () => {
                     try {
                       const r = await fetch('/rest/api/3/myself', {headers: {Accept: 'application/json'}});
                       let body = null;
                       try { body = await r.json(); } catch (e) { body = null; }
                       return {status: r.status, me: body};
                     } catch (e) {
                       return {status: 0, me: null, error: String(e)};
                     }
                   }"""
            )
        finally:
            ctx.close()
            browser.close()

    status = result.get("status")
    me = result.get("me") or {}
    if status == 200 and me.get("accountId"):
        print("status  : 200 OK")
        print(f"identity: {me.get('displayName')} <{me.get('emailAddress')}>")
        print("\nVALID - the suite's auth/read/app layers can run.")
        return 0

    print(f"status  : {status or 'no response'}")
    if result.get("error"):
        print(f"error   : {result['error'][:200]}")
    if "/login" in landed_url:
        print(f"landed  : {landed_url[:120]}")
    print("\nDEAD or unusable - re-run scripts/login.py for this environment.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
