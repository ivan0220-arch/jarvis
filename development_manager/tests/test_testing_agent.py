from development_manager.agents.base_agent import AgentTask
from development_manager.agents.testing_agent import TestingAgent


async def test_testing_agent_uses_python_syntax_check(tools):
    agent = TestingAgent(tools=tools)
    await agent.initialize()
    await agent.start()

    try:
        result = await agent.execute(AgentTask(
            task_id="TEST-AGENT-001",
            description="Check syntax",
            context={
                "arguments": {
                    "path": "development_manager/core/tool.py",
                }
            },
        ))

        assert result.success is True
        assert result.output["tool"] == "python_syntax_check"
    finally:
        await agent.stop()