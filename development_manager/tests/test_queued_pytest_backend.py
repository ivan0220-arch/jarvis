import asyncio
import json

import pytest

from development_manager.execution.automatic_testing import AutomaticTestingService
from development_manager.execution.linux_pytest_suite import LinuxPytestSuite
from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerResult,
    LinuxWorkerJobState,
)
from development_manager.execution.linux_worker_runtime import LinuxWorkerRuntime
from development_manager.execution.linux_worker_queue import LinuxWorkerQueueStore
from development_manager.execution.linux_worker_service import LinuxWorkerService
from development_manager.execution.runtime_instance_lock import RuntimeInstanceLock
from development_manager.execution.queued_pytest_backend import QueuedPytestBackend

from development_manager.tests.test_linux_pytest_suite import (
    REVISION, TEST, OTHER_TEST, baseline, request as make_request,
)


@pytest.fixture
def env(tmp_path):
    suite = LinuxPytestSuite(REVISION, baseline(), (TEST,))
    store = LinuxWorkerQueueStore(
        tmp_path / "queue.sqlite3", create=True
    )
    runtime = LinuxWorkerRuntime(
        store,
        RuntimeInstanceLock(tmp_path / "worker.lock"),
        pytest_suite=suite,
        poll_interval=0.05,
    )
    return runtime, QueuedPytestBackend(runtime, suite)


def result(job, failed=False):
    data = {
        "status": "tested",
        "exit_code": int(failed),
        "passed": int(not failed),
        "failed": int(failed),
        "errors": 0,
        "skipped": 0,
    }
    if failed:
        data["diagnostics"] = [{
            "kind": "failure",
            "test_id": "jarvis.tests.test_example.test_value",
        }]
    return LinuxWorkerResult(
        job.job_id, job.digest,
        LinuxWorkerJobState.FAILED if failed else LinuxWorkerJobState.PASSED,
        pytest_report=json.dumps(data).encode(),
    )


@pytest.mark.parametrize("failed", [False, True])
async def test_report(env, monkeypatch, failed):
    runtime, backend = env
    calls = []

    async def execute(self, job):
        calls.append(job.job_id)
        return result(job, failed)

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    service = AutomaticTestingService(backend, timeout_seconds=5)

    try:
        await runtime.start()

        for _ in range(2):
            report = await service._execute(make_request())
            assert report.state.value == ("failed" if failed else "passed")

            if failed:
                assert report.outcome.diagnostics[0].test_id == (
                    "jarvis.tests.test_example.test_value"
                )

        assert len(set(calls)) == 2

    finally:
        await runtime.stop()


def test_suite_mismatch(env):
    runtime, _ = env
    other = LinuxPytestSuite(REVISION, baseline(), (OTHER_TEST,))

    with pytest.raises(ValueError):
        QueuedPytestBackend(runtime, other)


async def test_inactive_worker(env):
    runtime, backend = env

    with pytest.raises(RuntimeError):
        await backend.run_tests(make_request(), timeout_seconds=5)

    assert runtime.snapshot().queue.total == 0


async def test_timeout_preserves_job(env, monkeypatch):
    runtime, backend = env
    release = asyncio.Event()

    async def execute(self, job):
        await release.wait()
        return result(job)

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    try:
        await runtime.start()

        with pytest.raises(TimeoutError):
            await backend.run_tests(
                make_request(), timeout_seconds=0.5
            )

        assert runtime.snapshot().queue.total == 1
        assert runtime.snapshot().queue.finished == 0

    finally:
        release.set()
        await runtime.stop()


@pytest.mark.parametrize("state", [
    LinuxWorkerJobState.ERROR,
    LinuxWorkerJobState.BLOCKED,
    LinuxWorkerJobState.UNAVAILABLE,
    LinuxWorkerJobState.TIMEOUT,
])
async def test_worker_failure(env, monkeypatch, state):
    runtime, backend = env

    async def execute(self, job):
        return LinuxWorkerResult(job.job_id, job.digest, state)

    monkeypatch.setattr(LinuxWorkerService, "execute", execute)

    try:
        await runtime.start()

        service = AutomaticTestingService(backend, timeout_seconds=5)
        report = await service._execute(make_request())

        expected = "timeout" if state is LinuxWorkerJobState.TIMEOUT else "error"

        assert report.state.value == expected
        assert not report.successful

    finally:
        await runtime.stop()
