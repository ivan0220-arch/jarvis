import asyncio

import pytest

from development_manager.intelligence.model_adapter import ModelAdapter
from development_manager.intelligence.model_catalog import (
    ModelCatalog, ModelSpec,
    ModelCapability as Capability,
    ModelExecutionMode as Mode,
)
from development_manager.intelligence.model_selection import ModelSelection
from development_manager.intelligence.model_runtime import (
    ModelRuntimeManager, ModelRuntimeBackend,
    ModelRuntimeError, ModelRuntimeState as State,
)
from development_manager.intelligence.model_switcher import (
    ModelSwitcher, ModelSwitchError,
)


class MockAdapter(ModelAdapter):
    def __init__(self, model):
        self.model = model

    async def complete(self, prompt, system=""):
        pytest.fail("Unexpected model execution")


class MockBackend(ModelRuntimeBackend):
    def __init__(self):
        self.calls = []
        self.allocated = set()
        self.fail_load = set()
        self.fail_unload = set()
        self.block_model = None
        self.entered = asyncio.Event()

    async def load(self, spec, gpu_index):
        mid = spec.model_id
        self.calls.append(("load", mid, gpu_index))
        self.allocated.add(mid)
        await asyncio.sleep(0)

        if mid == self.block_model:
            self.entered.set()
            await asyncio.Event().wait()

        if mid in self.fail_load:
            raise RuntimeError("Loading failed")

        return MockAdapter(spec.model)

    async def unload(self, spec, gpu_index):
        mid = spec.model_id
        self.calls.append(("unload", mid, gpu_index))

        if mid in self.fail_unload:
            raise RuntimeError("Unloading failed")

        self.allocated.discard(mid)


@pytest.fixture
def env():
    catalog = ModelCatalog()
    selections = []

    for name in ("model-a", "model-b"):
        spec = ModelSpec(
            provider="local",
            model=name,
            mode=Mode.LOCAL,
            capabilities=frozenset({Capability.CODE}),
            ram_mb=1024,
            vram_mb=4096,
        )
        catalog.register(spec)
        selections.append(ModelSelection(spec, 0))

    backend = MockBackend()
    runtime = ModelRuntimeManager(catalog, backend)
    switcher = ModelSwitcher(runtime)

    return switcher, runtime, backend, *selections


async def test_first_activation(env):
    switcher, _, _, a, _ = env

    result = await switcher.switch(a)

    assert result.state == State.LOADED
    assert switcher.active_model_id == a.model_id


async def test_switch_order(env):
    switcher, runtime, backend, a, b = env

    await switcher.switch(a)
    await switcher.switch(b)

    assert backend.calls == [
        ("load", a.model_id, 0),
        ("unload", a.model_id, 0),
        ("load", b.model_id, 0),
    ]

    assert switcher.active_model_id == b.model_id
    assert runtime.get_status(a.model_id).state == State.UNLOADED
    assert backend.allocated == {b.model_id}


async def test_duplicate_switch(env):
    switcher, _, backend, a, _ = env

    await switcher.switch(a)
    await switcher.switch(a)

    assert len(backend.calls) == 1


async def test_active_task_blocks_switch(env):
    switcher, _, _, a, b = env

    await switcher.switch(a)

    async with switcher.acquire() as adapter:
        assert adapter.model == a.spec.model

        with pytest.raises(ModelSwitchError):
            await switcher.switch(b)

    assert switcher.active_model_id == a.model_id

    await switcher.switch(b)

    assert switcher.active_model_id == b.model_id


async def test_acquire_without_active_model(env):
    switcher, _, _, _, _ = env

    with pytest.raises(ModelSwitchError):
        async with switcher.acquire():
            pytest.fail("Unexpected model access")


async def test_failed_switch_restores_previous(env):
    switcher, _, backend, a, b = env

    await switcher.switch(a)
    backend.fail_load.add(b.model_id)

    with pytest.raises(ModelSwitchError, match="previous model restored"):
        await switcher.switch(b)

    assert switcher.active_model_id == a.model_id
    assert backend.allocated == {a.model_id}


async def test_cleanup_failure_blocks_switch(env):
    switcher, _, backend, a, b = env

    await switcher.switch(a)
    backend.fail_load.add(b.model_id)
    backend.fail_unload.add(b.model_id)

    with pytest.raises(ModelSwitchError):
        await switcher.switch(b)

    assert switcher.active_model_id is None
    assert switcher.cleanup_required == b.model_id

    with pytest.raises(ModelSwitchError):
        await switcher.switch(a)

    backend.fail_unload.clear()
    await switcher.cleanup()
    await switcher.switch(a)

    assert switcher.active_model_id == a.model_id


async def test_rollback_failure(env):
    switcher, _, backend, a, b = env

    await switcher.switch(a)
    backend.fail_load.update({a.model_id, b.model_id})

    with pytest.raises(ModelSwitchError, match="rollback failed"):
        await switcher.switch(b)

    assert switcher.active_model_id is None
    assert switcher.cleanup_required == a.model_id


async def test_previous_unload_failure(env):
    switcher, _, backend, a, b = env

    await switcher.switch(a)
    backend.fail_unload.add(a.model_id)

    with pytest.raises(ModelSwitchError):
        await switcher.switch(b)

    assert switcher.active_model_id is None
    assert switcher.cleanup_required == a.model_id
    assert ("load", b.model_id, 0) not in backend.calls


async def test_invalid_target_preserves_active_model(env):
    switcher, _, backend, a, b = env

    await switcher.switch(a)

    with pytest.raises(ModelRuntimeError):
        await switcher.switch(ModelSelection(b.spec, -1))

    assert switcher.active_model_id == a.model_id
    assert len(backend.calls) == 1


async def test_gpu_relocation(env):
    switcher, runtime, backend, a, _ = env

    await switcher.switch(a)
    await switcher.switch(ModelSelection(a.spec, 1))

    assert runtime.get_status(a.model_id).gpu_index == 1
    assert backend.calls == [
        ("load", a.model_id, 0),
        ("unload", a.model_id, 0),
        ("load", a.model_id, 1),
    ]


async def test_cancelled_switch(env):
    switcher, _, backend, a, b = env

    await switcher.switch(a)
    backend.block_model = b.model_id

    task = asyncio.create_task(switcher.switch(b))

    try:
        await asyncio.wait_for(backend.entered.wait(), 2)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert switcher.active_model_id is None
    assert switcher.cleanup_required == b.model_id

    await switcher.cleanup()
    await switcher.switch(a)

    assert switcher.active_model_id == a.model_id


async def test_concurrent_switches(env):
    switcher, _, backend, a, b = env

    await asyncio.gather(
        switcher.switch(a),
        switcher.switch(b),
    )

    assert switcher.active_model_id == b.model_id
    assert backend.allocated == {b.model_id}


async def test_deactivate(env):
    switcher, runtime, backend, a, _ = env

    await switcher.switch(a)
    await switcher.deactivate()

    assert switcher.active_model_id is None
    assert runtime.get_status(a.model_id).state == State.UNLOADED
    assert not backend.allocated
