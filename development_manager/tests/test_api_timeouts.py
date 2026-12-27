import asyncio
import pytest

from types import SimpleNamespace
from unittest.mock import AsyncMock
from fastapi.testclient import TestClient

from jarvis.gateway.api import server
from development_manager.core.tool import ToolResult


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "1")
    with TestClient(server.app) as client:
        yield client


@pytest.mark.parametrize(
    "endpoint,constant,kind,payload",
    [
        (
            "/api/tools/echo",
            "TOOL_TIMEOUT_SECONDS",
            "tool",
            {"arguments": {}},
        ),
        (
            "/api/command",
            "COMMAND_TIMEOUT_SECONDS",
            "command",
            {"text": "status"},
        ),
        (
            "/api/workflows/demo",
            "WORKFLOW_TIMEOUT_SECONDS",
            "workflow",
            {},
        ),
    ],
)
def test_operation_timeout(
    client, monkeypatch, endpoint, constant, kind, payload
):
    cancelled = []

    monkeypatch.setattr(server, constant, 0.02, raising=False)

    async def slow(*args, **kwargs):
        try:
            await asyncio.sleep(0.15)
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

        if kind == "tool":
            return ToolResult(tool="echo", success=True, output={})

        if kind == "command":
            return SimpleNamespace(
                success=True,
                response="ok",
                error=None,
                recognized=True,
                exit_requested=False,
            )

        return SimpleNamespace(
            to_dict=lambda: {
                "workflow_id": "TEST",
                "success": True,
                "started_at": "2026-12-24T00:00:00+00:00",
                "completed_at": "2026-12-24T00:00:01+00:00",
                "error": None,
                "results": {},
            }
        )

    if kind == "tool":
        monkeypatch.setattr(server.tools, "execute", slow)
    elif kind == "command":
        monkeypatch.setattr(
            server,
            "_get_jarvis",
            lambda: SimpleNamespace(async_process_command_result=slow),
        )
    else:
        monkeypatch.setattr(
            server,
            "WorkflowEngine",
            lambda *args, **kwargs: SimpleNamespace(run=slow),
        )

    response = client.post(endpoint, json=payload)

    assert response.status_code == 504
    assert response.json() == {"detail": "Operation timed out"}
    assert cancelled == [True]


def test_timeout_cannot_be_hidden_by_handler(client, monkeypatch):
    monkeypatch.setattr(
        server, "TOOL_TIMEOUT_SECONDS", 0.02, raising=False
    )

    async def slow(request):
        try:
            await asyncio.sleep(0.15)
        except asyncio.CancelledError:
            pass

        return ToolResult(tool="echo", success=True, output={})

    monkeypatch.setattr(server.tools, "execute", slow)

    response = client.post("/api/tools/echo", json={"arguments": {}})

    assert response.status_code == 504


def test_internal_timeout_is_not_api_deadline(client, monkeypatch):
    monkeypatch.setattr(
        server.tools,
        "execute",
        AsyncMock(side_effect=TimeoutError("internal failure")),
    )

    response = client.post("/api/tools/echo", json={"arguments": {}})

    assert response.status_code == 500


@pytest.mark.parametrize(
    "endpoint",
    [
        "/api/tools/{tool_name}",
        "/api/command",
        "/api/workflows/demo",
    ],
)
def test_operation_timeout_is_documented(endpoint):
    responses = server.app.openapi()["paths"][endpoint]["post"]["responses"]

    assert "504" in responses

    schema = responses["504"]["content"]["application/json"]["schema"]

    assert schema["$ref"].endswith("/ErrorResponse")


async def test_external_operation_cancellation_propagates():
    from jarvis.gateway.api.operation_timeout import await_api_operation

    started = asyncio.Event()
    finished = asyncio.Event()

    async def operation():
        started.set()

        try:
            await asyncio.Event().wait()
        finally:
            finished.set()

    task = asyncio.create_task(
        await_api_operation(operation(), 10)
    )

    await started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert finished.is_set()


@pytest.mark.parametrize("partial", [False, True])
async def test_slow_request_body_times_out(partial):
    from jarvis.gateway.api.request_limits import BodyLimitMiddleware

    calls = 0

    async def receive():
        nonlocal calls
        calls += 1

        if partial and calls == 1:
            return {
                "type": "http.request",
                "body": b"partial",
                "more_body": True,
            }

        await asyncio.sleep(0.2)

        return {
            "type": "http.request",
            "body": b"",
            "more_body": False,
        }

    downstream = AsyncMock()
    send = AsyncMock()

    middleware = BodyLimitMiddleware(
        downstream,
        body_timeout_seconds=0.02,
    )

    await middleware(
        {
            "type": "http",
            "path": "/api/command",
            "headers": [],
        },
        receive,
        send,
    )

    downstream.assert_not_called()
    assert send.await_args_list[0].args[0]["status"] == 408
