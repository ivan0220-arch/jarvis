import json

from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")
expect = pw.expect

URL = "http://jarvis.test/"
COMMAND_API = "http://jarvis.test/api/command"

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
def commands_page(browser):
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
        "requests": [],
        "response": {
            "success": True,
            "response": "Test response",
            "error": None,
            "recognized": True,
            "exit_requested": False,
        },
    }

    def handle_command(route):
        state["requests"].append(route.request.post_data_json)

        if state["offline"]:
            route.abort()
        else:
            route.fulfill(
                status=state["status"],
                content_type="application/json",
                body=json.dumps(state["response"]),
            )

    page.route(
        URL,
        lambda route: route.fulfill(
            status=200,
            content_type="text/html; charset=utf-8",
            body=HTML,
        ),
    )

    page.route(COMMAND_API, handle_command)
    page.goto(URL)

    yield page, state

    context.close()


def set_input(page, element_id, value):
    page.locator("#" + element_id).evaluate(
        "(element, value) => element.value = value",
        value,
    )


def test_successful_command(commands_page):
    page, state = commands_page

    set_input(page, "cmd-input", "status")

    page.evaluate("sendCommand()")

    assert state["requests"] == [{"text": "status"}]

    expect(page.locator("#toasts")).to_contain_text(
        "Test response"
    )

    expect(page.locator("#cmd-input")).to_have_value("")


def test_chat_response_is_escaped(commands_page):
    page, state = commands_page

    state["response"]["response"] = '<img src=x onerror=alert(1)>'

    set_input(page, "chat-input", "test message")

    page.evaluate("sendChat()")

    history = page.locator("#chat-history")

    expect(history).to_contain_text("test message")
    expect(history).to_contain_text(
        '<img src=x onerror=alert(1)>'
    )
    expect(history.locator("img")).to_have_count(0)


def test_failed_network_preserves_command(commands_page):
    page, state = commands_page

    state["offline"] = True

    set_input(page, "cmd-input", "status")
    page.evaluate("sendCommand()")

    expect(page.locator("#cmd-input")).to_have_value("status")

    expect(page.locator("#toasts")).to_contain_text(
        "Результат не подтверждён"
    )

    assert len(state["requests"]) == 1


def test_http_timeout_preserves_chat_input(commands_page):
    page, state = commands_page

    state["status"] = 504
    state["response"] = {"detail": "Operation timed out"}

    set_input(page, "chat-input", "test command")
    page.evaluate("sendChat()")

    expect(page.locator("#chat-input")).to_have_value(
        "test command"
    )

    expect(page.locator("#chat-history")).to_contain_text(
        "Время выполнения истекло"
    )


def test_command_error_preserves_input(commands_page):
    page, state = commands_page

    state["response"] = {
        "success": False,
        "response": "Invalid command",
        "error": "Invalid command",
        "recognized": False,
        "exit_requested": False,
    }

    set_input(page, "cmd-input", "unknown command")
    page.evaluate("sendCommand()")

    expect(page.locator("#cmd-input")).to_have_value(
        "unknown command"
    )

    expect(page.locator("#toasts")).to_contain_text(
        "Invalid command"
    )


def test_parallel_command_and_chat_are_blocked(commands_page):
    page, state = commands_page

    set_input(page, "cmd-input", "first command")
    set_input(page, "chat-input", "second command")

    page.evaluate("""
        async () => {
            await Promise.all([
                sendCommand(),
                sendChat()
            ]);
        }
    """)

    assert len(state["requests"]) == 1

    expect(page.locator("#chat-input")).to_have_value(
        "second command"
    )


def test_invalid_response_is_not_success(commands_page):
    page, state = commands_page

    state["response"] = {
        "success": "true",
        "response": "Invalid response",
    }

    set_input(page, "cmd-input", "status")
    page.evaluate("sendCommand()")

    expect(page.locator("#cmd-input")).to_have_value("status")

    expect(page.locator("#toasts")).to_contain_text(
        "Результат не подтверждён"
    )


def test_empty_command_is_not_sent(commands_page):
    page, state = commands_page

    set_input(page, "cmd-input", "   ")
    set_input(page, "chat-input", "   ")

    page.evaluate("sendCommand()")
    page.evaluate("sendChat()")

    assert not state["requests"]
