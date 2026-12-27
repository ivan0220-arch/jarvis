import asyncio

import pytest

from development_manager.intelligence.model_adapter import LocalEchoAdapter
from development_manager.intelligence.model_catalog import (
    ModelCatalog, ModelSpec,
    ModelCapability as Capability,
    ModelExecutionMode as Mode,
)
from development_manager.intelligence.model_selection import ModelSelection
from development_manager.intelligence.model_runtime import (
    ModelRuntimeManager,
    ModelRuntimeBackend,
    ModelRuntimeError,
    ModelRuntimeState as State,
)


class MockBackend(ModelRuntimeBackend):
    def __init__(self):
        self.loads = []
        self.unloads = []
        self.load_error = None
        self.unload_error = None
        self.adapter = LocalEchoAdapter()
        self.load_entered = asyncio.Event()
        self.load_wait = None

    async def load(self, spec, gpu_index):
        self.loads.append((spec.model_id, gpu_index))
        self.load_entered.set()
        await asyncio.sleep(0)

        if self.load_wait is not None:
            await self.load_wait.wait()

        if self.load_error:
            raise self.load_error

        return self.adapter

    async def unload(self, spec, gpu_index):
        self.unloads.append((spec.model_id, gpu_index))
        if self.unload_error:
            raise self.unload_error


@pytest.fixture
def env():
    catalog = ModelCatalog()
    spec = ModelSpec(
        provider="local",
        model="local-echo-v1",
        mode=Mode.LOCAL,
        capabilities=frozenset({Capability.CODE}),
        ram_mb=128,
    )
    catalog.register(spec)
    backend = MockBackend()
    manager = ModelRuntimeManager(catalog, backend)
    return catalog, manager, backend, ModelSelection(spec)


async def test_initial_state(env):
    _, manager, _, selection = env
    assert manager.get_status(selection.model_id).state == State.UNLOADED


async def test_load_unload(env):
    _, manager, backend, selection = env

    status = await manager.load(selection)
    assert status.state == State.LOADED
    assert len(backend.loads) == 1

    status = await manager.unload(selection.model_id)
    assert status.state == State.UNLOADED
    assert len(backend.unloads) == 1


async def test_duplicate_load(env):
    _, manager, backend, selection = env
    await manager.load(selection)
    await manager.load(selection)
    assert len(backend.loads) == 1


async def test_duplicate_unload(env):
    _, manager, backend, selection = env
    await manager.load(selection)
    await manager.unload(selection.model_id)
    await manager.unload(selection.model_id)
    assert len(backend.unloads) == 1


async def test_acquire_unloaded(env):
    _, manager, _, selection = env

    with pytest.raises(ModelRuntimeError):
        async with manager.acquire(selection.model_id):
            pytest.fail("Unloaded model acquired")


async def test_unload_blocked_during_execution(env):
    _, manager, backend, selection = env
    mid = selection.model_id
    await manager.load(selection)

    async with manager.acquire(mid) as adapter:
        assert adapter is backend.adapter
        assert manager.active_leases(mid) == 1

        with pytest.raises(ModelRuntimeError):
            await manager.unload(mid)

    assert manager.active_leases(mid) == 0
    assert (await manager.unload(mid)).state == State.UNLOADED


async def test_multiple_leases(env):
    _, manager, _, selection = env
    mid = selection.model_id
    await manager.load(selection)

    async with manager.acquire(mid):
        async with manager.acquire(mid):
            assert manager.active_leases(mid) == 2

        assert manager.active_leases(mid) == 1

    assert manager.active_leases(mid) == 0


async def test_lease_released_after_exception(env):
    _, manager, _, selection = env
    mid = selection.model_id
    await manager.load(selection)

    with pytest.raises(RuntimeError):
        async with manager.acquire(mid):
            raise RuntimeError("Task failed")

    assert manager.active_leases(mid) == 0


async def test_loading_failure_and_recovery(env):
    _, manager, backend, selection = env
    mid = selection.model_id
    backend.load_error = RuntimeError("Load failed")

    with pytest.raises(ModelRuntimeError):
        await manager.load(selection)

    assert manager.get_status(mid).state == State.FAILED

    with pytest.raises(ModelRuntimeError):
        await manager.load(selection)

    assert len(backend.loads) == 1

    await manager.unload(mid)
    backend.load_error = None

    assert (await manager.load(selection)).state == State.LOADED


async def test_unloading_failure_and_recovery(env):
    _, manager, backend, selection = env
    mid = selection.model_id
    await manager.load(selection)
    backend.unload_error = RuntimeError("Unload failed")

    with pytest.raises(ModelRuntimeError):
        await manager.unload(mid)

    assert manager.get_status(mid).state == State.FAILED

    backend.unload_error = None

    assert (await manager.unload(mid)).state == State.UNLOADED


async def test_concurrent_loading(env):
    _, manager, backend, selection = env

    results = await asyncio.gather(
        manager.load(selection),
        manager.load(selection),
    )

    assert all(item.state == State.LOADED for item in results)
    assert len(backend.loads) == 1


async def test_loading_cancelled(env):
    _, manager, backend, selection = env
    mid = selection.model_id
    backend.load_wait = asyncio.Event()

    task = asyncio.create_task(manager.load(selection))

    try:
        await asyncio.wait_for(backend.load_entered.wait(), 2)
        assert manager.get_status(mid).state == State.LOADING
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert manager.get_status(mid).state == State.FAILED
    assert (await manager.unload(mid)).state == State.UNLOADED


async def test_invalid_backend_adapter(env):
    _, manager, backend, selection = env
    backend.adapter = object()

    with pytest.raises(ModelRuntimeError):
        await manager.load(selection)

    assert manager.get_status(selection.model_id).state == State.FAILED


async def test_invalid_cpu_placement(env):
    _, manager, backend, selection = env

    with pytest.raises(ModelRuntimeError):
        await manager.load(ModelSelection(selection.spec, 0))

    assert not backend.loads


@pytest.mark.parametrize("mode,enabled", [
    (Mode.CLOUD, True),
    (Mode.REMOTE, True),
    (Mode.LOCAL, False),
])
async def test_invalid_model(env, mode, enabled):
    catalog, manager, backend, _ = env

    spec = ModelSpec(
        provider="other",
        model="local-echo-v1",
        mode=mode,
        capabilities=frozenset({Capability.CODE}),
        enabled=enabled,
        ram_mb=128,
    )
    catalog.register(spec)

    with pytest.raises(ModelRuntimeError):
        await manager.load(ModelSelection(spec))

    assert not backend.loads


async def test_gpu_placement_conflict(env):
    catalog, manager, backend, _ = env

    spec = ModelSpec(
        provider="gpu",
        model="local-echo-v1",
        mode=Mode.LOCAL,
        capabilities=frozenset({Capability.CODE}),
        ram_mb=1024,
        vram_mb=4096,
    )
    catalog.register(spec)

    await manager.load(ModelSelection(spec, 0))

    with pytest.raises(ModelRuntimeError):
        await manager.load(ModelSelection(spec, 1))

    assert backend.loads == [(spec.model_id, 0)]
