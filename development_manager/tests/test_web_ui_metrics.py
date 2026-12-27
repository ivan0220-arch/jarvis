import pytest
import json

from pathlib import Path

pw = pytest.importorskip("playwright.sync_api")
expect = pw.expect

URL = "http://jarvis.test/"
STATS_API = "http://jarvis.test/api/system/stats"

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
def metrics_page(browser):
    context = browser.new_context()
    context.route("**/*", lambda route: route.abort())

    page = context.new_page()

    # Control refresh manually during tests.
    page.add_init_script("window.setInterval = () => 0;")

    page.route_web_socket(
        "ws://jarvis.test/ws/events",
        lambda ws: None,
    )

    state = {
        "payload": {
            "cpu_usage_percent": 25,
            "ram_usage_percent": 50,
            "gpu_usage_percent": 30,
            "disk_usage_percent": 70,
        },
        "status": 200,
        "offline": False,
    }

    def handle_stats(route):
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

    page.route(STATS_API, handle_stats)
    page.goto(URL)

    expect(page.locator("#m-cpu")).to_have_text("25%")

    yield page, state

    context.close()


def test_metrics_display(metrics_page):
    page, state = metrics_page

    expect(page.locator("#m-cpu")).to_have_text("25%")
    expect(page.locator("#m-ram")).to_have_text("50%")
    expect(page.locator("#m-gpu")).to_have_text("30%")
    expect(page.locator("#m-disk")).to_have_text("70%")


def test_missing_metrics_are_not_zero(metrics_page):
    page, state = metrics_page

    state["payload"] = {}

    page.evaluate("loadMetrics()")

    expect(page.locator("#m-cpu")).to_have_text("—")
    expect(page.locator("#m-ram")).to_have_text("—")
    expect(page.locator("#m-gpu")).to_have_text("N/A")
    expect(page.locator("#m-disk")).to_have_text("—")


def test_real_zero_is_preserved(metrics_page):
    page, state = metrics_page

    state["payload"] = {
        "cpu_usage_percent": 0,
        "ram_usage_percent": 0,
        "gpu_usage_percent": 0,
        "disk_usage_percent": 0,
    }

    page.evaluate("loadMetrics()")

    for name in ("cpu", "ram", "gpu", "disk"):
        expect(page.locator(f"#m-{name}")).to_have_text("0%")


def test_network_failure_and_recovery(metrics_page):
    page, state = metrics_page

    state["offline"] = True
    page.evaluate("loadMetrics()")

    expect(page.locator("#m-cpu")).to_have_text("—")
    expect(page.locator("#m-ram")).to_have_text("—")

    state["offline"] = False
    state["payload"]["cpu_usage_percent"] = 42

    page.evaluate("loadMetrics()")

    expect(page.locator("#m-cpu")).to_have_text("42%")


def test_overlapping_metrics_requests(metrics_page):
    page, state = metrics_page

    calls = page.evaluate("""
        async () => {
            const original = window.fetch;
            const pending = [];

            window.fetch = (url, opts) => {
                if (url === '/api/system/stats') {
                    return new Promise(resolve => {
                        pending.push(resolve);
                    });
                }

                return original(url, opts);
            };

            try {
                const first = loadMetrics();
                const second = loadMetrics();

                const count = pending.length;

                for (const resolve of pending) {
                    resolve(new Response(JSON.stringify({
                        cpu_usage_percent: 20,
                        ram_usage_percent: 40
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
