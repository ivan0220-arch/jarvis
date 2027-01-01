import asyncio
import socket

from contextlib import asynccontextmanager

import pytest

from development_manager.execution.runtime_health import (
    RuntimeHealthProbe,
    RuntimeHealthState as State,
)


LIVE = (200, b'{"status":"alive"}', "")
READY = (200, b'{"status":"ready"}', "")


@asynccontextmanager
async def server(live=LIVE, ready=READY, delay=0):
    tasks = set()
    requests = []

    async def handle(reader, writer):
        task = asyncio.current_task()
        tasks.add(task)

        try:
            request = await reader.readuntil(b"\r\n\r\n")
            path = request.split(b" ")[1].decode("ascii")

            requests.append(path)

            if delay:
                await asyncio.sleep(delay)

            status, body, headers = (
                live if path == "/api/health/live" else ready
            )

            response = (
                f"HTTP/1.1 {status} Test\r\n"
                f"Content-Length: {len(body)}\r\n"
                "Connection: close\r\n"
                "Content-Type: application/json\r\n"
                f"{headers}\r\n"
            ).encode("ascii") + body

            writer.write(response)
            await writer.drain()

        except (OSError, asyncio.IncompleteReadError):
            pass

        finally:
            writer.close()

            try:
                await writer.wait_closed()
            except OSError:
                pass

            tasks.discard(task)

    listener = await asyncio.start_server(
        handle, "127.0.0.1", 0
    )

    port = listener.sockets[0].getsockname()[1]

    try:
        yield port, requests

    finally:
        listener.close()
        await listener.wait_closed()

        for task in tuple(tasks):
            task.cancel()

        await asyncio.gather(
            *tuple(tasks), return_exceptions=True
        )


async def test_ready():
    async with server() as (port, requests):
        result = await RuntimeHealthProbe(port).check()

    assert result.state == State.READY
    assert result.live
    assert result.ready
    assert len(requests) == 2


async def test_not_ready():
    async with server(
        ready=(503, b'{"status":"not_ready"}', "")
    ) as (port, _):
        result = await RuntimeHealthProbe(port).check()

    assert result.state == State.NOT_READY
    assert result.live
    assert not result.ready


async def test_unreachable():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]

        result = await RuntimeHealthProbe(port).check()

    assert result.state == State.UNREACHABLE


async def test_timeout():
    async with server(delay=0.5) as (port, _):
        result = await RuntimeHealthProbe(
            port, timeout=0.05
        ).check()

    assert result.state == State.TIMEOUT


async def test_invalid_json():
    async with server(
        live=(200, b"not-json", "")
    ) as (port, _):
        result = await RuntimeHealthProbe(port).check()

    assert result.state == State.INVALID


async def test_invalid_liveness_status():
    async with server(
        live=(500, b'{"status":"alive"}', "")
    ) as (port, _):
        result = await RuntimeHealthProbe(port).check()

    assert result.state == State.INVALID


async def test_invalid_readiness_response():
    async with server(
        ready=(200, b'{"status":"unexpected"}', "")
    ) as (port, _):
        result = await RuntimeHealthProbe(port).check()

    assert result.state == State.INVALID
    assert result.live
    assert not result.ready


async def test_response_size_limit():
    async with server(
        live=(200, b"x" * 10000, "")
    ) as (port, _):
        result = await RuntimeHealthProbe(port).check()

    assert result.state == State.INVALID


async def test_redirect_not_followed():
    async with server(
        live=(302, b"{}", "Location: /api/health/ready\r\n")
    ) as (port, requests):
        result = await RuntimeHealthProbe(port).check()

    assert result.state == State.INVALID
    assert len(requests) == 1


async def test_unexpected_content_encoding():
    async with server(
        live=(200, b"{}", "Content-Encoding: gzip\r\n")
    ) as (port, _):
        result = await RuntimeHealthProbe(port).check()

    assert result.state == State.INVALID


async def test_external_proxy_ignored(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("NO_PROXY", "")

    async with server() as (port, _):
        result = await RuntimeHealthProbe(port).check()

    assert result.state == State.READY


async def test_cancellation_propagates():
    async with server(delay=1) as (port, _):
        task = asyncio.create_task(
            RuntimeHealthProbe(port).check()
        )

        await asyncio.sleep(0.01)
        task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await task


@pytest.mark.parametrize("port,timeout", [
    (True, 5),
    (0, 5),
    (65536, 5),
    (8000, -1),
    (8000, float("inf")),
])
def test_invalid_configuration(port, timeout):
    with pytest.raises(ValueError):
        RuntimeHealthProbe(port, timeout=timeout)
