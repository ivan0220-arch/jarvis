import asyncio
import hashlib
import json
import sys

import pytest

from development_manager.execution.automatic_testing import (
    SandboxTestRequest,
    SandboxTestFile,
)
from development_manager.execution.code_change_proposal import ChangeOperation
from development_manager.execution.linux_pytest_suite import LinuxPytestSuite
from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerJob,
    LinuxWorkerOperation,
    LinuxWorkerJobState,
)
from development_manager.execution.linux_worker_queue import (
    LinuxWorkerQueueStore,
    LinuxWorkerQueueState,
)
from development_manager.execution.linux_worker_runtime import LinuxWorkerRuntime
from development_manager.execution.runtime_instance_lock import RuntimeInstanceLock

REVISION = "a" * 40
PATH = "jarvis/example.py"
TEST = "jarvis/tests/test_example.py"

BASELINE = {
    PATH: b"value = 1\n",
    TEST: b"from jarvis.example import value\n\ndef test_value():\n    assert value == 42\n",
}


def digest(content):
    return hashlib.sha256(content).hexdigest()


def make_job(suite, content):
    request = SandboxTestRequest(
        REVISION,
        "b" * 64,
        "c" * 64,
        (
            SandboxTestFile(
                PATH,
                ChangeOperation.MODIFY,
                digest(BASELINE[PATH]),
                digest(content),
                content,
            ),
        ),
    )

    return LinuxWorkerJob(
        LinuxWorkerOperation.PYTEST,
        suite.encode(request),
        timeout_seconds=60,
    )


async def wait_finished(runtime, job):
    async with asyncio.timeout(150):
        while True:
            record = runtime.get_job(job.job_id)

            if record.state == LinuxWorkerQueueState.FINISHED:
                return record

            assert runtime.snapshot().active, runtime.snapshot()
            await asyncio.sleep(0.1)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows WSL required")
async def test_real_queued_pytest(tmp_path):
    suite = LinuxPytestSuite(REVISION, BASELINE, (TEST,))
    database = tmp_path / "queue.sqlite3"
    store = LinuxWorkerQueueStore(database, create=True)

    runtime = LinuxWorkerRuntime(
        store,
        RuntimeInstanceLock(tmp_path / "worker.lock"),
        pytest_suite=suite,
        poll_interval=0.1,
    )

    first = make_job(suite, b"value = 42\n")
    runtime.submit(first)
    store.claim_next()

    try:
        await runtime.start()
        passed = await wait_finished(runtime, first)
        assert passed.attempts == 2
        assert passed.result.state == LinuxWorkerJobState.PASSED
        assert json.loads(passed.result.pytest_report)["passed"] == 1
        print("INTERRUPTED PYTEST RECOVERED")
        print("REAL PYTEST PASSED")

    finally:
        await runtime.stop()

    second = make_job(suite, b"value = 43\n")
    runtime.submit(second)

    try:
        await runtime.start()
        failed = await wait_finished(runtime, second)
        assert failed.result.state == LinuxWorkerJobState.FAILED
        report = json.loads(failed.result.pytest_report)
        assert report["failed"] == 1
        assert any(
            item["kind"] == "failure"
            for item in report["diagnostics"]
        )
        print("FAILURE DIAGNOSTICS PRESERVED")
        print("RUNTIME RESTART OK")
        print("FUNCTIONAL ERROR DETECTED")

    finally:
        await runtime.stop()

    restored = LinuxWorkerQueueStore(database)
    assert restored.get(first.job_id) == passed
    assert restored.get(second.job_id) == failed
    assert restored.current() is None

    print("PERSISTENT PYTEST RESULTS OK")
    print("FULL QUEUED PYTEST OK")
