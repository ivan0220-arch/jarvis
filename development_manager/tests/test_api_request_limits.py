import pytest
from unittest.mock import AsyncMock

from jarvis.gateway.api.request_limits import BodyLimitMiddleware


def scope(headers=None, path="/api/tools/echo", kind="http"):
    return {
        "type": kind,
        "path": path,
        "headers": headers or [],
    }


async def test_stream_over_limit():
    downstream = AsyncMock()
    receive = AsyncMock(side_effect=[
        {"type": "http.request", "body": b"1234", "more_body": True},
        {"type": "http.request", "body": b"56789", "more_body": True},
        {"type": "http.request", "body": b"unused"},
    ])
    send = AsyncMock()

    middleware = BodyLimitMiddleware(downstream, max_body_size=8)
    await middleware(scope(), receive, send)

    assert receive.await_count == 2
    downstream.assert_not_called()
    assert send.await_args_list[0].args[0]["status"] == 413


async def test_stream_at_limit_replays_exact_bytes():
    receive = AsyncMock(side_effect=[
        {"type": "http.request", "body": b"1234", "more_body": True},
        {"type": "http.request", "body": b"5678", "more_body": False},
        {"type": "http.disconnect"},
    ])

    async def downstream(scope, receive, send):
        assert await receive() == {
            "type": "http.request",
            "body": b"12345678",
            "more_body": False,
        }
        assert await receive() == {"type": "http.disconnect"}

    middleware = BodyLimitMiddleware(downstream, max_body_size=8)
    await middleware(scope(), receive, AsyncMock())


async def test_declared_oversized_body_rejected_before_read():
    downstream = AsyncMock()
    receive = AsyncMock()
    send = AsyncMock()

    middleware = BodyLimitMiddleware(downstream, max_body_size=8)
    await middleware(scope([(b"content-length", b"9")]), receive, send)

    receive.assert_not_called()
    downstream.assert_not_called()
    assert send.await_args_list[0].args[0]["status"] == 413


@pytest.mark.parametrize("value", [b"-1", b"invalid", b""])
async def test_invalid_content_length(value):
    downstream = AsyncMock()
    receive = AsyncMock()
    send = AsyncMock()

    middleware = BodyLimitMiddleware(downstream, max_body_size=8)
    await middleware(scope([(b"content-length", value)]), receive, send)

    receive.assert_not_called()
    downstream.assert_not_called()
    assert send.await_args_list[0].args[0]["status"] == 400


async def test_disconnected_client_is_not_forwarded():
    downstream = AsyncMock()
    receive = AsyncMock(side_effect=[
        {"type": "http.request", "body": b"123", "more_body": True},
        {"type": "http.disconnect"},
    ])
    send = AsyncMock()

    middleware = BodyLimitMiddleware(downstream, max_body_size=8)
    await middleware(scope(), receive, send)

    downstream.assert_not_called()
    send.assert_not_called()


@pytest.mark.parametrize(
    "kind,path",
    [("http", "/bg.jpg"), ("websocket", "/ws/events")],
)
async def test_non_api_scope_is_unchanged(kind, path):
    downstream = AsyncMock()
    receive = AsyncMock()
    send = AsyncMock()
    request_scope = scope(path=path, kind=kind)

    middleware = BodyLimitMiddleware(downstream)
    await middleware(request_scope, receive, send)

    downstream.assert_awaited_once_with(request_scope, receive, send)
    receive.assert_not_called()


async def test_empty_request_body():
    receive = AsyncMock(return_value={
        "type": "http.request",
        "body": b"",
        "more_body": False,
    })

    async def downstream(scope, receive, send):
        message = await receive()
        assert message["body"] == b""
        assert message["more_body"] is False

    middleware = BodyLimitMiddleware(downstream)
    await middleware(scope(), receive, AsyncMock())
