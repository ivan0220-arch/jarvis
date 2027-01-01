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
    LinuxWorkerQueueState as State,
    LinuxWorkerQueueError,
)
from development_manager.execution.linux_worker_queue_runner import (
    LinuxWorkerQueueRunner,
)
from development_manager.execution.linux_worker_fence import (
    LinuxWorkerFenceCommand,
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

    job = LinuxWorkerJob(
        LinuxWorkerOperation.SYNTAX_CHECK,
        b"value = 42",
    )

    store.enqueue(job)

    return store, runner, job


async def test_no_pending(env):
    store, runner, job = env

    assert await runner.recover_pending() is None
    assert store.get(job.job_id).state == State.QUEUED


async def test_interrupted_without_container(env):
    store, runner, job = env

    old = store.claim_next()
    result = await runner.recover_pending()

    assert result.state == State.QUEUED
    assert result.attempts == 1
    assert result.attempt_id is None

    new = store.claim_next()

    assert new.attempts == 2
    assert new.attempt_id != old.attempt_id

    with pytest.raises(LinuxWorkerQueueError):
        store.finish(
            job.job_id,
            old.attempt_id,
            LinuxWorkerResult(
                job.job_id,
                job.digest,
                LinuxWorkerJobState.PASSED,
            ),
        )


async def test_verified_cleanup(env, monkeypatch):
    store, runner, job = env
    record = store.claim_next()
    name = PodmanSandboxCommand.new_name()

    store.reserve_container(
        job.job_id, record.attempt_id, name, fenced=True
    )

    calls = []

    async def seal(self, container):
        calls.append(container)
        return True

    monkeypatch.setattr(LinuxWorkerFenceCommand, "seal", seal)

    result = await runner.recover_pending()

    assert calls == [name]
    assert result.state == State.QUEUED
    assert result.container_name is None
    assert result.attempts == 1


@pytest.mark.parametrize("fenced", [True, False])
async def test_unverified_cleanup(env, monkeypatch, fenced):
    store, runner, job = env
    record = store.claim_next()

    store.reserve_container(
        job.job_id,
        record.attempt_id,
        PodmanSandboxCommand.new_name(),
        fenced=fenced,
    )

    before = store.current()

    async def seal(self, container):
        return False

    monkeypatch.setattr(LinuxWorkerFenceCommand, "seal", seal)

    with pytest.raises(LinuxWorkerQueueError):
        await runner.recover_pending()

    assert store.current() == before


async def test_attempt_limit(env):
    store, runner, job = env

    for attempt in range(1, 4):
        record = store.claim_next()
        assert record.attempts == attempt

        result = await runner.recover_pending()

        if attempt < 3:
            assert result.state == State.QUEUED
        else:
            assert result.state == State.FINISHED
            assert result.result.state == LinuxWorkerJobState.ERROR

    assert store.claim_next() is None
    assert store.current() is None


async def test_pending_container_blocks_requeue(env):
    store, runner, job = env
    record = store.claim_next()

    store.reserve_container(
        job.job_id,
        record.attempt_id,
        PodmanSandboxCommand.new_name(),
        fenced=True,
    )

    with pytest.raises(LinuxWorkerQueueError):
        store.requeue_interrupted(
            job.job_id, record.attempt_id
        )


async def test_cancelled_recovery_preserves_state(env, monkeypatch):
    store, runner, job = env
    record = store.claim_next()

    store.reserve_container(
        job.job_id,
        record.attempt_id,
        PodmanSandboxCommand.new_name(),
        fenced=True,
    )

    before = store.current()

    async def cancel(self, container):
        raise asyncio.CancelledError

    monkeypatch.setattr(LinuxWorkerFenceCommand, "seal", cancel)

    with pytest.raises(asyncio.CancelledError):
        await runner.recover_pending()

    assert store.current() == before

    async def seal(self, container):
        return True

    monkeypatch.setattr(LinuxWorkerFenceCommand, "seal", seal)

    result = await runner.recover_pending()

    assert result.state == State.QUEUED
