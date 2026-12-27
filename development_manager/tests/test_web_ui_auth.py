from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")
expect = pw.expect

LOGIN_HTML = (
    Path(__file__).resolve().parents[2]
    / "jarvis/gateway/api/login.html"
).read_text(encoding="utf-8-sig")

URL = "http://jarvis.test/login"
LOGIN_API = "http://jarvis.test/api/auth/login"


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
def page(browser):
    context = browser.new_context()

    context.route("**/*", lambda route: route.abort())

    page = context.new_page()

    page.route(
        URL,
        lambda route: route.fulfill(
            status=200,
            content_type="text/html; charset=utf-8",
            body=LOGIN_HTML,
        ),
    )

    yield page
    context.close()


def test_empty_password(page):
    requests = []

    def handle(route):
        requests.append(route.request)
        route.fulfill(status=401, body="{}")

    page.route(LOGIN_API, handle)
    page.goto(URL)

    page.locator('button[type="submit"]').click()

    expect(page.locator("#error")).to_have_text(
        "Введите пароль"
    )

    assert not requests


def test_invalid_password(page):
    page.route(
        LOGIN_API,
        lambda route: route.fulfill(status=401, body="{}"),
    )

    page.goto(URL)

    page.locator("#password").fill("wrong-password")
    page.locator('button[type="submit"]').click()

    expect(page.locator("#error")).to_have_text(
        "Неверный пароль"
    )
    expect(page.locator("#password")).to_have_value("")
    expect(page.locator('button[type="submit"]')).to_be_enabled()


def test_rate_limit_message(page):
    page.route(
        LOGIN_API,
        lambda route: route.fulfill(status=429, body="{}"),
    )

    page.goto(URL)

    page.locator("#password").fill("test-password")
    page.locator('button[type="submit"]').click()

    expect(page.locator("#error")).to_have_text(
        "Слишком много попыток. Попробуйте позже."
    )


def test_network_failure(page):
    page.route(LOGIN_API, lambda route: route.abort())

    page.goto(URL)

    page.locator("#password").fill("test-password")
    page.locator('button[type="submit"]').click()

    expect(page.locator("#error")).to_have_text(
        "Нет соединения с сервером JARVIS"
    )

    expect(page.locator('button[type="submit"]')).to_be_enabled()


def test_duplicate_login_is_blocked(page):
    requests = []

    def handle(route):
        requests.append(route.request)
        route.fulfill(status=401, body="{}")

    page.route(LOGIN_API, handle)
    page.goto(URL)

    page.locator("#password").fill("test-password")

    page.evaluate("""
        () => {
            const form = document.querySelector('form');

            for (let i = 0; i < 5; i++) {
                form.dispatchEvent(
                    new Event('submit', {
                        cancelable: true,
                        bubbles: true
                    })
                );
            }
        }
    """)

    expect(page.locator("#error")).to_have_text(
        "Неверный пароль"
    )

    assert len(requests) == 1


def test_successful_login_redirect(page):
    page.route(
        LOGIN_API,
        lambda route: route.fulfill(status=200, body="{}"),
    )

    page.route(
        "http://jarvis.test/",
        lambda route: route.fulfill(
            status=200,
            content_type="text/html",
            body="<html><body>Dashboard</body></html>",
        ),
    )

    page.goto(URL)

    page.locator("#password").fill("test-password")
    page.locator('button[type="submit"]').click()

    page.wait_for_url("http://jarvis.test/")

    expect(page.locator("body")).to_have_text("Dashboard")


def test_real_login_and_logout(browser, monkeypatch):
    import socket
    import threading
    import time

    import uvicorn
    from jarvis.gateway.api import server

    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "0")
    monkeypatch.setenv("JARVIS_PASSWORD", "ui-test-password")

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        listener.listen(128)

        base = f"http://127.0.0.1:{port}"

        config = uvicorn.Config(
            server.app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            access_log=False,
            lifespan="on",
        )

        api_server = uvicorn.Server(config)

        thread = threading.Thread(
            target=api_server.run,
            kwargs={"sockets": [listener]},
            daemon=True,
        )

        thread.start()
        context = None

        try:
            deadline = time.monotonic() + 15

            while not api_server.started:
                if not thread.is_alive():
                    pytest.fail("API server failed to start")

                if time.monotonic() >= deadline:
                    pytest.fail("API startup timed out")

                time.sleep(0.05)

            context = browser.new_context()

            def network_filter(route):
                if route.request.url.startswith(base + "/"):
                    route.continue_()
                else:
                    route.abort()

            context.route("**/*", network_filter)

            page = context.new_page()

            # Anonymous client must be rejected.
            response = page.request.get(base + "/api/tools")
            assert response.status == 401

            # Login through the actual HTML form.
            page.goto(base + "/login")

            page.locator("#password").fill(
                "ui-test-password"
            )

            page.locator('button[type="submit"]').click()
            page.wait_for_url(base + "/")

            # Valid session grants API access.
            response = page.request.get(base + "/api/tools")
            assert response.status == 200

            # Failed logout must not redirect.
            logout_url = base + "/api/auth/logout"

            page.route(
                logout_url,
                lambda route: route.fulfill(
                    status=503,
                    body="{}",
                ),
            )

            page.locator('[onclick*="logout("]').first.click()

            expect(page.locator("#toasts")).to_contain_text(
                "Не удалось завершить сессию"
            )

            assert page.url == base + "/"

            # Restore the real logout endpoint.
            page.unroute(logout_url)

            page.locator('[onclick*="logout("]').first.click()
            page.wait_for_url(base + "/login")

            # Session must no longer grant access.
            response = page.request.get(base + "/api/tools")
            assert response.status == 401

        finally:
            if context is not None:
                context.close()

            api_server.should_exit = True
            thread.join(timeout=15)

        assert not thread.is_alive()
        assert not server.wf_app.running
        assert not server.websocket_manager.clients
        assert not server.websocket_manager.subscriptions
