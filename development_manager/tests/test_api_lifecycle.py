import asyncio
import pytest

from types import SimpleNamespace
from jarvis.gateway.api import server


@pytest.fixture
def lifecycle(monkeypatch):
    monkeypatch.setenv("JARVIS_SECRET_KEY", "test-lifecycle-secret-key")
    monkeypatch.setenv("JARVIS_ENV", "development")

    calls = []
    failures = set()

    def action(name):
        async def execute():
            calls.append(name)
            if name in failures:
                raise RuntimeError(name)
        return execute

    monkeypatch.setattr(
        server,
        "wf_app",
        SimpleNamespace(
            start=action("app.start"),
            stop=action("app.stop"),
        ),
    )

    monkeypatch.setattr(
        server,
        "websocket_manager",
        SimpleNamespace(
            start=action("websocket.start"),
            stop=action("websocket.stop"),
        ),
    )

    return calls, failures


async def test_normal_lifecycle_order(lifecycle):
    calls, _ = lifecycle

    async with server.lifespan(server.app):
        calls.append("running")

    assert calls == [
        "app.start",
        "websocket.start",
        "running",
        "websocket.stop",
        "app.stop",
    ]


@pytest.mark.parametrize(
    "failure,expected",
    [
        (
            "app.start",
            ["app.start", "app.stop"],
        ),
        (
            "websocket.start",
            [
                "app.start",
                "websocket.start",
                "websocket.stop",
                "app.stop",
            ],
        ),
    ],
)
async def test_startup_failure_cleanup(lifecycle, failure, expected):
    calls, failures = lifecycle
    failures.add(failure)

    with pytest.raises(RuntimeError, match=failure):
        async with server.lifespan(server.app):
            pytest.fail("Startup must not succeed")

    assert calls == expected


@pytest.mark.parametrize(
    "exception_type",
    [RuntimeError, asyncio.CancelledError],
)
async def test_abnormal_shutdown_cleanup(lifecycle, exception_type):
    calls, _ = lifecycle

    with pytest.raises(exception_type):
        async with server.lifespan(server.app):
            raise exception_type("interrupted")

    assert calls == [
        "app.start",
        "websocket.start",
        "websocket.stop",
        "app.stop",
    ]


async def test_websocket_stop_failure_still_stops_app(lifecycle):
    calls, failures = lifecycle
    failures.add("websocket.stop")

    with pytest.raises(RuntimeError, match="websocket.stop"):
        async with server.lifespan(server.app):
            pass

    assert calls[-2:] == ["websocket.stop", "app.stop"]


async def test_startup_error_preserved_during_cleanup(lifecycle):
    calls, failures = lifecycle
    failures.update({"websocket.start", "websocket.stop"})

    with pytest.raises(RuntimeError, match="websocket.start"):
        async with server.lifespan(server.app):
            pytest.fail("Startup must not succeed")

    assert calls == [
        "app.start",
        "websocket.start",
        "websocket.stop",
        "app.stop",
    ]
