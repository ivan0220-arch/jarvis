from development_manager.agents.base_agent import AgentTask
from development_manager.core.application import Application
from development_manager.core.tool import ToolRegistry


async def test_default_tool_used(orchestrator_component):
    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    try:
        task = AgentTask(
            task_id="ARCH-001",
            description="Scan project",
            context={"arguments": {"root": "."}},
        )

        result = await orchestrator_component.orchestrator.execute_task(
            "Architect Agent", task
        )

        assert result.success is True
        assert result.output["tool"] == "project_scan"
        assert result.output["output"]["module_count"] > 0

    finally:
        await app.stop()


async def test_tool_override_via_context(orchestrator_component):
    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    try:
        task = AgentTask(
            task_id="ARCH-002",
            description="Impact analysis",
            context={
                "tool": "dependency_graph",
                "arguments": {
                    "root": ".",
                    "changed": "development_manager/core/tool.py",
                },
            },
        )

        result = await orchestrator_component.orchestrator.execute_task(
            "Architect Agent", task
        )

        assert result.success is True
        assert result.output["tool"] == "dependency_graph"

    finally:
        await app.stop()


async def test_tool_not_found(orchestrator_component):
    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    try:
        task = AgentTask(
            task_id="ARCH-003",
            description="Unknown tool",
            context={"tool": "nonexistent_tool", "arguments": {}},
        )

        result = await orchestrator_component.orchestrator.execute_task(
            "Architect Agent", task
        )

        assert result.success is False
        assert result.output["status"] == "tool_not_found"
        assert "nonexistent_tool" in result.error
        assert "nonexistent_tool" in result.output["error"]

    finally:
        await app.stop()


async def test_failed_tool_produces_failed_agent_result():
    from development_manager.agents.universal_agent import UniversalAgent
    from development_manager.core.tool import Tool, ToolResult

    class FailingTool(Tool):
        name = "failing_tool"

        async def run(self, request):
            return ToolResult(
                tool=self.name,
                success=False,
                output={"details": "diagnostics"},
                error="Tool operation failed",
            )

    tools = ToolRegistry()
    tools.register(FailingTool())

    agent = UniversalAgent(
        name="FailureAgent",
        description="failure test",
        instructions="test failures",
        tools=tools,
        default_tool="failing_tool",
    )

    await agent.initialize()
    await agent.start()

    try:
        result = await agent.execute(
            AgentTask(task_id="FAIL-01", description="Run failed tool")
        )

        assert result.success is False
        assert result.error == "Tool operation failed"
        assert result.output["output"] == {"details": "diagnostics"}
        assert agent.task_history[-1] is result
        assert agent.state.value == "running"

    finally:
        await agent.stop()


async def test_no_tool_selected_produces_failed_agent_result():
    from development_manager.agents.universal_agent import UniversalAgent

    agent = UniversalAgent(
        name="NoToolAgent",
        description="no tool test",
        instructions="test missing tool",
        tools=ToolRegistry(),
    )

    await agent.initialize()
    await agent.start()

    try:
        result = await agent.execute(
            AgentTask(task_id="FAIL-02", description="No tool selected")
        )

        assert result.success is False
        assert result.output["status"] == "no_tool_selected"
        assert result.error

    finally:
        await agent.stop()


async def test_tool_payload_does_not_override_real_success_status():
    from development_manager.agents.universal_agent import UniversalAgent
    from development_manager.core.tool import Tool, ToolResult

    class SuccessfulTool(Tool):
        name = "successful_tool"

        async def run(self, request):
            return ToolResult(
                tool=self.name,
                success=True,
                output={"success": False},
            )

    tools = ToolRegistry()
    tools.register(SuccessfulTool())

    agent = UniversalAgent(
        name="SuccessAgent",
        description="success test",
        instructions="test structured status",
        tools=tools,
        default_tool="successful_tool",
    )

    await agent.initialize()
    await agent.start()

    try:
        result = await agent.execute(
            AgentTask(task_id="SUCCESS-01", description="Run tool")
        )

        assert result.success is True
        assert result.output["output"] == {"success": False}

    finally:
        await agent.stop()
