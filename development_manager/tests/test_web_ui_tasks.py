import json

from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")
expect = pw.expect

URL = "http://jarvis.test/"
TASKS_API = "http://jarvis.test/api/tasks"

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
def tasks_page(browser):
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
        "tasks": [
            {
                "task_id": "TASK-001",
                "agent": "Developer Agent",
                "description": "Successful task",
                "success": True,
                "error": None,
                "created_at": "2026-12-25T10:00:00",
            },
            {
                "task_id": "TASK-002",
                "agent": "Testing Agent",
                "description": "Failed task",
                "success": False,
                "error": "Test failure reason",
                "created_at": "2026-12-25T10:01:00",
            },
        ],
    }

    def handle_tasks(route):
        if state["offline"]:
            route.abort()
        else:
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({"tasks": state["tasks"]}),
            )

    page.route(
        URL,
        lambda route: route.fulfill(
            status=200,
            content_type="text/html; charset=utf-8",
            body=HTML,
        ),
    )

    page.route(TASKS_API, handle_tasks)
    page.goto(URL)

    expect(page.locator("#tasks-count")).to_have_text("2")

    yield page, state

    context.close()


def test_success_and_failure_are_displayed(tasks_page):
    page, state = tasks_page

    page.evaluate("loadTasksFull()")

    for selector in ("#tasks-list", "#tasks-full-table"):
        expect(page.locator(selector)).to_contain_text(
            "Successful task"
        )

        expect(page.locator(selector)).to_contain_text(
            "Failed task"
        )


def test_failed_task_shows_error_reason(tasks_page):
    page, state = tasks_page

    page.evaluate("loadTasks()")
    page.evaluate("loadTasksFull()")

    for selector in ("#tasks-list", "#tasks-full-table"):
        expect(page.locator(selector)).to_contain_text(
            "Test failure reason"
        )


def test_empty_tasks_clear_old_history(tasks_page):
    page, state = tasks_page

    state["tasks"] = []

    page.evaluate("loadTasks()")
    page.evaluate("loadTasksFull()")

    expect(page.locator("#tasks-count")).to_have_text("0")

    expect(page.locator("#tasks-list")).to_contain_text(
        "Задач пока нет"
    )

    expect(page.locator("#tasks-full-table")).to_contain_text(
        "Задач пока нет"
    )

    expect(page.locator("#logs-list")).to_contain_text(
        "Событий пока нет"
    )


def test_task_history_recovers_after_connection_loss(tasks_page):
    page, state = tasks_page

    state["offline"] = True

    page.evaluate("loadTasks()")
    page.evaluate("loadTasksFull()")

    expect(page.locator("#tasks-count")).to_have_text("—")

    for selector in (
        "#tasks-list",
        "#tasks-full-table",
        "#logs-list",
    ):
        expect(page.locator(selector)).to_contain_text(
            "Данные недоступны"
        )

    state["offline"] = False

    page.evaluate("loadTasks()")

    expect(page.locator("#tasks-count")).to_have_text("2")

    expect(page.locator("#tasks-full-table")).to_contain_text(
        "Successful task"
    )


def test_task_html_is_escaped(tasks_page):
    page, state = tasks_page

    state["tasks"][0]["description"] = (
        '<img src=x onerror=alert(1)>'
    )

    page.evaluate("loadTasks()")
    page.evaluate("loadTasksFull()")

    for selector in (
        "#tasks-list",
        "#tasks-full-table",
        "#logs-list",
    ):
        expect(
            page.locator(selector + " img")
        ).to_have_count(0)

        expect(page.locator(selector)).to_contain_text(
            '<img src=x onerror=alert(1)>'
        )


def test_task_requests_do_not_overlap(tasks_page):
    page, state = tasks_page

    calls = page.evaluate("""
        async () => {
            const original = window.fetch;
            const pending = [];

            window.fetch = (url, opts) => {
                if (url === '/api/tasks') {
                    return new Promise(resolve => {
                        pending.push(resolve);
                    });
                }

                return original(url, opts);
            };

            try {
                const first = loadTasks();
                const second = loadTasksFull();

                const count = pending.length;

                for (const resolve of pending) {
                    resolve(new Response(JSON.stringify({
                        tasks: []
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
