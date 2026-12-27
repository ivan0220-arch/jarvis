import asyncio
import pytest

from development_manager.core.base_component import BaseComponent
from development_manager.core.component_registry import ComponentRegistry
from development_manager.core.contracts import ComponentMetadata, ComponentState
from development_manager.core.exceptions import ComponentError


class ProbeComponent(BaseComponent):
    def __init__(self, name):
        super().__init__(ComponentMetadata(name=name, version="1.0"))
        self.allocated = False
        self.failure = None
        self.block_stage = None
        self.entered = asyncio.Event()

    async def perform(self, stage):
        if self.block_stage == stage:
            self.entered.set()
            await asyncio.Event().wait()

        if self.failure == stage:
            raise RuntimeError(stage)

    async def on_initialize(self):
        self.allocated = True
        await self.perform("initialize")

    async def on_start(self):
        await self.perform("start")

    async def on_stop(self):
        await self.perform("stop")
        self.allocated = False


@pytest.mark.parametrize("stage", ["initialize", "start"])
async def test_failed_component_releases_resources(stage):
    component = ProbeComponent("probe")

    if stage == "start":
        await component.initialize()

    component.failure = stage

    with pytest.raises(ComponentError):
        await getattr(component, stage)()

    assert component.state == ComponentState.FAILED

    component.failure = None
    await component.stop()

    assert component.allocated is False
    assert component.state == ComponentState.STOPPED


async def test_failed_stop_can_be_retried():
    component = ProbeComponent("probe")
    await component.initialize()
    await component.start()

    component.failure = "stop"

    with pytest.raises(ComponentError):
        await component.stop()

    component.failure = None
    await component.stop()

    assert component.allocated is False
    assert component.state == ComponentState.STOPPED


@pytest.mark.parametrize("stage", ["initialize", "start", "stop"])
async def test_cancelled_component_can_be_cleaned(stage):
    component = ProbeComponent("probe")

    if stage != "initialize":
        await component.initialize()

    if stage == "stop":
        await component.start()

    component.block_stage = stage

    task = asyncio.create_task(getattr(component, stage)())

    await asyncio.wait_for(component.entered.wait(), timeout=1)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert component.state == ComponentState.FAILED

    component.block_stage = None
    await component.stop()

    assert component.allocated is False
    assert component.state == ComponentState.STOPPED


def make_registry():
    registry = ComponentRegistry()
    components = [
        ProbeComponent("first"),
        ProbeComponent("second"),
        ProbeComponent("third"),
    ]

    for component in components:
        registry.register(component)

    return registry, components


@pytest.mark.parametrize("stage", ["initialize", "start"])
async def test_registry_rolls_back_partial_failure(stage):
    registry, components = make_registry()

    if stage == "start":
        await registry.initialize_all()

    components[1].failure = stage

    with pytest.raises(ComponentError):
        await getattr(registry, stage + "_all")()

    assert all(not c.allocated for c in components)


@pytest.mark.parametrize("stage", ["initialize", "start"])
async def test_registry_rolls_back_cancelled_startup(stage):
    registry, components = make_registry()

    if stage == "start":
        await registry.initialize_all()

    components[1].block_stage = stage

    task = asyncio.create_task(
        getattr(registry, stage + "_all")()
    )

    await asyncio.wait_for(
        components[1].entered.wait(),
        timeout=1,
    )

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert all(not c.allocated for c in components)


async def test_registry_stop_failure_does_not_skip_other_components():
    registry, components = make_registry()

    await registry.initialize_all()
    await registry.start_all()

    components[1].failure = "stop"

    with pytest.raises(ComponentError):
        await registry.stop_all()

    assert components[0].allocated is False
    assert components[2].allocated is False
    assert components[1].state == ComponentState.FAILED


async def test_application_restart_after_start_failure():
    from development_manager.core.application import Application

    registry, components = make_registry()
    app = Application(registry=registry)

    components[1].failure = "start"

    with pytest.raises(ComponentError):
        await app.start()

    assert not app.running
    assert not app.initialized

    components[1].failure = None

    await app.start()
    try:
        assert app.running
        assert all(c.state == ComponentState.RUNNING for c in components)
    finally:
        await app.stop()


async def test_application_restart_after_cancelled_start():
    from development_manager.core.application import Application

    registry, components = make_registry()
    app = Application(registry=registry)

    components[1].block_stage = "start"
    task = asyncio.create_task(app.start())

    await asyncio.wait_for(components[1].entered.wait(), 1)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert not app.running
    assert not app.initialized

    components[1].block_stage = None

    await app.start()
    try:
        assert app.running
    finally:
        await app.stop()


async def test_application_retries_failed_initialization_cleanup(monkeypatch):
    from development_manager.core.application import Application

    registry, components = make_registry()
    app = Application(registry=registry)

    component = components[1]
    component.failure = "initialize"
    original_stop = component.on_stop

    async def failing_stop():
        raise RuntimeError("cleanup failed")

    monkeypatch.setattr(component, "on_stop", failing_stop)

    with pytest.raises(ComponentError):
        await app.start()

    component.failure = None
    monkeypatch.setattr(component, "on_stop", original_stop)

    await app.stop()

    assert all(not c.allocated for c in components)


async def test_application_retries_failed_shutdown():
    from development_manager.core.application import Application

    registry, components = make_registry()
    app = Application(registry=registry)

    await app.start()
    components[1].failure = "stop"

    with pytest.raises(ComponentError):
        await app.stop()

    assert not app.running
    assert not app.initialized

    components[1].failure = None
    await app.stop()

    assert all(not c.allocated for c in components)


async def test_registry_cancelled_stop_continues_cleanup():
    registry, components = make_registry()

    await registry.initialize_all()
    await registry.start_all()

    components[1].block_stage = "stop"
    task = asyncio.create_task(registry.stop_all())

    await asyncio.wait_for(components[1].entered.wait(), 1)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert not components[0].allocated
    assert not components[2].allocated

    components[1].block_stage = None
    await registry.stop_all()

    assert all(not c.allocated for c in components)


async def test_cancelled_start_event_rolls_back_application(monkeypatch):
    from development_manager.core.application import Application
    from development_manager.core.event_types import EventType

    registry, components = make_registry()
    app = Application(registry=registry)

    entered = asyncio.Event()

    async def publish(event_type, payload=None):
        if event_type == EventType.APPLICATION_STARTED:
            entered.set()
            await asyncio.Event().wait()

    monkeypatch.setattr(app, "_publish_lifecycle_event", publish)

    task = asyncio.create_task(app.start())
    await asyncio.wait_for(entered.wait(), 1)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert not app.running
    assert not app.initialized
    assert all(not c.allocated for c in components)
