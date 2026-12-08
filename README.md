<div align="center">

# 🛰️ atlassian-ui-test

**A Playwright test suite that pokes Atlassian Cloud in the places nobody documents —
and then makes the REST API confirm it's telling the truth.**

`uv` · `pytest` · `playwright` · Python 3.11+ · zero credentials required to start

<br>

<img src="assets/slop-free.svg" alt="Slop-Free Zone: machine-written code welcome, machine-invented facts rejected" width="920">

</div>

---

## Why this exists

Every Atlassian Cloud tenant is a snowflake with the same DNA. The markup shifts weekly,
`data-testid`s come and go, a Forge app can return **HTTP 200 while displaying
"404: Error" inside its own iframe**, and the release notes will mention none of it.

This suite is built for that reality:

- **Selectors are data, not code.** One registry maps each element to ordered candidates
  (`data-testid` → ARIA/role → legacy id). A UI refactor breaks one line, not twenty tests.
- **The API is the arbiter.** "Did it save?" is answered by REST — never by the DOM you
  just clicked.
- **Nothing is left behind.** Every work item, comment and attachment a test creates is
  deleted in teardown, including when the test fails.
- **Failure produces evidence.** DOM snapshot, screenshot, page metadata and (optionally)
  a Playwright trace land in `artifacts/`.

You point it at a site with one env var. You port it to another environment by editing
another.

---

## Requirements — exactly what you need

| You need | For | How |
|---|---|---|
| **Python ≥ 3.11** | everything | `uv` installs and pins it; nothing to do by hand |
| **[uv](https://docs.astral.sh/uv/)** | everything | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| **Google Chrome (stable)** | every browser layer | Default engine. **No `playwright install` step** — the suite drives Chrome directly |
| **Jira Cloud site URL** | everything | `JIRA_BASE_URL` in `.env` |
| **One manual login** | `auth`, `read`, `write`, `app` | `uv run python scripts/login.py` → writes `.auth/state.json` |
| **Email + API token** | `api` only | `JIRA_EMAIL`, `JIRA_API_TOKEN` in `.env` (never committed) |
| **Admin rights on the site** | nothing | tests skip with a reason when a view isn't permitted |
| **A corporate proxy CA, if your network intercepts TLS** | `-m api` only | see [Behind a corporate network](#behind-a-corporate-network-tls-interception) |

**Not needed:** Playwright's bundled browser download, Node.js, Java, a CI service, or any
Jira plugin. This was verified the blunt way — with `~/Library/Caches/ms-playwright` deleted,
the credential-free layer still ran green on Chrome alone.

```bash
git clone https://github.com/jabrealmoe/atlassian-ui-test.git
cd atlassian-ui-test

uv sync                          # venv + deps. That's the whole install.
cp .env.example .env             # set JIRA_BASE_URL (and credentials, when you want them)
uv run pytest -m anon -q         # 10 passed - no login, no token, no downloads
```

If Chrome is genuinely absent, you get a pointed error rather than a silent fallback:

```
browser channel 'chrome' is not available on this machine.
  Recommended: install Google Chrome (the suite needs no Playwright browser download).
  Alternative: JIRA_BROWSER_CHANNEL=chromium plus a one-off `uv run playwright install chromium`,
  then JIRA_BROWSER_FALLBACK=1.
```

`make install-browser` is that escape hatch, and it is the only path that downloads anything.

## Run just what you need

Selections compose: a marker, a file, a `-k` fragment and `--lf` can all narrow the same run.

| Goal | Command |
|---|---|
| see what a selection would run, without launching a browser | `uv run pytest -m app --collect-only -q` |
| one file | `uv run pytest tests/test_20_navigation.py -v` |
| one test | `uv run pytest tests/test_20_navigation.py::test_global_nav_has_core_entries -v` |
| by name fragment | `uv run pytest -k "quick_search or create_button" -v` |
| by layer | `uv run pytest -m anon -q`, `-m "auth and read"`, `-m app`, `-m api` |
| one plugin only | `uv run pytest -m app -k ScriptRunner -v` |
| stop at the first failure | `uv run pytest -m "auth and read" -x` |
| re-run only what failed last time | `uv run pytest --lf -v` |
| rehearse one mutating test | `JIRA_ALLOW_WRITE=1 uv run pytest tests/test_40_issues_write.py::test_comment_through_issue_view -v` |
| parallel reads (keep writes serial) | `uv run pytest -m "auth and read" -n 4` |

## One suite, several sites

Nothing in the code names a tenant: `JIRA_BASE_URL` decides. Keep one overlay file per
site and select it with `JIRA_ENV` — `make read ENV=dev` is the short form.

```bash
cp .env.example .env.dev          # JIRA_BASE_URL=https://dev-wf.atlassian.net (+ token for -m api)
JIRA_ENV=dev uv run python scripts/login.py       # writes .auth/state.dev.json
JIRA_ENV=dev uv run pytest -m "auth and read" -v
```

Sessions and artifacts are **namespaced per environment**, so switching sites never
clobbers another tenant's cookie jar, and a screenshot from one site is never mistaken
for another's:

```
default  https://my-site.atlassian.net    session=state.json       artifacts=artifacts/default
dev      https://dev-wf.atlassian.net     session=state.dev.json   artifacts=artifacts/dev
```

Prod should stay read-only in practice; run `-m anon or read` there and keep `-m write` for
dev, where a broken test costs nothing:

```bash
JIRA_ENV=dev   JIRA_ALLOW_WRITE=1 uv run pytest -m write -v
JIRA_ENV=prod  uv run pytest -m "anon or read" -v
```

### Is my session still alive?

One request, ~5 seconds, no pytest — and it works through a TLS-inspecting proxy because it
asks from inside the browser:

```bash
uv run python scripts/session_check.py                # default site
JIRA_ENV=dev uv run python scripts/session_check.py   # dev tenant
# site    : https://dev-wf.atlassian.net
# session : .../.auth/state.dev.json
# status  : 200 OK
# identity: Jabreal Johnson <you@example.com>
# VALID - the suite's auth/read/app layers can run.
```

Exit codes: `0` valid, `1` dead or missing (re-run `login.py`), `2` misconfigured. A cookie
file can look perfectly healthy on disk while the server has already revoked the token — a
real logout does exactly that — so only a request settles it.

The pytest equivalent, if you would rather stay inside the runner:

```bash
uv run pytest tests/test_00_smoke.py::test_authenticated_shell_renders -q
```

One test, and its two failure modes are distinguishable: a dead session skips with the
`login.py` remedy, while a live session that renders no navigation fails.

### What each layer requires

| Command | Requires |
|---|---|
| `pytest -m anon` | Chrome + site URL. Nothing else — this is the smoke net |
| `JIRA_HEADLESS=0 pytest ...` | same requirements; opens real Chrome windows so you can watch (add `JIRA_SLOW_MO=120` for a human pace, `make headed-anon` for the short version) |
| `pytest tests/test_05_unit_parsers.py` | nothing at all (pure functions, no browser, no network) |
| `pytest -m auth` / `-m read` | the saved session from `scripts/login.py` |
| `pytest -m app` | the saved session + a plugin path (`JIRA_APP_PATH`/`JIRA_APPS`) |
| `pytest -m api` | `JIRA_EMAIL` + `JIRA_API_TOKEN` |
| `pytest -m write` | `JIRA_ALLOW_WRITE=1` on top of the above (creates and deletes real work items) |
| `pytest -m destructive` | `JIRA_ALLOW_LOGOUT=1`; revokes the saved session, so re-login afterwards |

```bash
uv run python scripts/login.py       # log in once, in a real window
uv run pytest -m "auth and read" -v  # read-only tour of the whole product
uv run pytest -m api -v              # REST contract checks
JIRA_ALLOW_WRITE=1 uv run pytest -m write -v   # creates and cleans up real work items
```

That's the whole ladder, cheap to expensive. Nothing after step 1 is required to get value
out of step 1.

### Dependency floors, and indexes that lag

The suite asks for `playwright>=1.56,<2` and `python>=3.11` — deliberately wide, because a
locked wheel you cannot download is worse than an older one you can. If your package index
is a mirror that trails PyPI, re-lock against it:

```bash
uv lock --refresh && uv sync      # re-resolve using your configured index
# or, if the lock still pins something your mirror lacks:
rm uv.lock && uv lock && uv sync
```

`uv.lock` is committed so runs are reproducible out of the box; regenerating it against a
local index is expected, not a workaround. Keep `[dependency-groups] dev` to tooling only —
every version pinned there becomes a hard requirement for `uv sync`.

### Behind a corporate network (TLS interception)

On a network that inspects TLS (Zscaler, Netskope, a corporate MITM proxy) the site is
re-signed with a company root CA. Chrome trusts it through the OS keychain, but Playwright's
**Node driver uses Node's own CA list**, so Node-side calls fail while the browser is fine:

```
context.get: unable to get local issuer certificate
```

Diagnose it first — the script says who issued the certificate you are actually getting:

```bash
uv run python scripts/tls_check.py --url https://your-site.atlassian.net
# verify  : FAILED - unable to get local issuer certificate
# issuer  : organizationName=Zscaler Inc., commonName=Zscaler Intermediate Root CA
# VERDICT : this looks like TLS interception
```

Then pick a fix, best first:

```bash
# 1. Trust the proxy CA - verification stays ON (recommended)
security find-certificate -a -p /Library/Keychains/System.keychain > ~/corp-ca.pem
NODE_EXTRA_CA_CERTS=~/corp-ca.pem uv run pytest -m anon -v

# 2. Skip verification for the Node-side client (blunt; fine for a test tenant)
JIRA_IGNORE_HTTPS_ERRORS=1 uv run pytest -m anon -v
```

What this affects, and what already copes:

| Path | On an intercepting network |
|---|---|
| Page navigation, selectors, screenshots | works - Chrome uses the keychain |
| `scripts/login.py` identity check | works - it fetches from inside the page |
| Session health check | falls back to an in-page fetch before declaring a session dead |
| Browser-side REST assertions | use in-page `fetch`, so they work |
| `pytest -m api` (REST contract layer) | needs fix 1 or 2; it goes through the Node client |
| The anonymous 401 probe | skips with the proxy-CA reason rather than failing |

---

## Verified, not aspirational

<!-- VERIFIED:RESULTS -->

---

## What it checks

| Layer | File | What it actually asserts |
|---|---|---|
| **Smoke** | `test_00_smoke.py` | Site answers, no 5xx, the login page is a real form, the authenticated shell renders |
| **Auth** | `test_10_auth.py` | Deep links survive the login round-trip, session cookie is `HttpOnly`/`Secure`, reload keeps the session, logout kills it, browser identity == API identity |
| **Navigation** | `test_20_navigation.py` | Global nav entries exist, dialogs open and respond to Escape, quick search finds a known key, browser back/forward, deep links, unknown routes |
| **Plugins** | `test_25_apps.py` | Forge/marketplace plugin pages: the iframe renders, shows **no in-frame error shell**, is cross-origin sandboxed, every configured view deep-links properly — parametrized per plugin |
| **Read vs API** | `test_30_issues_read.py` | Summary, status, description (ADF!), comments and breadcrumbs compared to REST truth |
| **Writes** | `test_40_issues_write.py` | Create via the modal, comment, transition, inline edit — each verified over REST afterwards |
| **Attachments** | `test_45_attachments.py` | Upload metadata, downloaded bytes equal uploaded bytes, empty upload rejected, file visible on the issue |
| **Search** | `test_50_search.py` | Exact key lookup returns one row, project scope respected, invalid JQL errors instead of exploding, results are deep-linkable |
| **Projects** | `test_60_projects.py` | What the Spaces page lists vs. what `/project/search` returns |
| **API contract** | `test_70_api_contract.py` | Payload shapes, full create→update→comment→transition→delete lifecycle, 400/401/404 bodies, pagination |
| **Errors & escaping** | `test_80_errors_and_escaping.py` | Markup in user text never executes (stored-XSS probe), unicode/emoji round-trip, long text doesn't overflow, missing things 404 instead of 500 |
| **Quality** | `test_90_quality.py` | Console errors, first-party 4xx/5xx, one `h1`, landmarks, accessible names on buttons, labels on inputs, keyboard reaches the primary action, no horizontal scroll at 1280/1024/768, load budget |

## Markers

| Marker | Meaning | Skipped when |
|---|---|---|
| `anon` | Works with zero credentials | never — this is your credential-free safety net |
| `auth` | Needs a saved browser session | `.auth/state.json` is missing |
| `api` | Needs email + API token | `JIRA_API_TOKEN` is empty |
| `app` | Needs a Forge app module path | the app isn't found and `JIRA_APP_PATH` is unset |
| `read` / `write` | Read-only / mutates state | `write` needs `JIRA_ALLOW_WRITE=1` |
| `destructive` | Revokes server-side session state | `JIRA_ALLOW_LOGOUT=1` is not set |
| `smoke` | Minimal must-pass set | never |

Skips always state the remedy — never a bare `Skipped`:

```
SKIPPED [1] no .auth/state.json - run `uv run python scripts/login.py`
SKIPPED [1] set JIRA_ALLOW_WRITE=1 to run mutating tests
```

---

## Running against several environments

Same suite, many tenants. Keep one file per environment and pick it with `JIRA_ENV`:

```bash
cp .env.example .env            # shared defaults (timeouts, viewport, app name)
cp .env.example .env.staging    # JIRA_BASE_URL + credentials for staging
cp .env.example .env.prod       # ... and for production

JIRA_ENV=staging uv run pytest -m "anon or read" -v
JIRA_ENV=prod    uv run pytest -m anon -v            # never mutate prod by accident
```

`.env.<name>` is layered on top of `.env`, so only the differences need to live there, and
pytest picks it up with no code changes. Every `.env*` file except `.env.example` is
gitignored — environment config belongs on your machine, not in git history.

Nothing in this repository is tenant-specific: not a hostname, not an app UUID, not a
project key. That's the point.

---

## Marketplace & Forge apps (ScriptRunner et al.)

Forge apps render inside a sandboxed cross-origin iframe, and their URLs look like:

```
/jira/apps/<appId>/<moduleKey>/<view>
```

`<appId>` and `<moduleKey>` are **per-instance UUIDs** — they change on every tenant.
So the suite discovers the path instead of hardcoding it:

```bash
uv run python scripts/doctor.py        # prints the app paths visible in your sidebar
# then, in .env:
# JIRA_APP_NAME=ScriptRunner
# JIRA_APP_PATH=/jira/apps/<appId>/<moduleKey>
# JIRA_APP_VIEWS=jql-search-view
```

```python
# src/jira_testkit/apps.py does the rest
from jira_testkit import apps

frame = apps.app_frame(page)      # the Forge iframe, if present
body = apps.frame_body(page)      # its rendered text
apps.has_in_app_error(body)       # catches "404: Error" inside a 200 response
```

The key trick: a healthy app page and a broken one return the **same HTTP status**. The
failure lives in the frame's text — which is why `test_plugin_deep_links_resolve`
asserts on the frame body rather than the response code.

### Run one plugin's tests on their own

Plugin pages are parametrized per configured app, so each one is a first-class target —
run every plugin, or exactly one:

```bash
uv run pytest -m app -v                        # every configured plugin
uv run pytest -m app -k ScriptRunner -v        # just ScriptRunner, by name
uv run pytest tests/test_25_apps.py -v         # the same set, by file
uv run pytest tests/test_25_apps.py -k "deep_links or console" -v   # narrow it further
```

```
tests/test_25_apps.py::test_plugin_module_renders_without_in_app_error[ScriptRunner] PASSED
tests/test_25_apps.py::test_plugin_view_has_real_content[ScriptRunner]               PASSED
tests/test_25_apps.py::test_plugin_is_sandboxed_in_a_frame[ScriptRunner]             PASSED
tests/test_25_apps.py::test_no_console_errors_on_plugin_page[ScriptRunner]           PASSED
tests/test_25_apps.py::test_plugin_deep_links_resolve[ScriptRunner]                  PASSED
tests/test_25_apps.py::test_scriptrunner_specific_ui[ScriptRunner]                   PASSED
```

Several plugins at the same time — semicolon-separated `name=path`, in `.env` or inline:

```bash
JIRA_APPS="ScriptRunner=/jira/apps/<id>/<key>;Checklists=/jira/apps/<id>/<key>" \
  uv run pytest -m app -v
# ...renders_without_in_app_error[ScriptRunner] ... renders_without_in_app_error[Checklists]
```

`-m app` needs **only the saved browser session** — no API token, no other layer of the
suite. It is a self-contained answer to "does this plugin still work on this tenant?",
which is the question you actually ask on release morning.

### Driving a helper end to end: `versionMatch`

The insert-function (`+`) dialog is a workflow, not a button, so it is exercised as one.
`tests/test_27_versionmatch.py` performs the real sequence — `+` → `versionMatch` →
Version Field `Fix versions` → project picker → release string as the regex → *Add to
Query* — and asserts what the helper writes into the JQL field:

```
fixVersion in versionMatch("Q1 2027", "GS")
```

Scenarios covered: the built JQL is exactly right, the form preview matches what actually
gets inserted, the Version Field choice switches the prefix (`Fix versions` → `fixVersion`,
`Affects versions` → `affectedVersion`), the pickers offer what they should, the built query
is valid and saveable, it runs and settles into a result count, and Cancel leaves the query
untouched. Values are configuration, not constants:

```bash
JIRA_VM_FIELD="Fix versions" JIRA_VM_PROJECT=GS JIRA_VM_VERSION="Q1 2027" \
  uv run pytest tests/test_27_versionmatch.py -v
```

Because the pickers are react-select widgets whose element ids are regenerated on every
render, the page object anchors on stable hooks instead: `[aria-label="Version Field"]`,
the `#projects` container, and the field's own id prefix.

---

## The Doctor 🩺

When an "element not found" failure lands in your lap, don't start editing tests. Run:

```bash
uv run python scripts/doctor.py
```

```
page : https://your-site.atlassian.net/jira/for-you
auth : saved session

✓ 14 targets resolved, ✗ 36 missing

  ✓ nav_create    [data-testid="atlassian-navigation--create-button"]
  ✓ issue_summary [data-testid="issue.views.issue-base.foundation.summary.heading"]
  ...
  MISSING (update CANDIDATES for these):
  ✗ issue_status

sidebar apps discovered: ['/jira/apps/<appId>/<moduleKey>/jql-search-view']
data-testids on page: 231 -> artifacts/testids.txt
```

It walks the whole registry against the current DOM, reports which candidate wins per
target, lists the misses, dumps the page's entire `data-testid` inventory, and says which
app paths your sidebar exposes. Fix a breaking change in `selectors.py`, re-run the suite.
Run the doctor **before** blaming the application — often the app is fine and the DOM
merely moved.

---

## When something fails

`artifacts/` (gitignored) receives, per failure:

| File | Contents |
|---|---|
| `<test>.html` | full DOM snapshot at the moment of failure |
| `<test>.png` | screenshot |
| `<test>.json` | URL, title, viewport, artifact paths |

Want more? `JIRA_TRACE=1` writes a Playwright trace (`uv run playwright show-trace ...`),
`JIRA_VIDEO=1` records video, `JIRA_SLOW_MO=250` slows actions down so you can watch them.

**Traces and error call logs contain session material.** `artifacts/` and `.auth/` are
gitignored and never committed, but a trace, a video or a pasted Playwright call log can
carry the full `Cookie` header (`cloud.session.token`, `tenant.session.token`, XSRF tokens).
Scrub before attaching one to a ticket, and if a session token does leak, log out of Jira -
that revokes it server-side, which is exactly what `test_logout_really_logs_out` relies on.

---

## Layout

```
conftest.py                    fixtures: browser, contexts, api, work-item factory, artifacts
src/jira_testkit/
  config.py                    env/.env settings, JIRA_ENV layering — one source of truth
  auth.py                      session detection + storage_state plumbing
  api.py                       REST v3 client, ADF helpers, JQL with endpoint fallback
  browser.py                   launch/context factory, tracing, video
  selectors.py                 the registry: target -> ordered candidate selectors
  apps.py                      Forge iframe handling + app path discovery
  diagnostics.py               console/network recorders, settle(), failure snapshots
  pages/__init__.py            page objects (nav, issue, create dialog, search, boards)
tests/test_NN_*.py             numbered by concern, not by branch
scripts/login.py               one manual login -> .auth/state.json
scripts/doctor.py              which selector actually matches today's DOM
```

## Porting to another Atlassian site

```bash
JIRA_BASE_URL=https://other-site.atlassian.net uv run pytest -m anon -v   # sanity first
uv run python scripts/login.py --url https://other-site.atlassian.net
uv run python scripts/doctor.py --url https://other-site.atlassian.net/jira/for-you
JIRA_BASE_URL=https://other-site.atlassian.net uv run pytest -m "auth and read" -v
```

Expect **permission and configuration** differences, not code differences: project
discovery, issue-type names and workflow transitions vary per tenant. Tests skip — with a
stated reason — when a workflow offers no alternate transition, instead of failing and
teaching you to ignore red.

---

## Field notes from the real world

Quirks this suite encodes as *expectations* rather than bugs, because they're true of
live tenants:

- **A 401 can be labelled `application/json` while containing a bare unquoted sentence.**
  Parse it as text, assert the substring, assert it isn't HTML.
- **`Accept:` decides the shape.** The same endpoint returns JSON to a JSON client and the
  HTML login page to a browser-context request. Send `Accept: application/json` when you
  mean to test the API.
- **`networkidle` never settles** on a long-polling app. `settle(page)` does a bounded
  networkidle, waits for skeletons and `aria-busy` to detach, then a short quiet pause.
- **Vendor noise in console errors** (React DevTools, ResizeObserver loop, analytics hosts)
  is filtered, or the console gate fails on day one and gets deleted.
- **Boards 404 for business projects.** A 404 on `/boards` means "no board" — skip, don't fail.
- **`/jira/no-such-route` doesn't 404.** Jira renders an in-app "page not found" shell, so
  assert on body text, not status codes.
- **Comment testids carry an instance counter** (`...ak-comment.<id>-body`), so match prefix
  and suffix rather than the full string.
- **`browser_type.executable_path` lies when a channel is used** — it still reports the
  bundled build while the system Chrome is what actually ran. Ask the browser instead:
  CDP `Browser.getVersion` answers `Chrome/158.0.8127.108` for installed Chrome and
  `HeadlessChrome/159.0.8154.6` for bundled Chromium. `test_00_smoke.py` asserts exactly
  that, so a silent fallback cannot pass as a green run.
- **Cookie names differ by tenant generation** (`cloud.session.token` vs
  `tenant.session.token`) — check the set, never one name.
- **Clicking "Log out" revokes the session on the server, not just in the browser.**
  The saved cookie jar still *looks* valid on disk, so a suite that logs out mid-run
  poisons every test after it. Here the logout check asserts the affordance and stays
  signed in; the real logout is opt-in behind `JIRA_ALLOW_LOGOUT=1`.
- **ScriptRunner validates with its own JQL parser.** `key is not empty` is valid in
  native Jira search but marked **invalid** by Enhanced Search, so a query that works in
  one place returns nothing in the other. Encoded as a test, because it explains a very
  confusing empty result.
- **An unvalidatable or over-ceiling query can settle silently.** Observed: ~50s later,
  no rows, no result count and no error — the plugin should say it gave up. Recorded as a
  non-strict `xfail` so the suite stays honest without going red on a known defect.
- **The insert-function dialog is a portal that covers the '+' button.** Opening a second
  helper without cancelling the first means your click lands on the overlay; and Escape
  closes the whole dialog, not the picker menu inside it.
- **A dead session should say so once, loudly.** One authenticated REST call in a
  session fixture turns sixty confusing "selector not found" failures into sixty skips
  that name the fix: `run scripts/login.py`.

---

## Contributing

Bug reports welcome — especially the "this selector rotted" kind. Run the doctor first and
paste its output; that report is usually the entire fix.

```bash
uv run ruff check . && uv run pytest --collect-only -q   # should be clean
```

<div align="center">

*Built because "it works on my tenant" is not a test strategy.* 🧪

</div>
