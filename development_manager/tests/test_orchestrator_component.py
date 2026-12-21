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

async def test_agents_stop_continues_after_agent_stop_failure(
    orchestrator_component, agent_registry, monkeypatch
):
    failing_agent = agent_registry.get("Architect Agent")
    original_stop = failing_agent.stop

    async def failing_stop():
        raise RuntimeError("Simulated stop failure")

    monkeypatch.setattr(failing_agent, "stop", failing_stop)

    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    try:
        import pytest
        from development_manager.core.exceptions import ComponentError

        with pytest.raises(ComponentError, match="Failed to stop Orchestrator") as exc_info:
            await orchestrator_component.stop()

        assert "Architect Agent" in str(exc_info.value.__cause__)
        assert orchestrator_component.state.value == "failed"

        assert failing_agent.state.value == "running"

        for agent in agent_registry:
            if agent is not failing_agent:
                assert agent.state.value == "stopped"
    finally:
        monkeypatch.setattr(failing_agent, "stop", original_stop)