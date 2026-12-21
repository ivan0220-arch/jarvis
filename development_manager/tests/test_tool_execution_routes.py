from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from development_manager.agents.base_agent import AgentTask
from development_manager.core.tool import ToolResult
from jarvis.core.tool_bridge import JarvisToolBridge


async def test_bridge_uses_registry_executor(tools, monkeypatch):
    executor = AsyncMock(return_value=ToolResult(
        tool="echo",
        success=True,
        output={"executed": True},
    ))

    monkeypatch.setattr(tools, "execute", executor)

    bridge = JarvisToolBridge(tools)

    result = await bridge.call("echo", {"hello": "world"})

    executor.assert_awaited_once()

    request = executor.await_args.args[0]

    assert request.name == "echo"
    assert request.arguments == {"hello": "world"}
    assert request.context == {"source": "jarvis"}
    assert result["output"] == {"executed": True}


async def test_bridge_rejects_invalid_arguments(tools):
    bridge = JarvisToolBridge(tools)

    result = await bridge.call("echo", [])

    assert result["success"] is False
    assert result["error"]


async def test_agent_uses_registry_executor(agent_registry, monkeypatch):
    agent = agent_registry.get("Architect Agent")

    executor = AsyncMock(return_value=ToolResult(
        tool="project_scan",
        success=True,
        output={"executed": True},
    ))

    monkeypatch.setattr(agent._tools, "execute", executor)

    await agent.initialize()
    await agent.start()

    try:
        result = await agent.execute(AgentTask(
            task_id="TOOL-ROUTE-01",
            description="Scan project",
            context={"arguments": {"root": "."}},
        ))

        executor.assert_awaited_once()

        request = executor.await_args.args[0]

        assert request.name == "project_scan"
        assert request.arguments == {"root": "."}
        assert request.context["agent"] == "Architect Agent"
        assert request.context["task"] == "Scan project"
        assert result.success is True

    finally:
        await agent.stop()


async def test_api_uses_registry_executor(monkeypatch):
    from jarvis.gateway.api import server

    executor = AsyncMock(return_value=ToolResult(
        tool="echo",
        success=True,
        output={"executed": True},
    ))

    monkeypatch.setattr(server.tools, "execute", executor)

    result = await server.run_tool(
        "echo",
        server.ToolRunRequest(arguments={"hello": "world"}),
    )

    executor.assert_awaited_once()

    request = executor.await_args.args[0]

    assert request.name == "echo"
    assert request.arguments == {"hello": "world"}
    assert request.context == {"source": "web_dashboard"}
    assert result["output"] == {"executed": True}


async def test_api_preserves_unknown_tool_status():
    from jarvis.gateway.api import server

    with pytest.raises(HTTPException) as exc_info:
        await server.run_tool(
            "nonexistent_test_tool",
            server.ToolRunRequest(arguments={}),
        )

    assert exc_info.value.status_code == 404