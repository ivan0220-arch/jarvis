from development_manager.agents.architect_agent import ArchitectAgent
from development_manager.agents.base_agent import AgentTask


async def test_architect_agent_uses_project_scan(tools):
    agent = ArchitectAgent(tools=tools)
    await agent.initialize()
    await agent.start()

    try:
        result = await agent.execute(AgentTask(
            task_id="ARCH-001",
            description="Scan project",
            context={"arguments": {"root": "."}},
        ))

        assert result.success is True
        assert result.output["tool"] == "project_scan"
        assert result.output["output"]["module_count"] > 0
    finally:
        await agent.stop()