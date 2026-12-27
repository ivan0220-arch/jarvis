import json

from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")
expect = pw.expect

URL = "http://jarvis.test/"
AGENTS_API = "http://jarvis.test/api/agents/status"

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
def agents_page(browser):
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
        "agents": [
            {
                "name": "Developer Agent",
                "description": "Development",
                "state": "running",
                "label": "Готов",
            }
        ],
    }

    def handle_agents(route):
        if state["offline"]:
            route.abort()
        else:
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({"agents": state["agents"]}),
            )

    page.route(
        URL,
        lambda route: route.fulfill(
            status=200,
            content_type="text/html; charset=utf-8",
            body=HTML,
        ),
    )

    page.route(AGENTS_API, handle_agents)
    page.goto(URL)

    expect(page.locator("#agents-count")).to_have_text("1")

    yield page, state

    context.close()


def test_agent_states_are_distinct(agents_page):
    page, state = agents_page

    expected = {
        "running": "Работает",
        "ready": "Готов к запуску",
        "initializing": "Инициализация",
        "stopping": "Останавливается",
        "stopped": "Остановлен",
        "created": "Создан",
        "failed": "Ошибка",
    }

    state["agents"] = [
        {
            "name": status,
            "description": "Agent",
            "state": status,
            "label": "Готов",
        }
        for status in expected
    ]

    page.evaluate("loadAgents()")
    page.evaluate("loadAgentsDetailed()")

    for label in expected.values():
        for selector in ("#agents-list", "#agents-detailed"):
            expect(page.locator(selector)).to_contain_text(label)


def test_failed_agent_is_not_ready(agents_page):
    page, state = agents_page

    state["agents"][0]["state"] = "failed"

    page.evaluate("loadAgents()")

    expect(page.locator("#agents-list")).to_contain_text(
        "Ошибка"
    )

    expect(page.locator("#agents-list .badge-ready")).to_have_count(0)


def test_empty_agent_registry(agents_page):
    page, state = agents_page

    state["agents"] = []

    page.evaluate("loadAgents()")
    page.evaluate("loadAgentsDetailed()")

    expect(page.locator("#agents-count")).to_have_text("0")

    for selector in ("#agents-list", "#agents-detailed"):
        expect(page.locator(selector)).to_contain_text(
            "Агенты не зарегистрированы"
        )


def test_agent_status_recovers_after_connection_loss(agents_page):
    page, state = agents_page

    state["offline"] = True

    page.evaluate("loadAgents()")
    page.evaluate("loadAgentsDetailed()")

    expect(page.locator("#agents-count")).to_have_text("—")

    for selector in ("#agents-list", "#agents-detailed"):
        expect(page.locator(selector)).to_contain_text(
            "Данные недоступны"
        )

    state["offline"] = False

    page.evaluate("loadAgents()")

    expect(page.locator("#agents-count")).to_have_text("1")


def test_agent_html_is_escaped(agents_page):
    page, state = agents_page

    state["agents"][0]["name"] = '<img src=x onerror=alert(1)>'
    state["agents"][0]["description"] = '<script>alert(1)</script>'

    page.evaluate("loadAgents()")
    page.evaluate("loadAgentsDetailed()")

    expect(
        page.locator("#agents-list img")
    ).to_have_count(0)

    expect(
        page.locator("#agents-detailed script")
    ).to_have_count(0)

    expect(page.locator("#agents-list")).to_contain_text(
        '<img src=x onerror=alert(1)>'
    )


def test_agent_requests_do_not_overlap(agents_page):
    page, state = agents_page

    calls = page.evaluate("""
        async () => {
            const original = window.fetch;
            const pending = [];

            window.fetch = (url, opts) => {
                if (url === '/api/agents/status') {
                    return new Promise(resolve => {
                        pending.push(resolve);
                    });
                }

                return original(url, opts);
            };

            try {
                const first = loadAgents();
                const second = loadAgentsDetailed();

                const count = pending.length;

                for (const resolve of pending) {
                    resolve(new Response(JSON.stringify({
                        agents: []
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
