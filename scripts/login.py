#!/usr/bin/env python
"""One-time interactive login: opens a real window, you sign in, state is saved.

    uv run python scripts/login.py

Writes ./.auth/state.json — the cookie jar the whole browser suite replays.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from playwright.sync_api import sync_playwright

from jira_testkit.config import STATE_PATH
from jira_testkit.config import settings as _settings


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default=_settings.base_url, help="Jira site base URL")
    ap.add_argument("--timeout", type=int, default=600, help="seconds to wait for you to log in")
    args = ap.parse_args()

    if not args.url:
        print("JIRA_BASE_URL is not set; pass --url https://yoursite.atlassian.net", file=sys.stderr)
        return 2

    with sync_playwright() as pw:
        channel = _settings.browser_channel
        browser = (
            pw.chromium.launch(channel=channel, headless=False)
            if channel
            else pw.chromium.launch(headless=False)
        )
        ctx = browser.new_context(
            viewport={"width": 1440, "height": 900},
            ignore_https_errors=_settings.ignore_https_errors,
            locale=_settings.locale,
            timezone_id=_settings.tz,
        )
        page = ctx.new_page()
        page.goto(f"{args.url}/jira/your-work", wait_until="domcontentloaded", timeout=60000)
        print(f"→ Log in in the window that just opened ({args.url}). Waiting {args.timeout}s…")

        deadline = args.timeout
        waited = 0
        logged_in = False
        try:
            while waited < deadline:
                page.wait_for_timeout(3000)
                waited += 3
                cookies = {c["name"] for c in ctx.cookies(args.url)}
                if {"cloud.session.token", "tenant.session.token"} & cookies:
                    logged_in = True
                    break
                if waited % 30 == 0:
                    print(f"   … still waiting ({waited}s)")
        except Exception as exc:  # noqa: BLE001 - user closed the window
            print(f"login aborted: {type(exc).__name__} (window closed before sign-in completed)", file=sys.stderr)
            print("nothing was saved. Re-run: uv run python scripts/login.py", file=sys.stderr)
            return 1

        if not logged_in:
            print("timed out without a session cookie", file=sys.stderr)
            return 1

        # Confirm the session actually authorises Jira, then persist it.
        page.goto(f"{args.url}/jira/your-work", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(4000)

        # Ask from inside the page. page.request.get() is sent by Playwright's Node
        # driver, which uses Node's bundled CA list - so behind a TLS-inspecting proxy
        # it fails with "unable to get local issuer certificate" even though Chrome
        # (macOS keychain) reaches the site fine. An in-page fetch uses Chrome's trust
        # store and the session's own cookies.
        who = page.evaluate(
            """async () => {
                 try {
                   const r = await fetch('/rest/api/3/myself', {headers: {Accept: 'application/json'}});
                   return {ok: r.ok, status: r.status, body: r.ok ? await r.json() : null};
                 } catch (e) {
                   return {ok: false, status: 0, body: null, error: String(e)};
                 }
               }"""
        )
        identity = who.get("body") if who.get("ok") else None
        if identity is None:
            print(f"  (identity check returned HTTP {who.get('status')} - session still saved)")
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        ctx.storage_state(path=str(STATE_PATH))
        print(f"✓ session saved to {STATE_PATH}")
        if identity:
            print(f"  identity: {identity.get('displayName')} <{identity.get('emailAddress')}>")
        ctx.close()
        browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
