import asyncio

import pytest

from development_manager.execution.sandbox_process_runner import (
    SandboxProcessRunner,
    SandboxExecutionError,
)
from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerJob,
    LinuxWorkerOperation,
    LinuxWorkerJobState,
    LinuxWorkerResult,
)
from development_manager.execution.linux_worker_service import (
    LinuxWorkerService,
)
from development_manager.execution.linux_worker_queue import (
    LinuxWorkerQueueStore,
    LinuxWorkerQueueState,
    LinuxWorkerQueueError,
)
from development_manager.execution.linux_worker_queue_runner import (
    LinuxWorkerQueueRunner,
)
from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
)
from development_manager.execution.podman_sandbox_command import (
    PodmanSandboxCommand,
)


class Input:
    def write(self, payload):
        pass

    async def drain(self):
        pass

    def close(self):
        pass


class Process:
    def __init__(self, exit_code=0, delay=0):
        self.returncode = None
        self.exit_code = exit_code
        self.delay = delay
        self.stdin = Input()
        self.stdout = asyncio.StreamReader()
        self.stdout.feed_data(b"OK")
        self.stdout.feed_eof()

    async def wait(self):
        if self.delay:
            await asyncio.sleep(self.delay)

        self.returncode = self.exit_code
        return self.returncode

    def kill(self):
        self.returncode = -1


@pytest.fixture
def runner_env(monkeypatch):
    def setup(*, exit_code=0, cleanup_code=0, delay=0):
        events = []

        async def execute(*args, **kwargs):
            if "run" in args:
                events.append("launch")
                return Process(exit_code, delay)

            events.append("remove")
            return Process(cleanup_code)

        monkeypatch.setattr(
            asyncio, "create_subprocess_exec", execute
        )

        def reserve(name):
            PodmanSandboxCommand.validate_name(name)
            events.append("reserve")

        def cleanup(name):
            PodmanSandboxCommand.validate_name(name)
            events.append("confirmed")

        runner = SandboxProcessRunner(
            on_reserve=reserve,
            on_cleanup=cleanup,
        )

        return runner, events

    return setup


async def test_container_lifecycle(runner_env):
    runner, events = runner_env()

    result = await runner.run("print('OK')")

    assert result.exit_code == 0
    assert events == [
        "reserve", "launch", "remove", "confirmed"
    ]


async def test_cleanup_failure(runner_env):
    runner, events = runner_env(cleanup_code=1)

    with pytest.raises(SandboxExecutionError):
        await runner.run("print('OK')")

    assert events == ["reserve", "launch", "remove"]

    with pytest.raises(SandboxExecutionError):
        await runner.run("print('OK')")

    assert events == ["reserve", "launch", "remove"]


async def test_abnormal_exit(runner_env):
    runner, events = runner_env(exit_code=2)

    result = await runner.run("print('OK')")

    assert result.exit_code == 2
    assert events == [
        "reserve", "launch", "remove", "confirmed"
    ]


async def test_timeout_preserves_reservation(runner_env):
    runner, events = runner_env(delay=10, cleanup_code=1)

    with pytest.raises(TimeoutError):
        await runner.run(
            "print('OK')",
            timeout_seconds=0.1,
        )

    assert events == ["reserve", "launch", "remove"]


async def test_reservation_failure_blocks_launch(monkeypatch):
    async def unexpected(*args, **kwargs):
        pytest.fail("Container must not be launched")

    def fail(name):
        raise RuntimeError("Reservation failed")

    monkeypatch.setattr(
        asyncio, "create_subprocess_exec", unexpected
    )

    runner = SandboxProcessRunner(
        on_reserve=fail,
        on_cleanup=lambda name: None,
    )

    with pytest.raises(RuntimeError):
        await runner.run("print('OK')")


@pytest.fixture
def queued(tmp_path):
    store = LinuxWorkerQueueStore(
        tmp_path / "worker.sqlite3",
        create=True,
    )

    job = LinuxWorkerJob(
        LinuxWorkerOperation.SYNTAX_CHECK,
        b"value = 42",
    )

    store.enqueue(job)

    lock = RuntimeInstanceLock(tmp_path / "worker.lock")

    return store, LinuxWorkerQueueRunner(store, lock), lock


async def test_queue_runner_success(queued, monkeypatch):
    store, runner, lock = queued

    async def execute(self, job):
        name = PodmanSandboxCommand.new_name()

        self._runner._on_reserve(name)

        current = store.current()

        assert current.container_name == name
        assert current.job == job

        self._runner._on_cleanup(name)

        return LinuxWorkerResult(
            job.job_id,
            job.digest,
            LinuxWorkerJobState.PASSED,
        )

    monkeypatch.setattr(
        LinuxWorkerService, "execute", execute
    )

    result = await runner.run_next()

    assert result.state == LinuxWorkerQueueState.FINISHED
    assert result.result.successful
    assert store.current() is None
    assert not lock.acquired


async def test_worker_crash_preserves_queue(queued, monkeypatch):
    store, runner, lock = queued

    async def execute(self, job):
        self._runner._on_reserve(
            PodmanSandboxCommand.new_name()
        )

        raise RuntimeError("Worker interrupted")

    monkeypatch.setattr(
        LinuxWorkerService, "execute", execute
    )

    with pytest.raises(RuntimeError):
        await runner.run_next()

    current = store.current()

    assert current.state == LinuxWorkerQueueState.RUNNING
    assert current.container_name is not None
    assert not lock.acquired

    with pytest.raises(LinuxWorkerQueueError):
        await runner.run_next()


async def test_unverified_cleanup_blocks_finish(queued, monkeypatch):
    store, runner, lock = queued

    async def execute(self, job):
        self._runner._on_reserve(
            PodmanSandboxCommand.new_name()
        )

        return LinuxWorkerResult(
            job.job_id,
            job.digest,
            LinuxWorkerJobState.ERROR,
        )

    monkeypatch.setattr(
        LinuxWorkerService, "execute", execute
    )

    with pytest.raises(LinuxWorkerQueueError):
        await runner.run_next()

    assert store.current().container_name is not None
    assert not lock.acquired
