"""Non-functional quality gates: console health, a11y basics, responsive layout, load budget.

These are the tests most likely to catch a release regression that no functional
assertion notices.
"""

from __future__ import annotations

import pytest

from jira_testkit.diagnostics import ConsoleRecorder, NetworkRecorder, settle

pytestmark = [pytest.mark.auth]

PAGES = ("/jira/your-work", "/jira/projects")


def _open(ui, path: str) -> None:
    ui.page.goto(f"{ui.settings.base_url}{path}", wait_until="domcontentloaded")
    settle(ui.page)


# ------------------------------------------------------------------- console
@pytest.mark.parametrize("path", PAGES)
def test_no_console_errors(ui, path):
    rec = ConsoleRecorder(ui.page)
    _open(ui, path)
    ui.page.wait_for_timeout(1500)
    assert rec.errors == [], "console errors:\n" + "\n".join(rec.errors[:10])


@pytest.mark.parametrize("path", PAGES)
def test_no_failed_first_party_requests(ui, path):
    net = NetworkRecorder(ui.page)
    _open(ui, path)
    ui.page.wait_for_timeout(1500)
    first_party = [
        f
        for f in net.failures
        if f["status"] not in (401, 403) and str(f["url"]).startswith(ui.settings.base_url)
    ]
    assert not first_party, f"failed same-origin requests: {first_party[:5]}"


# ----------------------------------------------------------------------- a11y
def test_single_h1_per_page(ui):
    _open(ui, "/jira/your-work")
    count = ui.page.locator("h1").count()
    assert count >= 1, "page has no h1"
    assert count == 1, f"page has {count} h1 elements"


def test_landmarks_present(ui):
    _open(ui, "/jira/your-work")
    assert ui.page.locator("main, [role='main']").count() >= 1, "no main landmark"
    assert ui.page.locator("nav, [role='navigation']").count() >= 1, "no navigation landmark"


def test_visible_buttons_have_accessible_names(ui):
    _open(ui, "/jira/your-work")
    offenders = ui.page.evaluate(
        """() => {
            const bad = [];
            for (const b of document.querySelectorAll('button, [role="button"]')) {
                const r = b.getBoundingClientRect();
                if (r.width < 4 || r.height < 4) continue;
                const name = (b.getAttribute('aria-label') || b.innerText || b.getAttribute('title') || '').trim();
                if (!name) bad.push(b.outerHTML.slice(0, 120));
            }
            return bad.slice(0, 8);
        }"""
    )
    assert not offenders, "buttons without accessible names:\n" + "\n".join(offenders)


def test_form_controls_have_labels(ui):
    _open(ui, "/jira/projects")
    offenders = ui.page.evaluate(
        """() => {
            const bad = [];
            for (const el of document.querySelectorAll('input:not([type=hidden]), textarea, select')) {
                const r = el.getBoundingClientRect();
                if (r.width < 4 || r.height < 4) continue;
                const labelled = el.getAttribute('aria-label') || el.getAttribute('aria-labelledby')
                    || (el.id && document.querySelector(`label[for="${el.id}"]`))
                    || (el.closest('label'));
                if (!labelled) bad.push(el.outerHTML.slice(0, 120));
            }
            return bad.slice(0, 8);
        }"""
    )
    assert not offenders, "unlabelled form controls:\n" + "\n".join(offenders)


def test_keyboard_reaches_create_button(ui):
    _open(ui, "/jira/your-work")
    reached = False
    for _ in range(25):
        ui.page.keyboard.press("Tab")
        info = ui.page.evaluate(
            """() => {
                const el = document.activeElement;
                return el ? {tag: el.tagName, label: (el.getAttribute('aria-label') || el.innerText || '').trim()} : {};
            }"""
        )
        if "create" in str(info.get("label", "")).lower():
            reached = True
            break
    assert reached, "the create action is not reachable by keyboard within 25 tabs"


def test_focus_is_visible(ui):
    _open(ui, "/jira/your-work")
    ui.page.keyboard.press("Tab")
    outline = ui.page.evaluate(
        """() => {
            const el = document.activeElement;
            if (!el || el === document.body) return 'none';
            const s = getComputedStyle(el);
            return s.outlineStyle + '|' + s.outlineWidth + '|' + s.boxShadow;
        }"""
    )
    assert outline != "none", "focused element has no visible outline/box-shadow"


# ----------------------------------------------------------------- responsive
@pytest.mark.parametrize("width", [1280, 1024, 768])
def test_no_horizontal_overflow(ui, width):
    ui.page.set_viewport_size({"width": width, "height": 900})
    _open(ui, "/jira/your-work")
    overflow = ui.page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
    assert overflow <= 2, f"{width}px viewport overflows by {overflow}px"


# ------------------------------------------------------------------ perf budget
def test_load_budget_on_your_work(ui):
    ui.page.goto(f"{ui.settings.base_url}/jira/your-work", wait_until="load", timeout=60000)
    timing = ui.page.evaluate(
        """() => {
            const n = performance.getEntriesByType('navigation')[0] || {};
            return {dcl: n.domContentLoadedEventEnd, load: n.loadEventEnd, ttfb: n.responseStart};
        }"""
    )
    assert timing["ttfb"] < 5000, f"TTFB {timing['ttfb']:.0f}ms"
    assert timing["dcl"] < 20000, f"DOMContentLoaded {timing['dcl']:.0f}ms exceeded budget"
    assert timing["load"] < 45000, f"load {timing['load']:.0f}ms exceeded budget"


def test_page_hits_no_5xx_while_navigating(ui):
    net = NetworkRecorder(ui.page)
    for path in PAGES:
        _open(ui, path)
        ui.page.wait_for_timeout(800)
    assert net.server_errors() == [], f"5xx during navigation: {net.server_errors()}"
