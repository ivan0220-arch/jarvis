import asyncio
import sys

import pytest

from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerJob,
    LinuxWorkerOperation,
    LinuxWorkerJobState,
)
from development_manager.execution.linux_worker_queue import (
    LinuxWorkerQueueStore,
    LinuxWorkerQueueState,
)
from development_manager.execution.linux_worker_queue_runner import (
    LinuxWorkerQueueRunner,
)
from development_manager.execution.linux_worker_loop import (
    LinuxWorkerLoop,
    LinuxWorkerLoopState,
)
from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
)


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows and WSL required",
)
async def test_real_automatic_linux_worker(tmp_path):
    store = LinuxWorkerQueueStore(
        tmp_path / "queue.sqlite3", create=True
    )

    runner = LinuxWorkerQueueRunner(
        store,
        RuntimeInstanceLock(tmp_path / "worker.lock"),
    )

    loop = LinuxWorkerLoop(runner, poll_interval=0.1)

    def submit(source):
        job = LinuxWorkerJob(
            LinuxWorkerOperation.SYNTAX_CHECK,
            source,
        )

        store.enqueue(job)
        return job

    first = submit(b"value = 42")
    store.claim_next()

    task = asyncio.create_task(loop.run())

    async def wait_finished(job):
        async with asyncio.timeout(90):
            while True:
                result = store.get(job.job_id)

                if result.state == LinuxWorkerQueueState.FINISHED:
                    return result

                assert not task.done(), loop.snapshot()

                await asyncio.sleep(0.1)

    try:
        result = await wait_finished(first)

        assert result.attempts == 2
        assert result.result.state == LinuxWorkerJobState.PASSED

        print("AUTOMATIC RECOVERY OK")

        health = runner.health_snapshot()

        assert health.ready
        assert health.checked_at is not None
        assert health.last_success_at is not None

        from development_manager.execution.sandbox_policy import SandboxPolicy

        policy = SandboxPolicy()

        assert health.report.memory_bytes == policy.memory_mb * 1024 * 1024
        assert health.report.pids_limit == policy.pids
        assert health.report.cpu_limit == policy.cpus

        print("PYTHON:", health.report.python_version)
        print("CPU LIMIT:", health.report.cpu_limit)
        print("RAM LIMIT MB:", health.report.memory_bytes // 1048576)
        print("PID LIMIT:", health.report.pids_limit)
        print("HEALTH STATE:", health.state.value)

        print("REAL WORKER TELEMETRY OK")


        second = submit(b"def broken(:\n    pass\n")
        result = await wait_finished(second)

        assert result.result.state == LinuxWorkerJobState.FAILED

        print("SYNTAX FAILURE DETECTED")

        third = submit(b"raise RuntimeError('MUST NEVER EXECUTE')")
        result = await wait_finished(third)

        assert result.result.state == LinuxWorkerJobState.PASSED

        print("SOURCE NOT EXECUTED")
        print("DYNAMIC QUEUE PROCESSING OK")

    finally:
        loop.request_stop()
        status = await asyncio.wait_for(task, 90)

    assert status.state == LinuxWorkerLoopState.STOPPED
    assert status.recovered == 1
    assert status.finished == 3
    assert store.current() is None

    summary = store.summary()

    assert summary.total == 3
    assert summary.finished == 3
    assert summary.passed == 2
    assert summary.failed == 1
    assert summary.running == 0
    assert summary.queued == 0

    print("REAL QUEUE COUNTERS OK")
    print("CLEAN SHUTDOWN OK")
    print("AUTONOMOUS LINUX WORKER OK")
