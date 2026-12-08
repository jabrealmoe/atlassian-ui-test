"""Central configuration, read from environment / .env.

Every value has a safe default so that the anonymous suite runs with nothing set.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
AUTH_DIR = ROOT / ".auth"

load_dotenv(ROOT / ".env", override=False)

# Multi-environment support: JIRA_ENV=stage loads .env.stage on top of .env so the
# same suite runs against dev / staging / prod tenants without editing code.
_ENV_NAME = os.getenv("JIRA_ENV", "").strip()
if _ENV_NAME:
    _env_file = ROOT / f".env.{_ENV_NAME}"
    if not _env_file.exists():
        raise SystemExit(f"JIRA_ENV={_ENV_NAME} but {_env_file} does not exist")
    load_dotenv(_env_file, override=True)

# Sessions and artifacts are namespaced per environment. One file cannot hold two
# tenants' cookies, and a screenshot from site A must not be mistaken for site B.
_SUFFIX = f".{_ENV_NAME}" if _ENV_NAME else ""
STATE_PATH = AUTH_DIR / f"state{_SUFFIX}.json"
ARTIFACTS = ROOT / "artifacts" / (_ENV_NAME or "default")


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "y", "on"}


@dataclass(frozen=True)
class Settings:
    base_url: str = field(default_factory=lambda: os.getenv("JIRA_BASE_URL", "").rstrip("/"))
    email: str = field(default_factory=lambda: os.getenv("JIRA_EMAIL", "").strip())
    api_token: str = field(default_factory=lambda: os.getenv("JIRA_API_TOKEN", "").strip())
    project_key: str = field(default_factory=lambda: os.getenv("JIRA_PROJECT_KEY", "").strip().upper())
    allow_write: bool = field(default_factory=lambda: _bool("JIRA_ALLOW_WRITE", False))
    # Destructive tests revoke server-side state (a real logout kills the stored
    # session for the whole run), so they are opt-in.
    allow_logout: bool = field(default_factory=lambda: _bool("JIRA_ALLOW_LOGOUT", False))
    # Browser channel: "chrome" drives the installed Google Chrome (what users run),
    # "chromium" the bundled build, or msedge/chrome-beta. If the channel is missing
    # and fallback is allowed, the suite uses bundled Chromium and warns.
    # Corporate TLS interception (Zscaler, Netskope, ...) re-signs HTTPS with a proxy
    # CA. Prefer trusting that CA via NODE_EXTRA_CA_CERTS; this switch is the blunt
    # alternative that skips verification for the whole run.
    ignore_https_errors: bool = field(default_factory=lambda: _bool("JIRA_IGNORE_HTTPS_ERRORS", False))
    browser_channel: str = field(default_factory=lambda: os.getenv("JIRA_BROWSER_CHANNEL", "chrome").strip())
    # Off by default: the suite drives your installed Chrome and never silently pulls
    # Playwright's bundled build. Opt in only if the channel genuinely isn't available.
    browser_fallback: bool = field(default_factory=lambda: _bool("JIRA_BROWSER_FALLBACK", False))
    headless: bool = field(default_factory=lambda: _bool("JIRA_HEADLESS", True))
    slow_mo: int = field(default_factory=lambda: int(os.getenv("JIRA_SLOW_MO", "0")))
    timeout_ms: int = field(default_factory=lambda: int(os.getenv("JIRA_TIMEOUT_MS", "30000")))
    nav_timeout_ms: int = field(default_factory=lambda: int(os.getenv("JIRA_NAV_TIMEOUT_MS", "60000")))
    trace: bool = field(default_factory=lambda: _bool("JIRA_TRACE", False))
    video: bool = field(default_factory=lambda: _bool("JIRA_VIDEO", False))
    shot_on_fail: bool = field(default_factory=lambda: _bool("JIRA_SCREENSHOT_ON_FAIL", True))
    env_name: str = field(default_factory=lambda: os.getenv("JIRA_ENV", "").strip())
    # Marketplace/Forge apps: name to discover in the sidebar, or an explicit
    # path (module URLs contain per-instance UUIDs, so never hardcode them).
    app_name: str = os.getenv("JIRA_APP_NAME", "ScriptRunner").strip()
    app_path: str = field(default_factory=lambda: os.getenv("JIRA_APP_PATH", "").strip())
    # Several plugins at once:  JIRA_APPS="ScriptRunner=/jira/apps/<id>/<key>;Other=/jira/apps/<id>/<key>"
    apps: str = field(default_factory=lambda: os.getenv("JIRA_APPS", "").strip())
    app_views: tuple[str, ...] = field(
        default_factory=lambda: tuple(
            v.strip() for v in os.getenv("JIRA_APP_VIEWS", "jql-search-view").split(",") if v.strip()
        )
    )
    # ScriptRunner versionMatch scenario: a release version, the project to scope it
    # to, and which version field to match. Per-tenant values - override in .env.
    vm_field: str = os.getenv("JIRA_VM_FIELD", "Fix versions").strip()
    vm_project: str = os.getenv("JIRA_VM_PROJECT", "GS").strip()
    vm_version: str = os.getenv("JIRA_VM_VERSION", "Q1 2027").strip()
    locale: str = os.getenv("JIRA_LOCALE", "en-US")
    tz: str = os.getenv("JIRA_TIMEZONE", "America/New_York")
    viewport_w: int = field(default_factory=lambda: int(os.getenv("JIRA_VIEWPORT_W", "1440")))
    viewport_h: int = field(default_factory=lambda: int(os.getenv("JIRA_VIEWPORT_H", "900")))

    @property
    def has_api_creds(self) -> bool:
        return bool(self.email and self.api_token)

    @property
    def has_session(self) -> bool:
        return STATE_PATH.exists()

    @property
    def site_name(self) -> str:
        host = self.base_url.split("//")[-1]
        return host.split(".")[0] if host else ""


settings = Settings()
