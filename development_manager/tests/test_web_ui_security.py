import json

from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")
expect = pw.expect

URL = "http://jarvis.test/"
API = Path(__file__).resolve().parents[2] / "jarvis/gateway/api"

HTML = (API / "index.html").read_text(
    encoding="utf-8-sig"
)

CSS = (API / "tailwind.css").read_text(
    encoding="utf-8-sig"
)


@pytest.fixture(scope="module")
def browser():
    with pw.sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            channel="msedge",
            headless=True,
        )
        yield browser
        browser.close()


@pytest.fixture
def security_page(browser):
    context = browser.new_context()
    context.route("**/*", lambda route: route.abort())

    page = context.new_page()

    page.add_init_script("window.setInterval = () => 0;")

    page.route_web_socket(
        "ws://jarvis.test/ws/events",
        lambda ws: None,
    )

    state = {
        "offline": False,
        "status": 200,
        "resources": {
            "cpu_usage_percent": 25,
            "ram_usage_percent": 50,
            "disk_usage_percent": 70,
            "ram_total_gb": 16,
            "ram_available_gb": 8,
            "os": "Windows",
            "os_version": "10",
            "machine": "AMD64",
            "processor": "Test CPU",
            "username": "test-user",
            "disk_info": "Test disk",
        },
        "settings": {
            "app_name": "JARVIS",
            "version": "1.0",
            "environment": "test",
            "auth_enabled": True,
            "telegram_configured": False,
            "deepseek_configured": False,
            "github_configured": False,
            "daily_budget_usd": 1.0,
            "tools_count": 10,
        },
    }

    def respond(route, key):
        if state["offline"]:
            route.abort()
        else:
            route.fulfill(
                status=state["status"],
                content_type="application/json",
                body=json.dumps(state[key]),
            )

    page.route(
        URL,
        lambda route: route.fulfill(
            status=200,
            content_type="text/html; charset=utf-8",
            body=HTML,
        ),
    )

    page.route(
        URL + "assets/tailwind.css",
        lambda route: route.fulfill(
            status=200,
            content_type="text/css",
            body=CSS,
        ),
    )

    page.route(
        URL + "api/system/stats",
        lambda route: respond(route, "resources"),
    )

    page.route(
        URL + "api/settings/summary",
        lambda route: respond(route, "settings"),
    )

    page.goto(URL)

    expect(page.locator("#m-cpu")).to_have_text("25%")

    page.evaluate("loadResourcesDetailed()")
    page.evaluate("loadSettingsSummary()")

    yield page, state

    context.close()


def test_local_css_applied_in_browser(security_page):
    page, state = security_page

    result = page.evaluate("""
        () => {
            const hidden = document.createElement('div');
            const flex = document.createElement('div');

            hidden.className = 'hidden';
            flex.className = 'flex';

            document.body.append(hidden, flex);

            const result = {
                hidden: getComputedStyle(hidden).display,
                flex: getComputedStyle(flex).display
            };

            hidden.remove();
            flex.remove();

            return result;
        }
    """)

    assert result == {
        "hidden": "none",
        "flex": "flex",
    }

    expect(page.locator(
        'script[src^="https://"], script[src^="http://"]'
    )).to_have_count(0)


def test_invalid_auth_flag_is_unknown(security_page):
    page, state = security_page

    state["settings"]["auth_enabled"] = "false"

    page.evaluate("loadSettingsSummary()")

    field = page.locator("#settings-summary").get_by_text(
        "Аутентификация",
        exact=True,
    ).locator("..")

    expect(field).to_contain_text("Неизвестно")


def test_missing_resource_values_are_not_zero(security_page):
    page, state = security_page

    state["resources"]["cpu_usage_percent"] = None
    state["resources"]["ram_usage_percent"] = -5
    state["resources"]["disk_usage_percent"] = 101

    page.evaluate("loadResourcesDetailed()")

    for name in ("CPU", "RAM", "Диск"):
        field = page.locator("#resources-detailed").get_by_text(
            name,
            exact=True,
        ).locator("..")

        expect(field).to_contain_text("—")


def test_sensitive_views_clear_on_connection_loss(security_page):
    page, state = security_page

    state["offline"] = True

    page.evaluate("loadResourcesDetailed()")
    page.evaluate("loadSettingsSummary()")

    for selector in (
        "#resources-detailed",
        "#settings-summary",
    ):
        expect(page.locator(selector)).to_contain_text(
            "Данные недоступны"
        )


def test_sensitive_views_handle_http_errors(security_page):
    page, state = security_page

    state["status"] = 503

    page.evaluate("loadResourcesDetailed()")
    page.evaluate("loadSettingsSummary()")

    for selector in (
        "#resources-detailed",
        "#settings-summary",
    ):
        expect(page.locator(selector)).to_contain_text(
            "Данные недоступны"
        )


def test_resources_and_settings_escape_html(security_page):
    page, state = security_page

    payload = '<img src=x onerror=alert(1)>'

    state["resources"]["username"] = payload
    state["settings"]["app_name"] = payload

    page.evaluate("loadResourcesDetailed()")
    page.evaluate("loadSettingsSummary()")

    for selector in (
        "#resources-detailed",
        "#settings-summary",
    ):
        expect(page.locator(selector + " img")).to_have_count(0)

        expect(page.locator(selector)).to_contain_text(
            payload
        )
