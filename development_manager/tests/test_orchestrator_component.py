from development_manager.agents.base_agent import AgentTask
from development_manager.core.application import Application


async def test_agents_running_after_app_start(
    orchestrator_component, agent_registry
):
    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    try:
        for agent in agent_registry:
            assert agent.state.value == "running", (
                f"{agent.metadata.name} not running: "
                f"{agent.state.value}"
            )
    finally:
        await app.stop()


async def test_agents_stopped_after_app_stop(
    orchestrator_component, agent_registry
):
    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()
    await app.stop()

    for agent in agent_registry:
        assert agent.state.value == "stopped", (
            f"{agent.metadata.name} not stopped: "
            f"{agent.state.value}"
        )


async def test_orchestrator_executes_task(
    orchestrator_component, agent_registry
):
    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    try:
        task = AgentTask(
            task_id="ORCH-001",
            description="Scan project",
            context={"arguments": {"root": "."}},
        )

        result = await orchestrator_component.orchestrator.execute_task(
            "Architect Agent", task
        )

        assert result.success is True
        assert result.output["tool"] == "project_scan"
        assert len(
            agent_registry.get("Architect Agent").task_history
        ) == 1
    finally:
        await app.stop()