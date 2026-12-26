"""Run explicitly with Playwright, its Chromium shell and axe-core installed."""
import json

import pytest
from playwright.sync_api import expect, sync_playwright

import app_mechanic as app


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


def check_accessibility(page):
    results = page.evaluate("""async () => {
        const tags = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'];
        const {violations} = await axe.run(document, {runOnly: {type: 'tag', values: tags}});
        return violations.map(v => [v.id, v.nodes.map(n => [n.target, n.failureSummary])]);
    }""")
    assert not results, json.dumps(results, indent=2)


@pytest.fixture
def dashboard_page(browser, dashboard_server):
    url = f"http://127.0.0.1:{dashboard_server.server_address[1]}"
    page = browser.new_page(reduced_motion="reduce")
    page.set_default_timeout(5000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url + "/") else route.abort())
    page.add_init_script(path=".venv/node_modules/axe-core/axe.min.js")
    yield page, url
    page.close()
    assert not errors


def test_dashboard(dashboard_page, monkeypatch):
    page, url = dashboard_page
    label = """A&B's "Sample" <img id=unexpected>"""
    marker = "</script><b id=unexpected>text</b>"
    app.cached_scan_data.extend([
        dict(name=label, installed=marker, latest="2.0", source=marker, status="outdated",
             install_method="Homebrew", type="gui", homepage="javascript:void(0)"),
        dict(name="Example", installed="1", latest="1", source="Example", status="up_to_date",
             install_method="Manual / OS", type="gui", homepage="https://example.org/"),
        dict(name="Tool", installed="1", latest="Unknown", source="Local", status="unchecked",
             install_method="NPM", type="cli"),
    ])
    app.save_history(dict(timestamp=marker, percentage=50, up_to_date_count=1, outdated_count=1))
    monkeypatch.setattr(app, "is_pro_unlocked", lambda: True)
    monkeypatch.setattr(app, "run_scan", lambda: app.cached_scan_data)

    with page.expect_response(url + "/api/heartbeat") as heartbeat:
        page.goto(url)
    assert heartbeat.value.ok
    expect(page.locator(".app-row")).to_have_count(3)
    # A real browser POST carries both the token and Origin header.
    assert app.mark_client_activity.called
    expect(page.locator("#unexpected")).to_have_count(0)
    expect(page.locator("#historyList")).to_contain_text(marker)
    expect(page.locator(".app-name-text a")).to_have_count(1)
    expect(page.locator(".app-name-text a")).to_have_attribute("href", "https://example.org/")
    sort_button = page.locator('[data-sort="name"]')
    sort_button.press("Enter")
    expect(page.locator("th[aria-sort]")).to_have_attribute("aria-sort", "ascending")
    sort_button.press("Space")
    expect(page.locator("th[aria-sort]")).to_have_attribute("aria-sort", "descending")
    check_accessibility(page)

    page.locator("#btnOutdated").press("Space")
    expect(page.locator("#btnOutdated")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#resultCount")).to_have_text("Showing 1 of 3 applications")
    row = page.locator(".app-row:visible")
    expect(row.locator(".app-name-text")).to_have_text(label)
    expect(row.locator(".version-token").first).to_have_text(marker)
    row.locator(".tooltip-icon").focus()
    expect(row.locator(".tooltip-popup").first).to_be_visible()
    page.keyboard.press("Escape")
    expect(row.locator(".tooltip-popup").first).to_be_hidden()

    report = row.locator(".report-error")
    report.press("Enter")
    dialog = page.get_by_role("dialog", name="Report Update / App Error")
    expect(dialog).to_be_visible()
    expect(dialog.locator("h2")).to_be_focused()
    expect(dialog.locator("#ueModalAppName")).to_have_text(label)
    expect(dialog.locator("#ueDiagnosticBox")).to_contain_text(marker)
    check_accessibility(page)
    page.keyboard.press("Escape")
    expect(report).to_be_focused()

    page.locator("#btnRefresh").press("Enter")
    expect(page.locator("#scanStatus")).to_have_text("Scan complete.")
    page.set_viewport_size({"width": 320, "height": 600})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("header [data-about]").first.press("Enter")
    expect(page.get_by_role("dialog")).to_be_visible()
    check_accessibility(page)
    page.keyboard.press("Escape")
    expect(page.locator("header [data-about]").first).to_be_focused()
    check_accessibility(page)


def test_guide_and_report_dialogs(dashboard_page, monkeypatch):
    page, url = dashboard_page
    monkeypatch.setattr(app, "is_pro_unlocked", lambda: True)
    app.cached_scan_data.append(dict(
        name="Google Chrome", installed="1", latest="2", source="Example", status="false_alarm",
        install_method="Homebrew", type="gui", bundle_id="com.google.chrome",
    ))
    page.goto(url)
    for label, heading in [("How to Update", "How to Update Google Chrome"), ("Report", "Marked as False Alarm")]:
        action = page.locator(".row-actions").get_by_role("button", name=label, exact=False)
        action.press("Enter")
        dialog = page.get_by_role("dialog", name=heading)
        expect(dialog.locator("h2")).to_be_focused()
        check_accessibility(page)
        dialog.locator("[data-close]").press("Space")
        expect(action).to_be_focused()


def test_lite_and_failed_scan(dashboard_page, monkeypatch):
    page, url = dashboard_page
    monkeypatch.setattr(app, "scan_limit_reached", True)
    monkeypatch.setattr(app, "run_scan", lambda: None)
    page.goto(url)
    dialog = page.get_by_role("dialog", name="Unlock Pro Features")
    expect(dialog).to_be_visible()
    check_accessibility(page)
    dialog.get_by_role("button", name="Cancel").press("Enter")
    monkeypatch.setattr(app, "scan_limit_reached", False)
    page.locator("#btnRefresh").press("Enter")
    expect(page.locator("#scanStatus")).to_contain_text("Scan failed")
    expect(page.locator("#btnRefresh")).to_be_enabled()
