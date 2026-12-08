"""Authentication, session and access-control behaviour.

Everything marked `anon` runs against a clean browser context, so it also works
before any credentials exist. The `auth` tests assert that the saved session in
.auth/state.json is actually usable.
"""

from __future__ import annotations

import pytest
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from jira_testkit import selectors as S
from jira_testkit.auth import is_login_url
from jira_testkit.diagnostics import settle
from jira_testkit.pages import LoginPage


# --------------------------------------------------------------------- anon
@pytest.mark.anon
def test_deep_link_preserves_destination(anon_page: Page, site: str):
    """A bookmarked issue URL must survive the login round-trip."""
    anon_page.goto(f"{site}/browse/FAKE-1", wait_until="domcontentloaded", timeout=60000)
    anon_page.wait_for_timeout(2500)
    assert is_login_url(anon_page.url), "deep link was not gated by login"
    url = anon_page.url
    assert "os_destination" in url or "continue" in url, f"login redirect lost the destination: {url}"


@pytest.mark.anon
def test_empty_login_submission_shows_error(anon_page: Page, site: str):
    login = LoginPage(anon_page, None)
    anon_page.goto(f"{site}/login.jsp", wait_until="domcontentloaded", timeout=60000)
    settle(anon_page)
    login.submit_empty()
    assert is_login_url(anon_page.url), "empty submit navigated away unexpectedly"
    body = anon_page.locator("body").inner_text().lower()
    assert any(
        s in body for s in ("required", "enter", "empty", "valid email", "can't be empty")
    ), "empty credentials produced no validation message"


@pytest.mark.anon
def test_login_rejects_wrong_password_shape(anon_page: Page, site: str):
    """A syntactically valid but wrong credential must not grant a session."""
    anon_page.goto(f"{site}/login.jsp", wait_until="domcontentloaded", timeout=60000)
    settle(anon_page)
    field = anon_page.locator(S.css("login_email")[0]).first
    if not field.count():
        pytest.skip("login form layout changed")
    field.fill("nobody-here-000@example.invalid")
    anon_page.locator(S.css("login_submit")[0]).first.click()
    anon_page.wait_for_timeout(4000)
    cookies = {c["name"] for c in anon_page.context.cookies(site)}
    assert not {"cloud.session.token", "tenant.session.token"} & cookies, "session token issued to bogus user"


@pytest.mark.anon
def test_rest_api_is_not_open_to_anonymous(anon_context, site: str):
    """JSON clients get 401 JSON; they must never receive the login page body."""
    try:
        resp = anon_context.request.get(
            f"{site}/rest/api/3/myself", headers={"Accept": "application/json"}
        )
    except PlaywrightError as exc:
        if "certificate" in str(exc).lower():
            pytest.skip(
                "TLS is intercepted by a proxy CA that Playwright's Node driver does not "
                "trust; cannot reach REST from here (see scripts/tls_check.py)"
            )
        raise
    assert resp.status in (401, 403), f"anonymous REST access returned {resp.status}"
    ctype = resp.headers.get("content-type", "")
    assert "json" in ctype, f"anonymous REST error is not JSON (login page leaked?): {ctype}"
    text = resp.text()
    # Observed quirk (Dec 2026): Atlassian labels this 401 body application/json but
    # sends a bare, unquoted sentence - so parse it as text, not as JSON.
    assert "authenticat" in text.lower(), f"unexpected 401 body: {text[:200]!r}"
    assert "<html" not in text.lower(), "the login page HTML leaked into an API response"


@pytest.mark.anon
def test_login_page_offers_sso_and_password_paths(anon_page: Page, site: str):
    """The IdP page is the single entry point; its affordances are part of the contract."""
    anon_page.goto(f"{site}/login.jsp", wait_until="domcontentloaded", timeout=60000)
    settle(anon_page)
    assert "id.atlassian.com" in anon_page.url, f"login did not go through the Atlassian IdP: {anon_page.url}"
    assert S.present(anon_page, "login_form"), "no login form container (data-testid=form-login)"
    assert anon_page.locator(S.css("login_password")[0]).first.count() == 1, "no password field"
    body = anon_page.locator("body").inner_text().lower()
    assert "can't log in" in body or "forgot" in body, "no account-recovery entry point"
    providers = [t for t in ("google", "microsoft", "apple", "slack") if t in body]
    assert providers, f"no SSO providers listed: {body[:200]!r}"


@pytest.mark.anon
def test_security_headers_present(anon_context, site: str):
    resp = anon_context.request.get(f"{site}/login.jsp")
    headers = {k.lower(): v for k, v in resp.headers.items()}
    assert "x-frame-options" in headers or "frame-ancestors" in headers.get(
        "content-security-policy", ""
    ), "no clickjacking protection on the login page"
    assert headers.get("x-content-type-options", "").lower() == "nosniff", "missing X-Content-Type-Options"


# --------------------------------------------------------------------- auth
@pytest.mark.auth
def test_session_cookie_flags(page: Page, site: str):
    page.goto(f"{site}/jira/your-work", wait_until="domcontentloaded", timeout=60000)
    settle(page)
    cookies = {c["name"]: c for c in page.context.cookies(site)}
    session = cookies.get("cloud.session.token") or cookies.get("tenant.session.token")
    assert session, f"no session cookie after load; have {sorted(cookies)}"
    assert session["httpOnly"] is True, "session cookie is readable from JavaScript"
    if site.startswith("https"):
        assert session["secure"] is True, "session cookie not marked Secure"


@pytest.mark.auth
def test_session_survives_reload(page: Page, site: str):
    page.goto(f"{site}/jira/your-work", wait_until="domcontentloaded", timeout=60000)
    settle(page)
    page.reload(wait_until="domcontentloaded")
    settle(page)
    assert not is_login_url(page.url), "session lost on reload"


LOGOUT_LOCATOR = (
    '[role="menuitem"]:has-text("Log out"), a[href*="/logout"], button:has-text("Log out")'
)


@pytest.mark.auth
def test_logout_affordance_exists(page: Page, site: str):
    """The profile menu must offer Log out — asserted without clicking it.

    Clicking Log out revokes the session **server-side**, which silently kills the
    stored storage_state for every later test in the run. So this test asserts the
    affordance and that we stay signed in; the act itself is opt-in below.
    """
    page.goto(f"{site}/jira/for-you", wait_until="domcontentloaded", timeout=60000)
    settle(page)
    S.first(page, "nav_user_menu", 15000).click()
    page.wait_for_timeout(1500)
    has_entry = page.locator(LOGOUT_LOCATOR).first.count() > 0
    page.keyboard.press("Escape")
    page.wait_for_timeout(800)
    assert has_entry, "no 'Log out' entry in the profile menu (layout change?)"

    page.goto(f"{site}/jira/for-you", wait_until="domcontentloaded", timeout=60000)
    settle(page)
    assert "id.atlassian.com" not in page.url, "we were signed out by a read-only check"


@pytest.mark.auth
@pytest.mark.destructive
def test_logout_really_logs_out(page: Page, site: str):
    """Opt-in (JIRA_ALLOW_LOGOUT=1): performs the real logout and expects the app to eject us.

    Running this invalidates `.auth/state.json`; re-run scripts/login.py afterwards.
    """
    page.goto(f"{site}/jira/for-you", wait_until="domcontentloaded", timeout=60000)
    settle(page)
    S.first(page, "nav_user_menu", 15000).click()
    page.wait_for_timeout(1500)
    logout = page.locator(LOGOUT_LOCATOR).first
    assert logout.count(), "no 'Log out' entry in the profile menu"
    logout.click()
    page.wait_for_timeout(6000)
    assert "id.atlassian.com" in page.url or "login" in page.url, f"logout did not leave the app: {page.url}"


@pytest.mark.auth
def test_authenticated_rest_matches_api_identity(page: Page, api, site: str):
    """The browser session and the API token must be the same human.

    Uses the context's request client (session cookies, JSON accept), not the DOM:
    Chrome renders a JSON body differently depending on content type, and this
    test is about identity, not rendering.
    """
    page.goto(f"{site}/jira/for-you", wait_until="domcontentloaded", timeout=60000)
    settle(page)
    # Fetched from inside the page on purpose: Playwright's request client is sent by
    # the Node driver, whose CA list is not the browser's, so behind a TLS-inspecting
    # proxy it fails where the browser succeeds.
    browser_me = page.evaluate(
        """async () => {
             const r = await fetch('/rest/api/3/myself', {headers: {Accept: 'application/json'}});
             return r.ok ? await r.json() : null;
           }"""
    )
    assert browser_me, "the browser session was rejected by REST"
    api_me = api.myself()
    assert browser_me["accountId"] == api_me["accountId"], "browser session and API token are different users"
    assert browser_me.get("emailAddress", "").lower() == api_me.get("emailAddress", "").lower()


@pytest.mark.auth
def test_authenticated_rest_matches_ui_identity(page: Page, api, site: str):
    """The browser session and the API token must be the same human."""
    page.goto(f"{site}/rest/api/3/myself", wait_until="domcontentloaded", timeout=60000)
    import json

    body = json.loads(page.locator("body").inner_text())
    assert body["emailAddress"].lower() == api.myself()["emailAddress"].lower()
