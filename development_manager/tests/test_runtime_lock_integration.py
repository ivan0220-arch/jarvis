import asyncio

import pytest

from development_manager.execution.managed_process import (
    PythonProcessBackend,
)
from development_manager.execution.restart_policy import (
    RestartPolicy,
)
from development_manager.execution.runtime_supervisor import (
    RuntimeSupervisor,
    RuntimeState,
)
from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
)
from development_manager.execution.runtime_journal import (
    RuntimeJournal,
    RuntimeEventKind as Kind,
)


def setup(tmp_path, program, *, path=None, delay=0.05):
    lock = RuntimeInstanceLock(
        path if path is not None else tmp_path / "runtime.lock"
    )

    journal = RuntimeJournal(
        tmp_path / "runtime.sqlite3"
    )

    supervisor = RuntimeSupervisor(
        PythonProcessBackend(("-c", program), tmp_path),
        RestartPolicy(
            max_consecutive_failures=2,
            initial_delay=delay,
            max_delay=delay,
        ),
        instance_lock=lock,
        journal=journal,
        grace_seconds=1,
    )

    return supervisor, lock, journal


async def wait_state(supervisor, state):
    async with asyncio.timeout(10):
        while supervisor.snapshot().state != state:
            await asyncio.sleep(0.02)


async def test_normal_exit_releases_lock(tmp_path):
    supervisor, lock, _ = setup(tmp_path, "pass")

    result = await supervisor.run()

    assert result.state == RuntimeState.STOPPED
    assert not lock.acquired

    with RuntimeInstanceLock(tmp_path / "runtime.lock"):
        pass


async def test_busy_supervisor(tmp_path):
    supervisor, lock, journal = setup(tmp_path, "pass")

    with RuntimeInstanceLock(tmp_path / "runtime.lock"):
        result = await supervisor.run()

        assert result.state == RuntimeState.BUSY
        assert result.starts == 0
        assert result.pid is None
        assert not lock.acquired

    assert journal.list_recent()[0].kind == Kind.LOCK_BUSY


async def test_manual_stop_releases_lock(tmp_path):
    supervisor, lock, _ = setup(
        tmp_path,
        "import sys; sys.stdin.buffer.readline()",
    )

    task = asyncio.create_task(supervisor.run())

    try:
        await wait_state(supervisor, RuntimeState.RUNNING)
        assert lock.acquired

    finally:
        supervisor.request_stop()
        result = await asyncio.wait_for(task, timeout=10)

    assert result.state == RuntimeState.STOPPED
    assert not lock.acquired


async def test_cancel_releases_lock(tmp_path):
    supervisor, lock, _ = setup(
        tmp_path,
        "import sys; sys.stdin.buffer.readline()",
    )

    task = asyncio.create_task(supervisor.run())

    try:
        await wait_state(supervisor, RuntimeState.RUNNING)

    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=10)

    assert not lock.acquired
    assert supervisor.snapshot().pid is None


async def test_lock_held_during_backoff(tmp_path):
    first, lock, _ = setup(
        tmp_path,
        "raise SystemExit(1)",
        delay=1,
    )

    second, _, _ = setup(tmp_path, "pass")

    task = asyncio.create_task(first.run())

    try:
        await wait_state(first, RuntimeState.BACKOFF)

        assert lock.acquired

        result = await second.run()

        assert result.state == RuntimeState.BUSY
        assert result.starts == 0

    finally:
        first.request_stop()
        await asyncio.wait_for(task, timeout=10)

    assert not lock.acquired


async def test_lock_error_blocks_launch(tmp_path):
    supervisor, lock, journal = setup(
        tmp_path,
        "pass",
        path=tmp_path / "missing" / "runtime.lock",
    )

    result = await supervisor.run()

    assert result.state == RuntimeState.ERROR
    assert result.starts == 0
    assert not lock.acquired
    assert journal.list_recent()[0].kind == Kind.ERROR
