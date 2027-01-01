import asyncio
import math

from development_manager.execution.automatic_testing import (
    AutomaticTestingService,
    SandboxTestBackend,
)
from development_manager.execution.linux_pytest_suite import LinuxPytestSuite
from development_manager.execution.linux_worker_runtime import LinuxWorkerRuntime
from development_manager.execution.linux_worker_loop import LinuxWorkerLoopState
from development_manager.execution.linux_worker_queue import LinuxWorkerQueueState
from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerJob,
    LinuxWorkerOperation,
    LinuxWorkerJobState,
)


class QueuedPytestBackend(SandboxTestBackend):
    def __init__(self, runtime, suite, *, poll_interval=0.1):
        if type(runtime) is not LinuxWorkerRuntime:
            raise TypeError("Invalid worker runtime")

        if type(suite) is not LinuxPytestSuite:
            raise TypeError("Invalid pytest suite")

        if runtime.pytest_suite_digest != suite.digest:
            raise ValueError("Runtime suite mismatch")

        if (
            type(poll_interval) not in (int, float)
            or not 0.02 <= poll_interval <= 2
        ):
            raise ValueError("Invalid poll interval")

        self._runtime = runtime
        self._suite = suite
        self._poll = poll_interval

    def _available(self):
        status = self._runtime.snapshot()

        return status.active and status.loop.state in (
            LinuxWorkerLoopState.IDLE,
            LinuxWorkerLoopState.RUNNING,
        )

    async def run_tests(self, request, *, timeout_seconds):
        if (
            type(timeout_seconds) not in (int, float)
            or not 0.01 <= timeout_seconds <= 900
        ):
            raise ValueError("Invalid timeout")

        if not self._available():
            raise RuntimeError("Worker unavailable")

        clock = asyncio.get_running_loop().time
        deadline = clock() + timeout_seconds

        job = LinuxWorkerJob(
            LinuxWorkerOperation.PYTEST,
            self._suite.encode(request),
            timeout_seconds=min(600, math.ceil(timeout_seconds)),
        )

        if clock() >= deadline:
            raise TimeoutError

        self._runtime.submit(job)

        async with asyncio.timeout_at(deadline):
            while True:
                if clock() >= deadline:
                    raise TimeoutError

                record = self._runtime.get_job(job.job_id)

                if record is None or record.job != job:
                    raise RuntimeError("Job identity mismatch")

                if record.state is LinuxWorkerQueueState.FINISHED:
                    outcome = self._outcome(record.result)

                    if clock() >= deadline:
                        raise TimeoutError

                    return outcome

                if not self._available():
                    raise RuntimeError("Worker stopped")

                await asyncio.sleep(self._poll)

    def _outcome(self, result):
        if result.state is LinuxWorkerJobState.TIMEOUT:
            raise TimeoutError

        if result.state not in (
            LinuxWorkerJobState.PASSED,
            LinuxWorkerJobState.FAILED,
        ):
            raise RuntimeError("Worker execution unsuccessful")

        outcome = self._suite.parse_report(result.pytest_report)

        if AutomaticTestingService._classify(outcome).value != result.state.value:
            raise RuntimeError("Test result mismatch")

        return outcome
