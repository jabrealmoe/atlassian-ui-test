"""Selector registry + resilient resolution.

Jira Cloud ships markup changes weekly. Every element the suite touches is
described here as an ordered list of candidate selectors (data-testid first,
then ARIA/role, then legacy ids). `first()` returns the first candidate that
actually resolves, so a UI refactor breaks one line here instead of twenty
tests. `scripts/doctor.py` prints which candidate each target resolved to.
"""

from __future__ import annotations

from playwright.sync_api import Locator, Page

CANDIDATES: dict[str, tuple[str, ...]] = {
    # ------------------------------------------------------------------ shell
    "global_nav": (
        '[data-testid="atlassian-navigation--product-home--container"]',
        "#atlassian-navigation",
        'header[role="banner"]',
        "header",
    ),
    "nav_create": (
        "#createGlobalItem",
        '[data-testid="atlassian-navigation--create-button"]',
        'button[aria-label="Create"]',
    ),
    "nav_search": (
        '[data-testid="atlassian-navigation.ui.search.quickfind-skeleton-wrapper"]',
        "#searchGlobalItem",
        '[data-testid="atlassian-navigation--search-button"]',
        'button[aria-label="Search"]',
    ),
    "nav_projects": (
        'a[href*="/jira/projects"]',
        '[data-testid="atlassian-navigation--projects"]',
    ),
    "nav_your_work": (
        '[data-testid="gsn-for-you"]',
        'a[href*="/jira/for-you"]',
        'a[href*="/jira/your-work"]',
        '[data-testid="atlassian-navigation--your-work"]',
    ),
    "nav_app_switcher": (
        'button:has-text("Switch sites or apps")',
        '[data-testid="atlassian-navigation--app-switcher"]',
        "#app-switcher",
        'button[aria-label*="App switcher"]',
    ),
    "nav_user_menu": (
        '[data-testid="atlassian-navigation--secondary-actions--profile--trigger"]',
        '[data-testid="atlassian-navigation--user-menu"]',
        'button[aria-label*="Your profile"]',
    ),
    # ------------------------------------------------------------------ login
    # Verified against id.atlassian.com (Dec 2026): testids username/password,
    # submit keeps the legacy #login-submit id plus an IDF testid.
    "login_email": (
        '[data-testid="username"]',
        'input[name="username"]',
        "#username-_ra_",
        "#username-uid1",
        'input[type="email"]',
    ),
    "login_password": (
        '[data-testid="password"]',
        'input[name="password"]',
        "#password",
        "#password-uid2",
    ),
    "login_submit": (
        "#login-submit",
        '[data-testid="login-submit-idf-testid"]',
        'button[type="submit"]',
        'button:has-text("Continue")',
    ),
    "login_form": ('[data-testid="form-login"]', "form[action*='login']", "form"),
    "login_social_row": ('[data-testid="social-login-wrapper"]', '[data-testid="social-login-button-row"]'),
    "login_error": (
        '[data-testid="login-error"]',
        '[role="alert"]',
        ".error",
        "#login-error",
    ),
    "login_heading": ("h1", 'h1:has-text("Log in")'),
    # --------------------------------------------------------------- projects
    "project_card": (
        '[data-testid="project-card"]',
        '[data-testid="projects-list"] a[href^="/jira/"]',
        '[data-testid="projects-list"] a',
        'a[href^="/browse/"]',
        'a[href*="/projects/"]',
    ),
    "projects_search": (
        'input[data-testid="projects-search-input"]',
        'input[placeholder*="Search"]',
        'input[type="search"]',
    ),
    # ------------------------------------------------------------------ issue
    "issue_summary": (
        '[data-testid="issue.views.issue-base.foundation.summary.heading"]',
        'h1[data-testid*="summary"]',
        "#summary-val",
        "#summary",
        "h1",
    ),
    "issue_key_breadcrumb": (
        '[data-testid="issue.views.issue-base.foundation.breadcrumbs.breadcrumb-current-issue-container"]',
        'a[href*="/browse/"]:visible',
    ),
    "issue_status": (
        '[data-testid="issue-field-status.ui.status-view.status-button.status-button"]',
        '[data-testid="issue.views.issue-base.foundation.status.status-field-wrapper"] button',
        '[data-testid*="status-field"] button',
        "#status-val",
    ),
    "issue_assignee": (
        '[data-testid="issue.views.issue-base.foundation.assignee.assignee-field-wrapper"] button',
        '[data-testid*="assignee"] button',
        "#assignee-val",
    ),
    "issue_reporter": (
        '[data-testid="issue.views.issue-base.foundation.reporter.reporter-field-wrapper"] button',
        '[data-testid*="reporter"]',
        "#reporter-val",
    ),
    "issue_description": (
        '[data-testid="issue.views.field.rich-text.description"]',
        '[data-testid="issue.views.issue-base.foundation.description.description-field-wrapper"]',
        '[data-testid="issue.views.common.collapsible-section.DESCRIPTION.title"]',
        "#description-val",
        "#description",
    ),
    "issue_tab_comments": (
        '[data-testid="issue-activity-feed.ui.buttons.Comments"]',
        '[data-testid="issue.views.issue-base.foundation.tabs.comments"]',
        '#activity-tab-comments',
        '[role="tab"]:has-text("Comments")',
    ),
    "issue_tab_history": (
        '[data-testid="issue-activity-feed.ui.buttons.History"]',
        '[data-testid="issue.views.issue-base.foundation.tabs.history"]',
        '#activity-tab-history',
        '[role="tab"]:has-text("History")',
    ),
    "issue_attachments": (
        '[data-testid="issue.views.field.attachments.attachments-section"]',
        '[data-testid*="attachment"]',
        "#attachment_thumbnails",
        ".attachment-thumb",
    ),
    "issue_activity": (
        '[data-testid="issue-activity-feed.feed-display-with-intersection-observer"]',
        '[data-testid="issue-activity-feed.heading"]',
        '[data-testid="issue.views.issue-base.foundation.activity"]',
        "#activitymodule",
    ),
    # comment bodies carry an instance counter in the testid: ...ak-comment.<id>-body
    "issue_comment_body": (
        '[data-testid^="issue-comment-base.ui.comment.ak-comment."][data-testid$="-body"]',
        '[data-testid="issue-comment-base.ui.comment.comment-content"]',
        '[data-testid="issue.activity.comments-list"] .ak-renderer-document',
        ".action-body .ak-renderer-document",
    ),
    "issue_comment_open_composer": (
        'button:has-text("Add comment")',
        '[data-testid="issue-view-servicedesk-editor-container.collapsed-editor-view.add-comment-buttons-container"] button',
        '[data-testid="issue.activity.comment"] button',
    ),
    "issue_comment_editor": (
        '[data-testid="issue.activity.comment"] .ProseMirror',
        '[data-testid="comment-composer"] .ProseMirror',
        'form[id*="comment"] .ProseMirror',
        '.ProseMirror[contenteditable="true"]',
    ),
    "issue_comment_submit": (
        'button[data-testid="comment-composer-submit"]',
        'form[id*="comment"] button[type="submit"]',
        'button:has-text("Save")',
    ),
    "issue_more_actions": (
        '[data-testid="issue-meatball-menu.ui.dropdown-trigger.button"]',
        '[data-testid="issue.views.issue-base.foundation.common.more-actions-button"]',
        'button[aria-label="More actions"]',
        "#opsbar-operations_more",
    ),
    "issue_edit_summary": (
        '[data-testid="issue-field-summary.ui.issue-field-summary-inline-edit--container"] input',
        '[data-testid="issue-field-summary.ui.issue-field-summary-inline-edit--container"] textarea',
        'input[id^="summary"]',
        'input[name="summary"]',
        # fall back to the read-mode heading so callers can still click into edit mode
        '[data-testid="issue-field-summary.ui.issue-field-summary-inline-edit--container"]',
    ),
    # ----------------------------------------------------------- create modal
    # Verified against the current create modal: fields keep legacy ids
    # (summary-field, ak-editor-textarea) while pickers use react-generated ids
    # (project-_rXX_, type-picker-_rXX_) - hence the prefix matches.
    "create_dialog": (
        '[data-testid="issue-create.ui.modal.modal-wrapper.modal--body"]',
        '[data-testid="issue-create.ui.modal.modal-wrapper.modal--header"]',
        "#create-issue-dialog",
        '[role="dialog"][aria-label*="Create"]',
    ),
    "create_project_picker": (
        'input[id^="project-"]',
        '[data-testid="issue-create.ui.modal.create-form.project-picker"] button',
        "#project-field",
    ),
    "create_issuetype_picker": (
        'input[id^="type-picker-"]',
        '[data-testid="issue-create.ui.modal.create-form.issue-type-picker"] button',
        "#issuetype-field",
    ),
    "create_summary": (
        "input#summary-field",
        '[data-testid="summary-field"] input',
        '[data-testid="issue-create.ui.modal.create-form.summary-field"]',
        "input#summary",
        'input[name="summary"]',
    ),
    "create_description": (
        "#ak-editor-textarea .ProseMirror",
        '#ak-editor-textarea[contenteditable="true"]',
        '[aria-label="Description area, start typing to enter text."]',
        "#description .ProseMirror",
        "#create-issue-dialog .ProseMirror[contenteditable='true']",
    ),
    "create_submit": (
        'button[data-testid="issue-create.ui.modal.create-form.submit-button"]',
        "#create-issue-submit",
        'button[data-testid="issue-create.ui.modal.create-form.actions-container"] button:has-text("Create")',
        '#create-issue-dialog button:has-text("Create")',
        'button:has-text("Create")',
    ),
    "create_cancel": (
        '[data-testid="issue-create.ui.modal.create-form.cancel-button"]',
        "#create-issue-cancel",
        'button:has-text("Cancel")',
    ),
    "toast": ('[data-testid="flag"]', '[role="status"]', ".aui-flag", "#aui-flag-container"),
    # ----------------------------------------------------------------- search
    "search_input": (
        '[data-testid="search-dialog-input"]',
        'input[placeholder*="Search"]',
        "#search-dialog-input",
        'input[role="combobox"]',
    ),
    "search_result": (
        '[data-testid="search-dialog-result"]',
        '[data-testid="search-dialog-results"] a',
        '[role="listbox"] [role="option"]',
        '[role="option"]',
    ),
    "search_empty": (
        '[data-testid="search-dialog-no-results"]',
        'text="No results found"',
        'text="We couldn\'t find anything"',
    ),
    "jql_editor": (
        '[data-testid="jql-editor-input"]',
        "#advanced-search",
        'textarea[name="jql"]',
        ".jql-editor .ProseMirror",
    ),
    "issue_search_view": (
        '[data-testid="issue-search-view"]',
        "#issue-search",
        '[data-testid="search-results"]',
    ),
    "search_result_rows": (
        '[data-testid="issue-search-result-row"]',
        'tr[data-testid*="result"]',
        'a[href*="/browse/"]',
    ),
    # ---------------------------------------------------------------- boards
    "board_column": (
        '[data-testid="board.column"]',
        '[data-testid*="column"]',
        '[data-testid="software-board.board"] [data-testid*="column"]',
    ),
    "board_card": (
        '[data-testid="board.card"]',
        '[data-testid*="software-board.board-card"]',
        '[data-testid*="card"]',
    ),
    "backlog_toggle": (
        'button:has-text("Backlog")',
        '[data-testid="software-board.backlog-toggle"]',
    ),
    # ------------------------------------------------- marketplace / forge apps
    "forge_iframe": (
        'iframe[data-testid="hosted-resources-iframe"]',
        'iframe[src*="cdn.prod.atlassian"]',
        'iframe[title*="ScriptRunner"]',
        "iframe",
    ),
    "app_sidebar_item": ('[data-testid^="NAV4_app_"]',),
    "sidebar_apps": (
        '[data-testid="NAV4_jira.sidebar.apps"]',
        'a[href*="/jira/apps"]',
    ),
    "app_error_banner": (
        r'text=/40[34]\s*:\s*Error/i',
        'text=/An error occurred/i',
        '[data-testid*="error"]',
    ),
    # ----------------------------------------------------------------- errors
    "error_404": (
        '[data-testid="not-found"]',
        'text="Page not found"',
        'text="We couldn\'t find that page"',
    ),
    "permission_denied": (
        '[data-testid="forbidden"]',
        'text="You don\'t have permission"',
        'text="permission"',
    ),
}


def css(target: str) -> tuple[str, ...]:
    try:
        return CANDIDATES[target]
    except KeyError as exc:  # pragma: no cover - developer error
        raise KeyError(f"unknown selector target {target!r}") from exc


def locators(page: Page, target: str) -> list[Locator]:
    return [page.locator(sel).first for sel in css(target)]


def first(page: Page, target: str, timeout: float = 0) -> Locator:
    """Return the first candidate locator that resolves (visible preferred)."""
    last_err: Exception | None = None
    for loc in locators(page, target):
        try:
            loc.wait_for(state="visible", timeout=timeout or 1500)
            return loc
        except Exception as exc:  # noqa: BLE001 - try the next strategy
            last_err = exc
    raise AssertionError(f"no candidate matched {target!r}: {css(target)}") from last_err


def resolved_selector(page: Page, target: str, timeout: float = 1500) -> str | None:
    """Which candidate actually works right now (used by scripts/doctor.py)."""
    for sel in css(target):
        try:
            page.locator(sel).first.wait_for(state="attached", timeout=timeout)
            return sel
        except Exception:  # noqa: BLE001
            continue
    return None


def present(page: Page, target: str) -> bool:
    return resolved_selector(page, target, timeout=800) is not None
