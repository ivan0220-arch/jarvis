from development_manager.agents.base_agent import AgentTask
from development_manager.agents.security_agent import SecurityAgent


async def test_security_agent_uses_dependency_graph(tools):
    agent = SecurityAgent(tools=tools)
    await agent.initialize()
    await agent.start()

    try:
        result = await agent.execute(AgentTask(
            task_id="SEC-001",
            description="Impact analysis",
            context={
                "arguments": {
                    "root": ".",
                    "changed": "development_manager/core/tool.py",
                }
            },
        ))

        assert result.success is True
        assert result.output["tool"] == "dependency_graph"
        assert result.output["output"]["affected_count"] > 0
    finally:
        await agent.stop()