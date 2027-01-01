import sys

from dataclasses import replace

import pytest

from development_manager.execution.testing_hybrid_executor import HybridTestExecutor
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

OWNER = object()


def environment(tmp_path):
    files = {}
    tasks = []

    for name, platform, value in (
        ("windows_first", Platform.WINDOWS, True),
        ("linux_middle", Platform.LINUX, False),
        ("windows_last", Platform.WINDOWS, True),
    ):
        path = f"jarvis/tests/test_{name}.py"
        source = f"def test_value():\n    assert {value}\n".encode()

        files[path] = source

        tasks.append(replace(
            schedule(source).tasks[0],
            path=path,
            platform=platform,
            node_ids=(path + "::test_value",),
        ))

    plan = replace(schedule(), tasks=tuple(tasks))
    snapshot = Snapshot(files)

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

    return store, snapshot, files, tasks


async def test_real_hybrid_execution(tmp_path):
    store, snapshot, files, tasks = environment(tmp_path)

    suite = LinuxPytestSuite(
        "a" * 40, files, (tasks[1].path,)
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

    executor = HybridTestExecutor(
        store, snapshot, runtime=runtime, suite=suite
    )

    await runtime.start()

    try:
        results = await executor.run_all()

        assert tuple(r.state for r in results) == (
            State.PASSED,
            State.FAILED,
            State.PASSED,
        )

        assert queue.summary().finished == 1
        assert await executor.run_next() is None

        print("WINDOWS EXECUTION OK")
        print("UBUNTU FAILURE DETECTED")
        print("SCHEDULE CONTINUED")
        print("REAL HYBRID TEST EXECUTOR OK")

    finally:
        await runtime.stop()


async def test_pending_windows_blocks_restart(tmp_path):
    store, snapshot, _, _ = environment(tmp_path)

    store.claim_next(snapshot=snapshot)

    executor = HybridTestExecutor(store, snapshot)

    with pytest.raises(RuntimeError):
        await executor.run_next()

    assert store.snapshot()[0].state == State.RUNNING

from development_manager.execution.testing_history_store import (
    TestHistoryStore as History,
)
from development_manager.execution.testing_pipeline import TestingPipeline


async def test_real_hybrid_pipeline(tmp_path):
    store, snapshot, files, tasks = environment(tmp_path)

    suite = LinuxPytestSuite(
        "a" * 40, files, (tasks[1].path,)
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

    history = History(
        tmp_path / "history.sqlite3", create=True
    )

    pipeline = TestingPipeline(
        store, snapshot, history,
        runtime=runtime, suite=suite,
    )

    await runtime.start()

    try:
        report = await pipeline.run()

        assert report.counts["passed"] == 2
        assert report.counts["failed"] == 1
        assert report.total_cases == 3
        assert len(history.list_recent()) == 3

        print("HYBRID PIPELINE EXECUTION OK")
        print("CROSS PLATFORM HISTORY OK")

        assert "failed: 1" in pipeline.render()

        repeated = await pipeline.run()

        assert repeated.digest == report.digest
        assert len(history.list_recent()) == 3

        print("HYBRID REPORT VERIFIED")
        print("FULL HYBRID PIPELINE OK")

    finally:
        await runtime.stop()
