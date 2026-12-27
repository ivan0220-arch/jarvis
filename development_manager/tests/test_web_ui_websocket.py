import pytest

from pathlib import Path

pw = pytest.importorskip("playwright.sync_api")
expect = pw.expect

URL = "http://jarvis.test/"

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
def ws_page(browser):
    context = browser.new_context()
    context.route("**/*", lambda route: route.abort())

    page = context.new_page()
    page.clock.install()

    page.add_init_script("""
        window.__sockets = [];
        window.__polls = [];

        window.setInterval = (callback, delay) => {
            window.__polls.push({ callback, delay });
            return window.__polls.length;
        };

        class FakeWebSocket {
            static CONNECTING = 0;
            static OPEN = 1;
            static CLOSING = 2;
            static CLOSED = 3;

            constructor(url) {
                this.url = url;
                this.readyState = 0;
                this.closeCalls = 0;

                window.__sockets.push(this);
            }

            open() {
                this.readyState = 1;
                this.onopen?.({});
            }

            disconnect(code = 1006) {
                this.readyState = 3;
                this.onclose?.({ code });
            }

            close(code = 1000) {
                this.closeCalls++;
                this.disconnect(code);
            }

            message(data) {
                this.onmessage?.({ data });
            }
        }

        window.WebSocket = FakeWebSocket;
    """)

    page.route(
        URL,
        lambda route: route.fulfill(
            status=200,
            content_type="text/html; charset=utf-8",
            body=HTML,
        ),
    )

    page.goto(URL)

    yield page

    context.close()


def test_websocket_connects_and_displays_online(ws_page):
    page = ws_page

    assert page.evaluate("__sockets.length") == 1

    assert page.evaluate("__sockets[0].url") == (
        "ws://jarvis.test/ws/events"
    )

    page.evaluate("__sockets[0].open()")

    expect(page.locator("#ws-status")).to_contain_text(
        "online"
    )


def test_duplicate_connections_are_blocked(ws_page):
    page = ws_page

    page.evaluate("""
        () => {
            __sockets[0].open();
            connectWS();
            connectWS();
        }
    """)

    assert page.evaluate("__sockets.length") == 1


def test_repeated_disconnect_schedules_one_reconnect(ws_page):
    page = ws_page

    page.evaluate("""
        () => {
            __sockets[0].open();
            __sockets[0].disconnect();
            __sockets[0].disconnect();
        }
    """)

    expect(page.locator("#ws-status")).to_contain_text(
        "offline"
    )

    page.clock.run_for(3100)

    assert page.evaluate("__sockets.length") == 2

    page.evaluate("__sockets[1].open()")

    expect(page.locator("#ws-status")).to_contain_text(
        "online"
    )


def test_policy_rejection_does_not_reconnect(ws_page):
    page = ws_page

    page.evaluate("__sockets[0].disconnect(1008)")

    page.clock.run_for(3100)

    assert page.evaluate("__sockets.length") == 1


def test_pagehide_closes_socket(ws_page):
    page = ws_page

    page.evaluate("""
        () => {
            __sockets[0].open();
            window.dispatchEvent(new Event('pagehide'));
        }
    """)

    assert page.evaluate("__sockets[0].closeCalls") == 1

    page.clock.run_for(10000)

    assert page.evaluate("__sockets.length") == 1


def test_workflow_event_refreshes_dashboard(ws_page):
    page = ws_page

    result = page.evaluate("""
        () => {
            const calls = {
                tasks: 0,
                agents: 0,
                approvals: 0
            };

            window.loadTasks = () => calls.tasks++;
            window.loadAgents = () => calls.agents++;
            window.loadApprovals = () => calls.approvals++;

            __sockets[0].open();

            __sockets[0].message(JSON.stringify({
                name: 'workflow.completed',
                source: 'test'
            }));

            return calls;
        }
    """)

    assert result == {
        "tasks": 1,
        "agents": 1,
        "approvals": 1,
    }


def test_invalid_messages_are_ignored(ws_page):
    page = ws_page

    page.evaluate("""
        () => {
            __sockets[0].open();

            window.showToast = () => {
                window.__toastCalls++;
            };

            window.__toastCalls = 0;

            for (const message of [
                'invalid-json',
                'null',
                '{}',
                '{"name":123}'
            ]) {
                __sockets[0].message(message);
            }
        }
    """)

    assert page.evaluate("__toastCalls") == 0


def test_http_polling_works_while_socket_offline(ws_page):
    page = ws_page

    page.evaluate("__sockets[0].disconnect()")

    result = page.evaluate("""
        async () => {
            window.fetch = async (url) => {
                if (url === '/api/agents/status') {
                    return new Response(JSON.stringify({
                        agents: [{
                            name: 'Test Agent',
                            state: 'running',
                            description: 'Polling test'
                        }]
                    }), {
                        status: 200,
                        headers: {
                            'Content-Type': 'application/json'
                        }
                    });
                }

                throw new Error('Unexpected request');
            };

            const poll = __polls.find(
                item => item.callback.name === 'loadAgents'
            );

            if (!poll) return false;

            await poll.callback();

            return true;
        }
    """)

    assert result is True

    expect(page.locator("#agents-list")).to_contain_text(
        "Test Agent"
    )


def test_reconnect_backoff(ws_page):
    page = ws_page

    page.evaluate("__sockets[0].disconnect()")
    page.clock.run_for(3100)

    assert page.evaluate("__sockets.length") == 2

    page.evaluate("__sockets[1].disconnect()")

    page.clock.run_for(3100)

    assert page.evaluate("__sockets.length") == 2

    page.clock.run_for(3000)

    assert page.evaluate("__sockets.length") == 3


def test_stale_socket_messages_are_ignored(ws_page):
    page = ws_page

    page.evaluate("__sockets[0].disconnect()")
    page.clock.run_for(3100)

    result = page.evaluate("""
        () => {
            window.__toastCalls = 0;

            window.showToast = () => {
                window.__toastCalls++;
            };

            __sockets[1].open();

            const message = JSON.stringify({
                name: 'test.event',
                source: 'test'
            });

            __sockets[0].message(message);
            __sockets[1].message(message);

            return window.__toastCalls;
        }
    """)

    assert result == 1


def test_connection_watchdog(ws_page):
    page = ws_page

    page.clock.run_for(10100)

    assert page.evaluate("__sockets[0].closeCalls") == 1

    page.clock.run_for(3100)

    assert page.evaluate("__sockets.length") == 2
