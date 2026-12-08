"""Jira Cloud Playwright test suite — shared fixtures.

Layers:
  settings  → environment/.env
  browser   → one Chromium/Chrome per session
  context   → one per test (storage_state applied when available)
  anon_*    → a context with no session, for login/redirect/error tests
  api       → REST client (Basic auth, email + API token)
"""

from __future__ import annotations

import sys
import uuid
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from playwright.sync_api import Browser, BrowserContext, Page, Playwright, sync_playwright
from playwright.sync_api import Error as PlaywrightError

from jira_testkit import browser as bm
from jira_testkit.api import JiraApi, api_client
from jira_testkit.config import ARTIFACTS, AUTH_DIR, STATE_PATH, Settings
from jira_testkit.config import settings as _settings
from jira_testkit.diagnostics import ConsoleRecorder, NetworkRecorder, snapshot
from jira_testkit.pages import (
    CreateDialog,
    IssuePage,
    IssueSearchPage,
    LoginPage,
    NavBar,
    ProjectsPage,
    SearchDialog,
    YourWorkPage,
)


# ---------------------------------------------------------------- collection
def pytest_collection_modifyitems(config, items):
    """Fail loudly-but-cheaply: skip what cannot run, with the reason."""
    s = _settings
    for item in items:
        kws = set(item.keywords)
        if "api" in kws and not s.has_api_creds:
            item.add_marker(pytest.mark.skip(reason="no JIRA_EMAIL/JIRA_API_TOKEN in .env"))
        if "auth" in kws and not STATE_PATH.exists():
            item.add_marker(pytest.mark.skip(reason="no .auth/state.json - run `uv run python scripts/login.py`"))
        if "write" in kws and not s.allow_write:
            item.add_marker(pytest.mark.skip(reason="set JIRA_ALLOW_WRITE=1 to run mutating tests"))
        if "destructive" in kws and not s.allow_logout:
            item.add_marker(
                pytest.mark.skip(
                    reason="set JIRA_ALLOW_LOGOUT=1 to run this: it revokes the saved session "
                    "server-side, so re-run scripts/login.py afterwards"
                )
            )


# ------------------------------------------------------------------ settings
@pytest.fixture(scope="session")
def settings() -> Settings:
    if not _settings.base_url:
        pytest.exit("JIRA_BASE_URL is not set (see .env.example)", returncode=2)
    return _settings


@pytest.fixture(scope="session")
def site(settings: Settings) -> str:
    return settings.base_url


# ------------------------------------------------------------------- browser
@pytest.fixture(scope="session")
def playwright_instance() -> Iterator[Playwright]:
    with sync_playwright() as pw:
        yield pw


# If the browser goes away mid-run, every later test fails with TargetClosedError and
# buries the real cause. Track it and stop with one sentence instead of eighty failures.
_BROWSER = {"closed": False}


@pytest.fixture(scope="session")
def browser(playwright_instance: Playwright, settings: Settings) -> Iterator[Browser]:
    _BROWSER["closed"] = False
    b = bm.launch(playwright_instance, settings)
    b.on("disconnected", lambda *_: _BROWSER.update(closed=True))
    yield b
    try:
        b.close()
    except Exception:  # noqa: BLE001 - already gone
        pass


@pytest.fixture()
def context(browser: Browser, settings: Settings) -> Iterator[BrowserContext]:
    ctx = bm.context(browser, settings)
    bm.start_trace(ctx, settings, name="trace")
    yield ctx
    bm.stop_trace(ctx, settings, name="trace")
    ctx.close()


def _session_ok_in_browser(browser: Browser, settings: Settings) -> bool:
    """Fallback check performed inside Chrome, for networks with a proxy CA.

    Playwright's request client runs in the Node driver and uses Node's CA list, so on
    a TLS-inspecting network it cannot even connect. Chrome trusts the corporate root
    through the OS keychain, so ask from inside a page instead.
    """
    ctx = bm.context(browser, settings, storage_state=str(STATE_PATH), use_state=False)
    try:
        page = ctx.new_page()
        page.goto(f"{settings.base_url}/jira/for-you", wait_until="domcontentloaded", timeout=60000)
        status = page.evaluate(
            """async () => {
                 try {
                   const r = await fetch('/rest/api/3/myself', {headers: {Accept: 'application/json'}});
                   return r.status;
                 } catch (e) { return 0; }
               }"""
        )
        return status == 200
    except Exception:  # noqa: BLE001 - unreachable, not a session verdict
        return False
    finally:
        ctx.close()


@pytest.fixture(scope="session")
def session_valid(playwright_instance: Playwright, settings: Settings, browser: Browser) -> bool:
    """Is the saved cookie jar still accepted by the server?

    A single authenticated REST call answers it. Jira revokes session tokens
    server-side (e.g. after a real logout), so a state file can look fine on disk
    and still be worthless - worth one request to distinguish. If the Node driver
    cannot reach the site at all (proxy certificate), the same question is asked
    from inside the browser before concluding anything.
    """
    if not STATE_PATH.exists():
        return False
    ctx = playwright_instance.request.new_context(
        base_url=settings.base_url,
        extra_http_headers={"Accept": "application/json"},
        storage_state=str(STATE_PATH),
        ignore_https_errors=settings.ignore_https_errors,
    )
    try:
        return ctx.get("/rest/api/3/myself").status == 200
    except PlaywrightError as exc:
        if "certificate" in str(exc).lower() or "ssl" in str(exc).lower():
            return _session_ok_in_browser(browser, settings)
        return False
    finally:
        ctx.dispose()


@pytest.fixture()
def page(context: BrowserContext, settings: Settings, session_valid: bool) -> Iterator[Page]:
    if _BROWSER["closed"]:
        pytest.exit(
            "the browser was closed during the run. A headed run opens real Chrome windows - "
            "closing them kills every following test. Re-run and leave the windows alone.",
            returncode=1,
        )
    if not session_valid:
        pytest.skip(
            "the saved session in .auth/state.json is expired or revoked "
            "(server says 401) - run `uv run python scripts/login.py` and re-run"
        )
    p = context.new_page()
    p.set_default_timeout(settings.timeout_ms)
    p.set_default_navigation_timeout(settings.nav_timeout_ms)
    yield p
    p.close()


@pytest.fixture()
def anon_context(browser: Browser, settings: Settings) -> Iterator[BrowserContext]:
    """A guest context: no cookies, no storage state."""
    ctx = bm.context(browser, settings, use_state=False)
    yield ctx
    ctx.close()


@pytest.fixture()
def anon_page(anon_context: BrowserContext, settings: Settings) -> Iterator[Page]:
    p = anon_context.new_page()
    p.set_default_timeout(settings.timeout_ms)
    p.set_default_navigation_timeout(settings.nav_timeout_ms)
    yield p
    p.close()


# -------------------------------------------------------------- observability
@pytest.fixture()
def console(page: Page) -> ConsoleRecorder:
    return ConsoleRecorder(page)


@pytest.fixture()
def net(page: Page) -> NetworkRecorder:
    return NetworkRecorder(page)


# ------------------------------------------------------------------ page objs
@pytest.fixture()
def ui(page: Page, settings: Settings) -> SimpleNamespace:
    return SimpleNamespace(
        page=page,
        settings=settings,
        nav=NavBar(page, settings),
        login=LoginPage(page, settings),
        your_work=YourWorkPage(page, settings),
        projects=ProjectsPage(page, settings),
        create=CreateDialog(page, settings),
        issue=IssuePage(page, settings),
        search=SearchDialog(page, settings),
        issues=IssueSearchPage(page, settings),
    )


# ----------------------------------------------------------------------- REST
@pytest.fixture(scope="session")
def api_ctx(playwright_instance: Playwright, settings: Settings) -> Iterator[SimpleNamespace]:
    if not settings.has_api_creds:
        pytest.skip("JIRA_API_TOKEN not configured")
    client, ctx = api_client(playwright_instance, settings)
    yield SimpleNamespace(api=client, ctx=ctx)
    ctx.dispose()


@pytest.fixture(scope="session")
def api(api_ctx: SimpleNamespace) -> JiraApi:
    return api_ctx.api


@pytest.fixture(scope="session")
def me(api: JiraApi) -> dict[str, Any]:
    return api.myself()


@pytest.fixture(scope="session")
def project_key(api: JiraApi, settings: Settings) -> str:
    """A project the token can see; JIRA_PROJECT_KEY overrides discovery."""
    if settings.project_key:
        return settings.project_key
    projects = api.projects(limit=50)
    if not projects:
        pytest.skip("no project visible to this API token")
    for candidate in projects:
        try:
            api.issue_types(candidate["key"])
            return candidate["key"]
        except Exception:  # noqa: BLE001 - keep probing for a creatable project
            continue
    return projects[0]["key"]


@pytest.fixture(scope="session")
def project(api: JiraApi, project_key: str) -> dict[str, Any]:
    return api.project(project_key)


# --------------------------------------------------------------- test factory
class IssueFactory:
    """Create issues through the API and guarantee they are deleted afterwards."""

    def __init__(self, api: JiraApi, project_key: str, issue_type: str = "Task"):
        self.api = api
        self.project_key = project_key
        self.issue_type = issue_type
        self.created: list[str] = []

    def __call__(self, summary_prefix: str = "pw", **kw: Any) -> tuple[str, str]:
        marker = f"{summary_prefix}-{uuid.uuid4().hex[:8]}"
        kw.setdefault("issue_type", self.issue_type)
        issue = self.api.create_issue(self.project_key, f"[{marker}] automated test issue", **kw)
        self.created.append(issue["key"])
        return issue["key"], marker

    def track(self, key: str) -> str:
        """Register an issue created through the UI so teardown deletes it."""
        self.created.append(key)
        return key

    def cleanup(self) -> list[str]:
        errors = []
        for key in self.created:
            try:
                self.api.delete_issue(key)
            except Exception as exc:  # noqa: BLE001 - report, don't fail teardown
                errors.append(f"{key}: {exc}")
        self.created.clear()
        return errors


@pytest.fixture(scope="session")
def new_issue_type(api: JiraApi, project_key: str) -> str:
    """Pick the issue type the site actually offers for new issues."""
    try:
        types = [t for t in api.issue_types(project_key) if not t.get("subtask")]
    except Exception:  # noqa: BLE001 - createmeta may be restricted
        return "Task"
    names = [t["name"] for t in types]
    for pref in ("Task", "Story", "Bug", "Task"):
        if pref in names:
            return pref
    if names:
        return names[0]
    return "Task"


@pytest.fixture(scope="session")
def factory(api: JiraApi, project_key: str, new_issue_type: str) -> Iterator[IssueFactory]:
    f = IssueFactory(api, project_key, new_issue_type)
    yield f
    leftovers = f.cleanup()
    if leftovers:
        print("\nWARNING: could not delete issues:", leftovers)


@pytest.fixture()
def issue(factory: IssueFactory) -> tuple[str, str]:
    return factory("browser")


# A headed run opens real windows; if they are closed (or the machine sleeps), every
# following test dies with TargetClosedError and buries the cause. Three in a row is
# treated as interference, not as three independent product failures.
_TARGET_CLOSED_STREAK = {"count": 0, "max": 3}


def pytest_runtest_logreport(report):
    if report.when != "call":
        return
    text = str(report.longrepr or "")
    if "TargetClosedError" in text or "ERR_ABORTED" in text:
        _TARGET_CLOSED_STREAK["count"] += 1
        if _TARGET_CLOSED_STREAK["count"] >= _TARGET_CLOSED_STREAK["max"]:
            pytest.exit(
                "the browser is being closed from outside the run "
                f"({_TARGET_CLOSED_STREAK['count']} consecutive TargetClosedError failures). "
                "Headed runs open real Chrome windows: leave them alone, keep the machine "
                "awake, and re-run. Use JIRA_HEADLESS=1 for a run nobody can disturb.",
                returncode=1,
            )
    else:
        _TARGET_CLOSED_STREAK["count"] = 0


# --------------------------------------------------------- failure artifacts
@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.failed or (report.when == "teardown" and report.failed):
        page = item.funcargs.get("page") or item.funcargs.get("anon_page")
        if page is not None and not page.is_closed():
            try:
                info = snapshot(page, f"{item.nodeid}")
                report.sections.append(("browser snapshot", str(info)))
            except Exception:  # noqa: BLE001
                pass


@pytest.fixture(scope="session", autouse=True)
def _clean_artifacts():
    """Clear stale failure artifacts without destroying unrelated files.

    `rmtree` here would also unlink a logfile someone redirected into
    artifacts/, which looks like the run silently produced nothing.
    """
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    if "--keep-artifacts" not in sys.argv:
        for pattern in ("*.png", "*.html", "*.json", "*.txt"):
            for stale in ARTIFACTS.glob(pattern):
                stale.unlink(missing_ok=True)
    AUTH_DIR.mkdir(parents=True, exist_ok=True)
    (AUTH_DIR / ".gitignore").write_text("state.json\nchrome-profile/\ntraces/\nvideo/\n")
    yield
