import pytest
from unittest.mock import Mock, AsyncMock
from fastapi.testclient import TestClient

from jarvis.gateway.api import server


SECRET = "private-internal-error-marker"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "1")

    with TestClient(
        server.app,
        raise_server_exceptions=False,
    ) as client:
        yield client


@pytest.mark.parametrize(
    "method,endpoint,target,attribute",
    [
        ("GET", "/api/tasks", "kb", "list_recent"),
        ("GET", "/api/usage/stats", "token_tracker", "total_cost"),
        ("GET", "/api/system/stats", "system_info", "get_os"),
        ("POST", "/api/tools/echo", "tools", "execute"),
    ],
)
def test_unhandled_error_has_safe_json(
    client, monkeypatch, method, endpoint, target, attribute
):
    mock_type = AsyncMock if attribute == "execute" else Mock

    monkeypatch.setattr(
        getattr(server, target),
        attribute,
        mock_type(side_effect=RuntimeError(SECRET)),
    )

    kwargs = {"json": {"arguments": {}}} if method == "POST" else {}
    response = client.request(method, endpoint, **kwargs)

    assert response.status_code == 500
    assert SECRET not in response.text
    assert response.json() == {"detail": "Internal server error"}


def test_invalid_response_has_safe_json(client, monkeypatch):
    tracker = Mock()
    tracker.total_cost.return_value = 0.0
    tracker.total_tokens.return_value = SECRET
    tracker.stats_by_agent.return_value = []

    monkeypatch.setattr(server, "token_tracker", tracker)

    response = client.get("/api/usage/stats")

    assert response.status_code == 500
    assert SECRET not in response.text
    assert response.json() == {"detail": "Internal server error"}


def test_not_found_status_preserved(client):
    response = client.post(
        "/api/tools/nonexistent_test_tool",
        json={"arguments": {}},
    )

    assert response.status_code == 404
    assert "detail" in response.json()


def test_retry_after_header_preserved(client, monkeypatch):
    monkeypatch.setattr(
        server.login_limiter,
        "attempt",
        Mock(return_value=(False, 17, False)),
    )

    response = client.post(
        "/api/auth/login",
        json={"password": "test"},
    )

    assert response.status_code == 429
    assert response.headers["Retry-After"] == "17"


def test_internal_exception_is_not_reraised(monkeypatch, caplog):
    import logging

    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "1")
    monkeypatch.setattr(
        server.token_tracker,
        "total_cost",
        Mock(side_effect=RuntimeError(SECRET)),
    )

    caplog.set_level(logging.ERROR, logger="jarvis.api.errors")

    api_logger = logging.getLogger("jarvis.api.errors")
    api_logger.addHandler(caplog.handler)
    monkeypatch.setattr(api_logger, "propagate", False)

    client = TestClient(server.app, raise_server_exceptions=True)
    try:
        response = client.get("/api/usage/stats")
    finally:
        client.close()
        api_logger.removeHandler(caplog.handler)

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert SECRET not in caplog.text
    assert "RuntimeError" in caplog.text


async def test_error_after_response_start():
    from jarvis.gateway.api.api_errors import APIErrorMiddleware

    async def downstream(scope, receive, send):
        await send({
            "type": "http.response.start",
            "status": 200,
            "headers": [],
        })
        raise RuntimeError("stream interrupted")

    send = AsyncMock()
    middleware = APIErrorMiddleware(downstream)

    with pytest.raises(RuntimeError, match="stream interrupted"):
        await middleware(
            {"type": "http", "path": "/api/test"},
            AsyncMock(),
            send,
        )

    assert send.await_count == 1
    assert send.await_args.args[0]["status"] == 200


async def test_api_cancellation_propagates():
    import asyncio
    from jarvis.gateway.api.api_errors import APIErrorMiddleware

    async def downstream(scope, receive, send):
        raise asyncio.CancelledError()

    send = AsyncMock()

    with pytest.raises(asyncio.CancelledError):
        await APIErrorMiddleware(downstream)(
            {"type": "http", "path": "/api/test"},
            AsyncMock(),
            send,
        )

    send.assert_not_called()


@pytest.mark.parametrize(
    "kind,path",
    [("http", "/login"), ("websocket", "/ws/events")],
)
async def test_non_api_exception_is_not_intercepted(kind, path):
    from jarvis.gateway.api.api_errors import APIErrorMiddleware

    downstream = AsyncMock(side_effect=RuntimeError("test"))
    send = AsyncMock()

    with pytest.raises(RuntimeError, match="test"):
        await APIErrorMiddleware(downstream)(
            {"type": kind, "path": path},
            AsyncMock(),
            send,
        )

    send.assert_not_called()


async def test_successful_response_is_unchanged():
    from jarvis.gateway.api.api_errors import APIErrorMiddleware

    messages = [
        {
            "type": "http.response.start",
            "status": 201,
            "headers": [],
        },
        {
            "type": "http.response.body",
            "body": b"created",
            "more_body": False,
        },
    ]

    async def downstream(scope, receive, send):
        for message in messages:
            await send(message)

    send = AsyncMock()

    await APIErrorMiddleware(downstream)(
        {"type": "http", "path": "/api/test"},
        AsyncMock(),
        send,
    )

    assert [call.args[0] for call in send.await_args_list] == messages
