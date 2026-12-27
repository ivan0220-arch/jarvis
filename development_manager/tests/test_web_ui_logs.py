import json
import re

from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")
expect = pw.expect

URL = "http://jarvis.test/"
LOGS_API = re.compile(
    r"^http://jarvis\.test/api/logs\?lines=200$"
)

HTML = (
    Path(__file__).resolve().parents[2]
    / "jarvis/gateway/api/index.html"
).read_text(encoding="utf-8-sig")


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
def logs_page(browser):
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
        "payload": {
            "logs": ["INFO first", "ERROR second"],
            "count": 2,
            "path": "logs/jarvis.log",
        },
    }

    def handle_logs(route):
        if state["offline"]:
            route.abort()
        else:
            route.fulfill(
                status=state["status"],
                content_type="application/json",
                body=json.dumps(state["payload"]),
            )

    page.route(
        URL,
        lambda route: route.fulfill(
            status=200,
            content_type="text/html; charset=utf-8",
            body=HTML,
        ),
    )

    page.route(LOGS_API, handle_logs)
    page.goto(URL)
    page.evaluate("loadLogs()")

    expect(page.locator("#logs-viewer")).to_contain_text(
        "INFO first"
    )

    yield page, state

    context.close()


def test_log_lines_displayed(logs_page):
    page, state = logs_page

    assert page.locator("#logs-viewer").text_content() == (
        "INFO first\nERROR second"
    )


def test_empty_log_message(logs_page):
    page, state = logs_page

    state["payload"] = {
        "logs": [],
        "count": 0,
        "path": "logs/jarvis.log",
    }

    page.evaluate("loadLogs()")

    expect(page.locator("#logs-viewer")).to_contain_text(
        "Журнал пуст или не найден"
    )


def test_server_log_read_error(logs_page):
    page, state = logs_page

    state["payload"] = {
        "logs": [],
        "count": 0,
        "error": "Read error",
    }

    page.evaluate("loadLogs()")

    expect(page.locator("#logs-viewer")).to_contain_text(
        "Ошибка чтения журнала"
    )


def test_http_error_is_not_empty_log(logs_page):
    page, state = logs_page

    state["status"] = 503
    state["payload"] = {"detail": "Unavailable"}

    page.evaluate("loadLogs()")

    expect(page.locator("#logs-viewer")).to_contain_text(
        "Журнал недоступен"
    )


def test_log_network_recovery(logs_page):
    page, state = logs_page

    state["offline"] = True
    page.evaluate("loadLogs()")

    expect(page.locator("#logs-viewer")).to_contain_text(
        "Журнал недоступен"
    )

    state["offline"] = False
    state["payload"]["logs"] = ["INFO recovered"]
    state["payload"]["count"] = 1

    page.evaluate("loadLogs()")

    expect(page.locator("#logs-viewer")).to_have_text(
        "INFO recovered"
    )


def test_invalid_log_response(logs_page):
    page, state = logs_page

    state["payload"] = {"logs": "not-an-array"}

    page.evaluate("loadLogs()")

    expect(page.locator("#logs-viewer")).to_contain_text(
        "Некорректный ответ журнала"
    )


def test_logs_do_not_execute_html(logs_page):
    page, state = logs_page

    state["payload"] = {
        "logs": [
            '<img src=x onerror=alert(1)>',
            '<script>alert(1)</script>',
        ],
        "count": 2,
    }

    page.evaluate("loadLogs()")

    expect(page.locator("#logs-viewer img")).to_have_count(0)
    expect(page.locator("#logs-viewer script")).to_have_count(0)

    expect(page.locator("#logs-viewer")).to_contain_text(
        '<script>alert(1)</script>'
    )


def test_parallel_log_requests_are_blocked(logs_page):
    page, state = logs_page

    calls = page.evaluate("""
        async () => {
            const original = window.fetch;
            const pending = [];

            window.fetch = (url, opts) => {
                if (url === '/api/logs?lines=200') {
                    return new Promise(resolve => {
                        pending.push(resolve);
                    });
                }

                return original(url, opts);
            };

            try {
                const first = loadLogs();
                const second = loadLogs();

                const count = pending.length;

                for (const resolve of pending) {
                    resolve(new Response(JSON.stringify({
                        logs: ['INFO test'],
                        count: 1
                    }), {
                        status: 200,
                        headers: {
                            'Content-Type': 'application/json'
                        }
                    }));
                }

                await Promise.all([first, second]);

                return count;
            } finally {
                window.fetch = original;
            }
        }
    """)

    assert calls == 1
