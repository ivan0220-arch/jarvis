from development_manager.agents.base_agent import AgentTask
from development_manager.agents.developer_agent import DeveloperAgent


async def test_developer_agent_uses_python_syntax_check(tools):
    agent = DeveloperAgent(tools=tools)
    await agent.initialize()
    await agent.start()

    try:
        result = await agent.execute(AgentTask(
            task_id="DEV-001",
            description="Check syntax",
            context={
                "arguments": {
                    "path": "development_manager/core/tool.py",
                }
            },
        ))

        assert result.success is True
        assert result.output["tool"] == "python_syntax_check"
        assert result.output["output"]["valid"] is True
    finally:
        await agent.stop()