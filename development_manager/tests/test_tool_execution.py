import asyncio

import pytest

from development_manager.core.tool import (
    Tool,
    ToolRequest,
    ToolResult,
    ToolRegistry,
)


class ProbeTool(Tool):
    name = "probe"

    def __init__(self, handler):
        self.handler = handler

    async def run(self, request):
        return await self.handler(request)


def make_registry(handler):
    registry = ToolRegistry()
    registry.register(ProbeTool(handler))
    return registry


async def test_executor_preserves_request_and_context():
    received = []

    async def handler(request):
        received.append(request)
        return ToolResult(
            tool="probe",
            success=True,
            output=request.arguments,
        )

    registry = make_registry(handler)

    request = ToolRequest(
        name="probe",
        arguments={"value": 42},
        context={"source": "test", "approval": "test-context"},
    )

    result = await registry.execute(request)

    assert result.success is True
    assert result.output == {"value": 42}
    assert received[0] is request


async def test_executor_unknown_tool():
    registry = ToolRegistry()

    result = await registry.execute(
        ToolRequest(name="unknown")
    )

    assert result.success is False
    assert result.error


@pytest.mark.parametrize("request_data", [
    {"name": ""},
    {"name": "probe", "arguments": []},
    {"name": "probe", "context": []},
])
async def test_executor_rejects_invalid_request(request_data):
    calls = []

    async def handler(request):
        calls.append(request)
        return ToolResult(tool="probe", success=True)

    registry = make_registry(handler)

    result = await registry.execute(ToolRequest(**request_data))

    assert result.success is False
    assert result.error
    assert calls == []


async def test_executor_handles_tool_exception():
    async def handler(request):
        raise RuntimeError("Tool failure")

    registry = make_registry(handler)

    result = await registry.execute(ToolRequest(name="probe"))

    assert result.success is False
    assert "Tool failure" in result.error


@pytest.mark.parametrize("invalid", [
    {"success": True},
    ToolResult(tool="another_tool", success=True),
])
async def test_executor_rejects_invalid_result(invalid):
    async def handler(request):
        return invalid

    registry = make_registry(handler)

    result = await registry.execute(ToolRequest(name="probe"))

    assert isinstance(result, ToolResult)
    assert result.success is False
    assert result.error


async def test_executor_preserves_reported_failure():
    failure = ToolResult(
        tool="probe",
        success=False,
        error="Operation rejected",
    )

    async def handler(request):
        return failure

    registry = make_registry(handler)

    result = await registry.execute(ToolRequest(name="probe"))

    assert result is failure


async def test_executor_timeout_does_not_retry():
    calls = []

    async def handler(request):
        calls.append(True)
        await asyncio.Event().wait()

    registry = make_registry(handler)

    result = await registry.execute(
        ToolRequest(name="probe"),
        timeout=0.05,
    )

    assert result.success is False
    assert "timeout" in result.error.lower()
    assert len(calls) == 1


async def test_executor_propagates_cancellation():
    entered = asyncio.Event()

    async def handler(request):
        entered.set()
        await asyncio.Event().wait()

    registry = make_registry(handler)

    running = asyncio.create_task(
        registry.execute(ToolRequest(name="probe"))
    )

    await asyncio.wait_for(entered.wait(), timeout=2)

    running.cancel()

    with pytest.raises(asyncio.CancelledError):
        await running


async def test_executor_supports_concurrent_requests():
    entered = []
    both = asyncio.Event()

    async def handler(request):
        entered.append(request.arguments["value"])

        if len(entered) == 2:
            both.set()

        await both.wait()

        return ToolResult(
            tool="probe",
            success=True,
            output=request.arguments["value"],
        )

    registry = make_registry(handler)

    results = await asyncio.wait_for(
        asyncio.gather(
            registry.execute(
                ToolRequest(name="probe", arguments={"value": 1})
            ),
            registry.execute(
                ToolRequest(name="probe", arguments={"value": 2})
            ),
        ),
        timeout=2,
    )

    assert all(result.success for result in results)
    assert [result.output for result in results] == [1, 2]