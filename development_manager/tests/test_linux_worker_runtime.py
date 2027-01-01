import asyncio

import pytest

from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerJob,
    LinuxWorkerOperation,
    LinuxWorkerJobState,
    LinuxWorkerResult,
)
from development_manager.execution.linux_worker_queue import (
    LinuxWorkerQueueStore,
    LinuxWorkerQueueState,
)
from development_manager.execution.linux_worker_runtime import (
    LinuxWorkerRuntime,
)
from development_manager.execution.linux_worker_loop import (
    LinuxWorkerLoopState as State,
)
from development_manager.execution.linux_worker_service import (
    LinuxWorkerService,
)
from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
)


@pytest.fixture
def env(tmp_path):
    store = LinuxWorkerQueueStore(
        tmp_path / "queue.sqlite3", create=True
    )

    runtime = LinuxWorkerRuntime(
        store,
        RuntimeInstanceLock(tmp_path / "worker.lock"),
        poll_interval=0.05,
    )

    return runtime, store


def submit(runtime):
    job = LinuxWorkerJob(
        LinuxWorkerOperation.SYNTAX_CHECK,
        b"value = 42",
    )

    runtime.submit(job)
    return job


def passed(job):
    return LinuxWorkerResult(
        job.job_id, job.digest, LinuxWorkerJobState.PASSED
    )


async def wait_finished(runtime, job):
    async with asyncio.timeout(5):
        while True:
            result = runtime.get_job(job.job_id)

            if result.state == LinuxWorkerQueueState.FINISHED:
                return result

            await asyncio.sleep(0.02)


def test_offline_submission(env):
    runtime, store = env

    job = submit(runtime)
    status = runtime.snapshot()

    assert not status.active
    assert not status.ready
    assert status.queue.queued == 1
    assert runtime.get_job(job.job_id) is not None


async def test_duplicate_start(env, monkeypatch):
    runtime, store = env
    job = submit(runtime)

    calls = []

    async def execute(self, job):
        calls.append(job.job_id)
        return passed(job)

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    try:
        await runtime.start()
        await runtime.start()
        await wait_finished(runtime, job)

        assert calls == [job.job_id]

    finally:
        result = await runtime.stop()

    assert result.loop.state == State.STOPPED
    assert not result.active


async def test_graceful_stop(env, monkeypatch):
    runtime, store = env

    first = submit(runtime)
    second = submit(runtime)

    entered = asyncio.Event()
    release = asyncio.Event()

    async def execute(self, job):
        entered.set()
        await release.wait()
        return passed(job)

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    await runtime.start()

    try:
        await asyncio.wait_for(entered.wait(), 5)

        stopping = asyncio.create_task(runtime.stop())
        await asyncio.sleep(0)

        assert not stopping.done()
        assert runtime.snapshot().loop.state == State.STOPPING

        release.set()
        result = await asyncio.wait_for(stopping, 5)

        assert result.loop.state == State.STOPPED
        assert result.queue.finished == 1
        assert result.queue.queued == 1

    finally:
        release.set()
        await runtime.stop()


async def test_stop_timeout_preserves_execution(env, monkeypatch):
    runtime, store = env
    job = submit(runtime)

    entered = asyncio.Event()
    release = asyncio.Event()

    async def execute(self, job):
        entered.set()
        await release.wait()
        return passed(job)

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    await runtime.start()

    try:
        await asyncio.wait_for(entered.wait(), 5)

        with pytest.raises(TimeoutError):
            await runtime.stop(timeout_seconds=0.01)

        assert runtime.snapshot().active
        assert runtime.snapshot().queue.running == 1

        with pytest.raises(RuntimeError):
            await runtime.start()

    finally:
        release.set()
        result = await runtime.stop()

    assert result.queue.finished == 1
    assert not result.active


async def test_restart_runtime(env, monkeypatch):
    runtime, store = env

    async def execute(self, job):
        return passed(job)

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    for _ in range(2):
        job = submit(runtime)

        try:
            await runtime.start()
            await wait_finished(runtime, job)
        finally:
            result = await runtime.stop()

        assert result.loop.finished == 1

    assert result.queue.finished == 2


async def test_recover_pending(env, monkeypatch):
    runtime, store = env

    job = submit(runtime)
    store.claim_next()

    async def execute(self, job):
        return passed(job)

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    try:
        await runtime.start()
        record = await wait_finished(runtime, job)
    finally:
        result = await runtime.stop()

    assert record.attempts == 2
    assert result.loop.recovered == 1


async def test_stop_inactive_runtime(env):
    runtime, store = env
    job = submit(runtime)

    result = await runtime.stop()

    assert not result.active
    assert result.queue.queued == 1


@pytest.mark.parametrize("timeout", [
    False, -1, 601, "10",
])
async def test_invalid_stop_timeout(env, timeout):
    runtime, store = env

    with pytest.raises(ValueError):
        await runtime.stop(timeout_seconds=timeout)
