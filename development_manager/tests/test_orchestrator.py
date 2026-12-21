import pytest
from development_manager.core.application import Application
from development_manager.agents.base_agent import AgentTask
from development_manager.core.exceptions import AgentError
from development_manager.core.orchestrator import Orchestrator


@pytest.mark.asyncio
async def test_get_available_agents(agent_registry):
    orchestrator = Orchestrator(agent_registry)

    names = orchestrator.get_available_agents()

    assert len(names) == 5
    assert "Architect Agent" in names
    assert "Developer Agent" in names


@pytest.mark.asyncio
async def test_execute_task_rejects_stopped_agent(
    agent_registry,
):
    orchestrator = Orchestrator(agent_registry)
    agent = agent_registry.get("Architect Agent")

    task = AgentTask(
        task_id="ORCH-STOP-001",
        description="Test stopped agent",
    )

    with pytest.raises(AgentError, match="Agent is not running"):
        await orchestrator.execute_task(agent.metadata.name, task)


@pytest.mark.asyncio
async def test_execute_task_rejects_unknown_agent(
    agent_registry,
):
    orchestrator = Orchestrator(agent_registry)

    task = AgentTask(
        task_id="ORCH-UNKNOWN-001",
        description="Test unknown agent",
    )

    with pytest.raises(AgentError):
        await orchestrator.execute_task(
            "Unknown Agent",
            task,
        )


@pytest.mark.asyncio
async def test_execute_task_returns_agent_result(
    orchestrator_component,
    agent_registry,
):
    from development_manager.core.application import Application

    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    try:
        task = AgentTask(
            task_id="ORCH-RESULT-001",
            description="Scan project",
            context={"arguments": {"root": "."}},
        )

        result = await orchestrator_component.orchestrator.execute_task(
            "Architect Agent",
            task,
        )

        assert result.success is True
        assert result.task_id == "ORCH-RESULT-001"
        assert result.agent_name == "Architect Agent"
        assert result.started_at is not None
        assert result.completed_at is not None
    finally:
        await app.stop()
@pytest.mark.asyncio
async def test_orchestrator_executes_tasks_concurrently(
    orchestrator_component,
):
    import asyncio

    app = Application()
    app.registry.register(orchestrator_component)
    await app.start()

    try:
        tasks = [
            AgentTask(
                task_id=f"ORCH-PAR-{i:03d}",
                description="Scan project",
                context={"arguments": {"root": "."}},
            )
            for i in range(5)
        ]

        results = await asyncio.gather(
            *(
                orchestrator_component.orchestrator.execute_task(
                    "Architect Agent", task
                )
                for task in tasks
            )
        )

        assert len(results) == 5
        assert all(result.success for result in results)
        assert {
            result.task_id for result in results
        } == {task.task_id for task in tasks}
    finally:
        await app.stop()