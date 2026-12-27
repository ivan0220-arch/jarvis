import asyncio
import pytest

from unittest.mock import AsyncMock

from development_manager.core.contracts import ComponentState
from development_manager.core.exceptions import ComponentError


@pytest.mark.parametrize("stage", ["initialize", "start"])
async def test_failed_agent_is_cleaned(
    orchestrator_component, agent_registry, monkeypatch, stage
):
    comp = orchestrator_component
    agent = list(agent_registry)[1]

    if stage == "start":
        await comp.initialize()

    stop = AsyncMock(wraps=agent.on_stop)

    monkeypatch.setattr(agent, "on_stop", stop)
    monkeypatch.setattr(
        agent,
        "on_" + stage,
        AsyncMock(side_effect=RuntimeError("agent failure")),
    )

    with pytest.raises(ComponentError):
        await getattr(comp, stage)()

    stop.assert_awaited_once()

    assert agent.state == ComponentState.FAILED

    assert all(
        item.state in {ComponentState.CREATED, ComponentState.STOPPED}
        for item in agent_registry
        if item is not agent
    )

    await comp.stop()

    assert agent.state == ComponentState.STOPPED
    stop.assert_awaited_once()


@pytest.mark.parametrize("stage", ["initialize", "start"])
async def test_cancelled_agent_startup_is_rolled_back(
    orchestrator_component, agent_registry, monkeypatch, stage
):
    comp = orchestrator_component
    agent = list(agent_registry)[1]
    entered = asyncio.Event()

    if stage == "start":
        await comp.initialize()

    async def blocked():
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(agent, "on_" + stage, blocked)

    task = asyncio.create_task(getattr(comp, stage)())

    await asyncio.wait_for(entered.wait(), 1)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert all(
        item.state in {ComponentState.CREATED, ComponentState.STOPPED}
        for item in agent_registry
    )


async def test_failed_agent_shutdown_can_be_retried(
    orchestrator_component, agent_registry, monkeypatch
):
    comp = orchestrator_component
    agent = list(agent_registry)[1]

    await comp.initialize()
    await comp.start()

    original_stop = agent.on_stop

    monkeypatch.setattr(
        agent,
        "on_stop",
        AsyncMock(side_effect=RuntimeError("stop failed")),
    )

    with pytest.raises(ComponentError):
        await comp.stop()

    assert agent.state == ComponentState.FAILED

    monkeypatch.setattr(agent, "on_stop", original_stop)
    await comp.stop()

    assert all(
        item.state == ComponentState.STOPPED
        for item in agent_registry
    )


async def test_cancelled_agent_shutdown_continues_cleanup(
    orchestrator_component, agent_registry, monkeypatch
):
    comp = orchestrator_component
    agent = list(agent_registry)[1]
    entered = asyncio.Event()

    await comp.initialize()
    await comp.start()

    original_stop = agent.on_stop

    async def blocked_stop():
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(agent, "on_stop", blocked_stop)

    task = asyncio.create_task(comp.stop())

    await asyncio.wait_for(entered.wait(), 1)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert all(
        item.state == ComponentState.STOPPED
        for item in agent_registry
        if item is not agent
    )

    monkeypatch.setattr(agent, "on_stop", original_stop)
    await comp.stop()

    assert all(
        item.state == ComponentState.STOPPED
        for item in agent_registry
    )
