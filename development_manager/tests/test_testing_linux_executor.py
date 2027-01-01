import asyncio
import sys

from dataclasses import replace

import pytest

from development_manager.execution.testing_linux_executor import LinuxTestExecutor
from development_manager.execution.testing_schedule_store import (
    TestScheduleStore as Store,
    ScheduleState as State,
)
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot as Snapshot,
)
from development_manager.execution.testing_profiles import TestPlatform as Platform
from development_manager.execution.linux_pytest_suite import LinuxPytestSuite
from development_manager.execution.linux_worker_runtime import LinuxWorkerRuntime
from development_manager.execution.linux_worker_queue import LinuxWorkerQueueStore
from development_manager.execution.runtime_instance_lock import RuntimeInstanceLock
from development_manager.tests.test_testing_source_snapshot import schedule


pytestmark = pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows and WSL required",
)

PATH = "jarvis/tests/test_example.py"
OWNER = object()


def environment(tmp_path, source, node="test_value"):
    plan = schedule(source)

    task = replace(
        plan.tasks[0],
        path=PATH,
        platform=Platform.LINUX,
        node_ids=(PATH + "::" + node,),
    )

    plan = replace(plan, tasks=(task,))
    files = {PATH: source}

    snapshot = Snapshot(files)
    suite = LinuxPytestSuite("a" * 40, files, (PATH,))

    store = Store(
        tmp_path / "schedule.sqlite3",
        plan,
        create=True,
        owner_authorizer=lambda owner: owner is OWNER,
    )

    store.approve(
        snapshot.bind(plan),
        owner_context=OWNER,
        snapshot=snapshot,
    )

    queue = LinuxWorkerQueueStore(
        tmp_path / "worker.sqlite3", create=True
    )

    runtime = LinuxWorkerRuntime(
        queue,
        RuntimeInstanceLock(tmp_path / "worker.lock"),
        poll_interval=0.1,
        pytest_suite=suite,
    )

    executor = LinuxTestExecutor(store, snapshot, runtime, suite)

    return executor, store, runtime


async def test_real_linux_success(tmp_path):
    executor, store, runtime = environment(
        tmp_path, b"def test_value():\n    assert True\n"
    )

    await runtime.start()

    try:
        result = await executor.run_next()

        assert result.state == State.PASSED
        assert store.snapshot()[0] == result

        print("REAL SCHEDULED LINUX PYTEST OK")

    finally:
        await runtime.stop()


async def test_real_linux_failure(tmp_path):
    executor, store, runtime = environment(
        tmp_path, b"def test_value():\n    assert False\n"
    )

    await runtime.start()

    try:
        result = await executor.run_next()

        assert result.state == State.FAILED

        print("LINUX FUNCTIONAL FAILURE DETECTED")

    finally:
        await runtime.stop()


async def test_resume_observation(tmp_path):
    executor, store, runtime = environment(
        tmp_path,
        b"import time\n"
        b"def test_value():\n    time.sleep(2)\n",
    )

    await runtime.start()

    try:
        with pytest.raises(TimeoutError):
            await executor.run_next(wait_seconds=0.01)

        pending = store.snapshot()[0]
        assert pending.state == State.RUNNING

        result = await executor.run_next()

        assert result.state == State.PASSED
        assert result.attempt_id == pending.attempt_id

        print("LINUX OBSERVATION RESUMED")
        print("NO DUPLICATE JOB OK")

    finally:
        await runtime.stop()
