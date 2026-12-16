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

        assert result.success is True
        assert result.output["status"] == "tool_not_found"
        assert "nonexistent_tool" in result.output["error"]

    finally:
        await app.stop()