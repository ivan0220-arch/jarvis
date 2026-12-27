import asyncio
import re
import socket
import threading
import time

import pytest
import uvicorn

from development_manager.core.events import Event
from development_manager.core.event_types import EventType


def test_real_web_ui_integration(monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")

    from jarvis.gateway.api import server

    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "0")
    monkeypatch.setenv("JARVIS_PASSWORD", "ui-test-password")

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(128)

    port = listener.getsockname()[1]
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
    loop = asyncio.new_event_loop()

    def run_server():
        asyncio.set_event_loop(loop)

        try:
            loop.run_until_complete(
                api_server.serve(sockets=[listener])
            )
        finally:
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.close()

    thread = threading.Thread(
        target=run_server,
        daemon=True,
    )

    thread.start()

    try:
        deadline = time.monotonic() + 20

        while not api_server.started:
            assert thread.is_alive(), "API server stopped unexpectedly"
            assert time.monotonic() < deadline, "API startup timed out"
            time.sleep(0.05)

        with playwright.sync_playwright() as pw:
            browser = pw.chromium.launch(
                channel="msedge",
                headless=True,
            )

            try:
                context = browser.new_context(
                    viewport={"width": 1440, "height": 900}
                )

                page = context.new_page()
                page.set_default_timeout(15000)

                external_requests = []

                def local_only(route):
                    if route.request.url.startswith(base + "/"):
                        route.continue_()
                    else:
                        external_requests.append(route.request.url)
                        route.abort()

                page.route("**/*", local_only)

                # Authentication
                assert page.request.get(
                    base + "/api/tools"
                ).status == 401

                page.goto(base + "/login")

                password = page.locator('input[type="password"]')
                password.fill("ui-test-password")
                password.press("Enter")

                page.wait_for_url(base + "/")

                assert page.request.get(
                    base + "/api/tools"
                ).status == 200

                # Local CSS
                assert page.request.get(
                    base + "/assets/tailwind.css"
                ).status == 200

                assert page.evaluate("""
                    Array.from(document.styleSheets).some(
                        sheet => sheet.href &&
                        sheet.href.endsWith('/assets/tailwind.css')
                    )
                """)

                # WebSocket
                playwright.expect(
                    page.locator("#ws-status")
                ).to_contain_text("online")

                # System metrics
                for metric in ("m-cpu", "m-ram"):
                    playwright.expect(
                        page.locator("#" + metric)
                    ).to_have_text(
                        re.compile(r"\d+(?:[.,]\d+)?\s*%")
                    )

                # Navigation
                tabs = (
                    "chat",
                    "agents",
                    "tasks",
                    "voice",
                    "resources",
                    "logs",
                    "settings",
                    "dashboard",
                )

                for tab in tabs:
                    page.locator(
                        f'[data-tab="{tab}"]'
                    ).first.click()

                    playwright.expect(
                        page.locator("#view-" + tab)
                    ).to_be_visible()

                    assert page.locator(
                        ".view:not(.hidden)"
                    ).count() == 1

                # Safe real command
                command = page.locator("#cmd-input")
                command.fill("статус")

                with page.expect_response(
                    lambda response:
                        response.url == base + "/api/command"
                        and response.request.method == "POST",
                    timeout=30000,
                ) as response_info:
                    command.press("Enter")

                response = response_info.value

                assert response.status == 200

                result = response.json()

                assert result["success"] is True
                assert result["recognized"] is True

                playwright.expect(command).to_have_value("")

                # Real EventBus -> WebSocket -> browser
                event = Event(
                    name=EventType.APPLICATION_STARTED.value,
                    source="ui-integration-test",
                    payload={"test": True},
                )

                future = asyncio.run_coroutine_threadsafe(
                    server.wf_app.publish_event(event),
                    loop,
                )

                future.result(timeout=10)

                playwright.expect(
                    page.locator("#toasts")
                ).to_contain_text("ui-integration-test")

                # No external HTTP dependencies
                assert external_requests == []

                # Logout
                page.locator(
                    'button[title="Выйти"]'
                ).first.click()

                page.wait_for_url(base + "/login")

                assert page.request.get(
                    base + "/api/tools"
                ).status == 401

                context.close()

            finally:
                browser.close()

    finally:
        api_server.should_exit = True
        thread.join(timeout=20)
        listener.close()

    assert not thread.is_alive()
    assert server.wf_app.running is False
    assert not server.websocket_manager.clients
    assert not server.websocket_manager.subscriptions
