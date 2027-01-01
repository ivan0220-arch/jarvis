import asyncio

import pytest

from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerJob,
    LinuxWorkerOperation,
    LinuxWorkerJobState as JobState,
    LinuxWorkerResult,
)
from development_manager.execution.linux_worker_queue import (
    LinuxWorkerQueueStore,
    LinuxWorkerQueueState as QueueState,
)
from development_manager.execution.linux_worker_queue_runner import (
    LinuxWorkerQueueRunner,
)
from development_manager.execution.linux_worker_loop import (
    LinuxWorkerLoop,
    LinuxWorkerLoopState as State,
)
from development_manager.execution.linux_worker_service import (
    LinuxWorkerService,
)
from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
)
from development_manager.execution.podman_sandbox_command import (
    PodmanSandboxCommand,
)


@pytest.fixture
def env(tmp_path):
    store = LinuxWorkerQueueStore(
        tmp_path / "queue.sqlite3", create=True
    )

    runner = LinuxWorkerQueueRunner(
        store,
        RuntimeInstanceLock(tmp_path / "worker.lock"),
    )

    loop = LinuxWorkerLoop(runner, poll_interval=0.05)

    return store, runner, loop


def submit(store):
    job = LinuxWorkerJob(
        LinuxWorkerOperation.SYNTAX_CHECK,
        b"value = 42",
    )

    store.enqueue(job)
    return job


def outcome(job, state):
    return LinuxWorkerResult(job.job_id, job.digest, state)


async def test_idle_stop(env):
    store, runner, loop = env

    task = asyncio.create_task(loop.run())
    await asyncio.sleep(0)

    assert loop.snapshot().state == State.RUNNING

    loop.request_stop()

    result = await asyncio.wait_for(task, 5)

    assert result.state == State.STOPPED
    assert result.finished == 0


async def test_stop_before_start(env):
    store, runner, loop = env
    job = submit(store)

    loop.request_stop()
    result = await loop.run()

    assert result.state == State.STOPPED
    assert store.get(job.job_id).state == QueueState.QUEUED

    with pytest.raises(RuntimeError):
        await loop.run()


async def test_fifo_processing(env, monkeypatch):
    store, runner, loop = env
    first = submit(store)
    second = submit(store)

    calls = []

    async def execute(self, job):
        calls.append(job.job_id)

        if job == first:
            return outcome(job, JobState.FAILED)

        loop.request_stop()
        return outcome(job, JobState.PASSED)

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    result = await asyncio.wait_for(loop.run(), 5)

    assert calls == [first.job_id, second.job_id]
    assert result.finished == 2
    assert result.state == State.STOPPED
    assert result.last_result == JobState.PASSED


async def test_automatic_recovery(env, monkeypatch):
    store, runner, loop = env
    job = submit(store)

    store.claim_next()

    async def execute(self, job):
        loop.request_stop()
        return outcome(job, JobState.PASSED)

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    result = await asyncio.wait_for(loop.run(), 5)

    assert result.recovered == 1
    assert result.finished == 1
    assert store.get(job.job_id).attempts == 2


async def test_unprotected_pending_blocks_loop(env):
    store, runner, loop = env
    job = submit(store)
    record = store.claim_next()

    store.reserve_container(
        job.job_id,
        record.attempt_id,
        PodmanSandboxCommand.new_name(),
    )

    before = store.current()
    result = await loop.run()

    assert result.state == State.BLOCKED
    assert store.current() == before


@pytest.mark.parametrize("failure", [
    JobState.BLOCKED,
    JobState.UNAVAILABLE,
    JobState.TIMEOUT,
    JobState.ERROR,
])
async def test_infrastructure_failure(env, monkeypatch, failure):
    store, runner, loop = env

    first = submit(store)
    second = submit(store)

    async def execute(self, job):
        return outcome(job, failure)

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    result = await loop.run()

    assert result.state == State.BLOCKED
    assert result.finished == 1
    assert result.last_result == failure
    assert store.get(first.job_id).state == QueueState.FINISHED
    assert store.get(second.job_id).state == QueueState.QUEUED


async def test_cancelled_execution(env, monkeypatch):
    store, runner, loop = env
    job = submit(store)

    entered = asyncio.Event()
    waiting = asyncio.Event()

    async def execute(self, job):
        entered.set()
        await waiting.wait()

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    task = asyncio.create_task(loop.run())

    await asyncio.wait_for(entered.wait(), 5)

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert loop.snapshot().state == State.INTERRUPTED
    assert store.get(job.job_id).state == QueueState.RUNNING

    result = await runner.recover_pending()

    assert result.state == QueueState.QUEUED


async def test_unexpected_error(env, monkeypatch):
    store, runner, loop = env
    job = submit(store)

    async def execute(self, job):
        raise RuntimeError("Simulated failure")

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    result = await loop.run()

    assert result.state == State.ERROR
    assert result.error == "RuntimeError"
    assert store.get(job.job_id).state == QueueState.RUNNING


async def test_exhausted_attempts(env, monkeypatch):
    store, runner, loop = env

    first = submit(store)

    for _ in range(2):
        record = store.claim_next()
        store.requeue_interrupted(
            first.job_id, record.attempt_id
        )

    store.claim_next()

    second = submit(store)

    async def execute(self, job):
        assert job == second
        loop.request_stop()
        return outcome(job, JobState.PASSED)

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    result = await asyncio.wait_for(loop.run(), 5)

    assert result.recovered == 1
    assert result.finished == 2
    assert store.get(first.job_id).result.state == JobState.ERROR


@pytest.mark.parametrize("interval", [
    True, 0, 31, float("nan"), "1", float("inf"),
])
def test_invalid_interval(env, interval):
    store, runner, loop = env

    with pytest.raises(ValueError):
        LinuxWorkerLoop(runner, poll_interval=interval)
