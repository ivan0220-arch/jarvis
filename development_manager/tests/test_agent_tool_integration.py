from development_manager.agents.base_agent import AgentTask
from development_manager.core.application import Application
from development_manager.core.tool import Tool, ToolResult


class IntegrationProbeTool(Tool):
    name = "integration_probe"

    def __init__(self):
        self.calls = []

    async def run(self, request):
        self.calls.append(request)

        mode = request.arguments.get("mode", "success")

        if mode == "exception":
            raise RuntimeError("Simulated tool exception")

        if mode == "invalid":
            return {"success": True}

        if mode == "wrong_name":
            return ToolResult(
                tool="wrong_tool",
                success=True,
            )

        if mode == "failure":
            return ToolResult(
                tool=self.name,
                success=False,
                error="Simulated tool failure",
            )

        return ToolResult(
            tool=self.name,
            success=True,
            output={
                "arguments": request.arguments,
                "context": request.context,
            },
        )


async def test_agent_tool_integration(
    tools,
    agent_registry,
    orchestrator_component,
):
    probe = IntegrationProbeTool()
    tools.register(probe)

    app = Application()
    app.registry.register(orchestrator_component)

    await app.start()

    orchestrator = orchestrator_component.orchestrator
    developer = agent_registry.get("Developer Agent")

    async def execute(task_id, context):
        return await orchestrator.execute_task(
            "Developer Agent",
            AgentTask(
                task_id=task_id,
                description=f"Integration task {task_id}",
                context=context,
            ),
        )

    try:
        # 1. Default production tool
        default = await execute(
            "TOOL-DEFAULT",
            {
                "arguments": {
                    "path": "development_manager/core/tool.py",
                },
            },
        )

        assert default.success is True, default.error
        assert default.output["tool"] == "python_syntax_check"

        # 2. Explicit tool selection and trusted context
        custom = await execute(
            "TOOL-CUSTOM",
            {
                "tool": "integration_probe",
                "agent": "Untrusted Agent",
                "arguments": {
                    "value": 42,
                    "nested": {"enabled": True},
                },
            },
        )

        assert custom.success is True, custom.error

        output = custom.output["output"]

        assert output["arguments"] == {
            "value": 42,
            "nested": {"enabled": True},
        }

        assert output["context"]["agent"] == "Developer Agent"
        assert output["context"]["task"] == "Integration task TOOL-CUSTOM"
        assert output["context"]["instructions"] == developer.instructions

        # 3. Failure propagation through all layers
        cases = [
            (
                "exception",
                "Simulated tool exception",
            ),
            (
                "invalid",
                "invalid result",
            ),
            (
                "wrong_name",
                "does not match",
            ),
            (
                "failure",
                "Simulated tool failure",
            ),
        ]

        for mode, expected_error in cases:
            result = await execute(
                f"TOOL-{mode}",
                {
                    "tool": "integration_probe",
                    "arguments": {"mode": mode},
                },
            )

            assert result.success is False
            assert result.error is not None
            assert expected_error.lower() in result.error.lower()
            assert result.output["success"] is False
            assert developer.state.value == "running"

        # 4. Unknown tool
        unknown = await execute(
            "TOOL-UNKNOWN",
            {
                "tool": "missing_integration_tool",
            },
        )

        assert unknown.success is False
        assert "missing_integration_tool" in unknown.error

        # 5. Invalid arguments must not reach the tool
        calls_before = len(probe.calls)

        invalid = await execute(
            "TOOL-INVALID-ARGS",
            {
                "tool": "integration_probe",
                "arguments": [1, 2, 3],
            },
        )

        assert invalid.success is False
        assert len(probe.calls) == calls_before

        # 6. Recovery without application restart
        recovered = await execute(
            "TOOL-RECOVERED",
            {
                "tool": "integration_probe",
                "arguments": {"value": "recovered"},
            },
        )

        assert recovered.success is True
        assert recovered.output["output"]["arguments"] == {
            "value": "recovered",
        }

        # No implicit retries
        assert len(probe.calls) == 6

        assert app.running is True

        for agent in agent_registry:
            assert agent.state.value == "running"

    finally:
        await app.stop()

    assert app.running is False
