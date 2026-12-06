#!/usr/bin/env python
"""Selector doctor: report which candidate selector wins for every UI target.

Run it after `scripts/login.py`. Anything reported as MISSING is a selector in
src/jira_testkit/selectors.py that needs updating for the current Jira build.

    uv run python scripts/doctor.py
    uv run python scripts/doctor.py --url https://your-site.atlassian.net/jira/projects
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from playwright.sync_api import sync_playwright

from jira_testkit import browser as bm
from jira_testkit.apps import sidebar_app_links  # noqa: E402
from jira_testkit.config import ARTIFACTS, STATE_PATH
from jira_testkit.config import settings as _settings
from jira_testkit.diagnostics import settle
from jira_testkit.selectors import CANDIDATES, resolved_selector  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default=None, help="page to inspect (defaults to /jira/your-work)")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args()

    if not _settings.base_url:
        print("JIRA_BASE_URL is not set (see .env.example)", file=sys.stderr)
        return 2

    target_url = args.url or f"{_settings.base_url}/jira/your-work"
    ARTIFACTS.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        b = bm.launch(pw, _settings)
        ctx = bm.context(b, _settings, use_state=True)
        page = ctx.new_page()
        page.set_default_timeout(8000)
        page.goto(target_url, wait_until="domcontentloaded", timeout=60000)
        settle(page, timeout=15)

        report: dict[str, object] = {
            "url": page.url,
            "title": page.title(),
            "has_session_state": STATE_PATH.exists(),
            "targets": {},
        }
        hits, misses = {}, []
        for name in CANDIDATES:
            sel = resolved_selector(page, name, timeout=1200)
            report["targets"][name] = sel  # type: ignore[index]
            if sel:
                hits[name] = sel
            else:
                misses.append(name)

        testids = page.evaluate(
            "() => Array.from(new Set(Array.from(document.querySelectorAll('[data-testid]'))"
            ".map(e => e.getAttribute('data-testid')))).sort()"
        )
        report["data_testids"] = testids

        (ARTIFACTS / "doctor.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        (ARTIFACTS / "testids.txt").write_text("\n".join(testids), encoding="utf-8")
        page.screenshot(path=str(ARTIFACTS / "doctor.png"), full_page=False)

        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(f"page : {report['url']}")
            print(f"title: {report['title']}")
            print(f"auth : {'saved session' if STATE_PATH.exists() else 'anonymous'}")
            print(f"\n✓ {len(hits)} targets resolved, ✗ {len(misses)} missing\n")
            for name, sel in hits.items():
                print(f"  ✓ {name:26s} {sel}")
            if misses:
                print("\n  MISSING (update CANDIDATES for these):")
                for name in misses:
                    print(f"  ✗ {name}")
            apps_found = sidebar_app_links(page)
            print(f"\nsidebar apps discovered: {[a.path for a in apps_found] or 'none'}")
            if apps_found:
                print("  set JIRA_APP_PATH to one of the above to exercise it in tests")
            print(f"data-testids on page: {len(testids)}  -> {ARTIFACTS / 'testids.txt'}")
            print(f"report             : {ARTIFACTS / 'doctor.json'}")
        ctx.close()
        b.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
