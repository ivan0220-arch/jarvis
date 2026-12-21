import asyncio

import pytest

from development_manager.agents.agent_registry import AgentRegistry
from development_manager.agents.base_agent import BaseAgent, AgentTask
from development_manager.core.exceptions import AgentError, ComponentError
from development_manager.core.orchestrator_component import OrchestratorComponent


class LifecycleAgent(BaseAgent):
    def __init__(self, name, fail_at=None):
        super().__init__(
            name=name,
            description="Lifecycle test",
            instructions="Test lifecycle",
        )
        self.fail_at = fail_at

    async def on_initialize(self):
        if self.fail_at == "initialize":
            raise RuntimeError("Initialization failed")

    async def on_start(self):
        if self.fail_at == "start":
            raise RuntimeError("Startup failed")

    async def on_stop(self):
        if self.fail_at == "stop":
            raise RuntimeError("Shutdown failed")

    async def process_task(self, task):
        return {"task_id": task.task_id}


def make_component(*agents):
    registry = AgentRegistry()

    for agent in agents:
        registry.register(agent)

    return OrchestratorComponent(registry)


@pytest.mark.parametrize("operation", ["initialize", "start"])
async def test_orchestrator_rolls_back_partial_failure(operation):
    first = LifecycleAgent("First")
    broken = LifecycleAgent("Broken", fail_at=operation)
    last = LifecycleAgent("Last")

    component = make_component(first, broken, last)

    if operation == "start":
        await component.initialize()

    with pytest.raises(ComponentError):
        await getattr(component, operation)()

    assert component.state.value == "failed"
    assert first.state.value == "stopped"
    assert broken.state.value == "failed"

    expected = "created" if operation == "initialize" else "stopped"
    assert last.state.value == expected


async def test_orchestrator_reports_shutdown_failure():
    first = LifecycleAgent("First")
    broken = LifecycleAgent("Broken", fail_at="stop")
    last = LifecycleAgent("Last")

    component = make_component(first, broken, last)

    await component.initialize()
    await component.start()

    with pytest.raises(ComponentError):
        await component.stop()

    assert first.state.value == "stopped"
    assert last.state.value == "stopped"
    assert broken.state.value == "failed"
    assert component.state.value == "failed"


async def test_orchestrator_rejects_new_tasks_during_shutdown():
    entered = asyncio.Event()
    release = asyncio.Event()

    class BlockingAgent(LifecycleAgent):
        async def process_task(self, task):
            entered.set()
            await release.wait()
            return {"completed": True}

    available = LifecycleAgent("Available")
    blocking = BlockingAgent("Blocking")

    component = make_component(available, blocking)

    await component.initialize()
    await component.start()

    running = asyncio.create_task(
        component.orchestrator.execute_task(
            "Blocking",
            AgentTask(task_id="ACTIVE", description="active task"),
        )
    )

    await asyncio.wait_for(entered.wait(), timeout=2)

    stopping = asyncio.create_task(component.stop())

    await asyncio.sleep(0)

    try:
        assert component.state.value == "stopping"

        with pytest.raises(AgentError):
            await component.orchestrator.execute_task(
                "Available",
                AgentTask(task_id="NEW", description="new task"),
            )

    finally:
        release.set()
        result, _ = await asyncio.gather(running, stopping)

    assert result.success is True
    assert component.state.value == "stopped"


@pytest.mark.parametrize("operation", ["initialize", "start"])
async def test_application_reports_agent_startup_failure(operation, monkeypatch):
    from unittest.mock import AsyncMock
    from development_manager.core.application import Application
    from development_manager.core.event_types import EventType

    healthy = LifecycleAgent("Healthy")
    broken = LifecycleAgent("Broken", fail_at=operation)

    component = make_component(healthy, broken)

    app = Application()
    app.registry.register(component)

    publish = AsyncMock(wraps=app._publish_lifecycle_event)
    monkeypatch.setattr(app, "_publish_lifecycle_event", publish)

    with pytest.raises(ComponentError):
        await app.start()

    assert app.running is False
    assert component.state.value == "failed"
    assert healthy.state.value == "stopped"

    assert any(
        call.args[0] == EventType.APPLICATION_ERROR
        and call.args[1]["operation"] == operation
        for call in publish.await_args_list
    )


async def test_application_reports_agent_shutdown_failure(monkeypatch):
    from unittest.mock import AsyncMock
    from development_manager.core.application import Application
    from development_manager.core.event_types import EventType

    healthy = LifecycleAgent("Healthy")
    broken = LifecycleAgent("Broken", fail_at="stop")

    component = make_component(healthy, broken)

    app = Application()
    app.registry.register(component)

    publish = AsyncMock(wraps=app._publish_lifecycle_event)
    monkeypatch.setattr(app, "_publish_lifecycle_event", publish)

    await app.start()

    with pytest.raises(ComponentError):
        await app.stop()

    assert component.state.value == "failed"
    assert healthy.state.value == "stopped"

    assert any(
        call.args[0] == EventType.APPLICATION_ERROR
        and call.args[1]["operation"] == "stop"
        for call in publish.await_args_list
    )

    assert not any(
        call.args[0] == EventType.APPLICATION_STOPPED
        for call in publish.await_args_list
    )
