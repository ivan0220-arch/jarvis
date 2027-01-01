import asyncio

from development_manager.execution.testing_schedule_store import (
    TestScheduleStore,
    ScheduleState,
)
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot,
)
from development_manager.execution.testing_profiles import TestPlatform
from development_manager.execution.linux_pytest_suite import LinuxPytestSuite
from development_manager.execution.linux_worker_runtime import LinuxWorkerRuntime
from development_manager.execution.linux_worker_loop import LinuxWorkerLoopState
from development_manager.execution.linux_worker_queue import LinuxWorkerQueueState
from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerJob,
    LinuxWorkerOperation,
    LinuxWorkerJobState,
)


class LinuxTestExecutor:

    def __init__(self, store, snapshot, runtime, suite):
        if type(store) is not TestScheduleStore:
            raise TypeError("Invalid schedule store")

        if type(snapshot) is not TestSourceSnapshot:
            raise TypeError("Invalid snapshot")

        if type(runtime) is not LinuxWorkerRuntime:
            raise TypeError("Invalid runtime")

        if type(suite) is not LinuxPytestSuite:
            raise TypeError("Invalid suite")

        if (
            runtime.pytest_suite_digest != suite.digest
            or not suite.matches_snapshot(snapshot)
        ):
            raise ValueError("Approved source mismatch")

        self._store = store
        self._snapshot = snapshot
        self._runtime = runtime
        self._suite = suite
        self._lock = asyncio.Lock()

    def _available(self):
        status = self._runtime.snapshot()

        return status.active and status.loop.state in (
            LinuxWorkerLoopState.IDLE,
            LinuxWorkerLoopState.RUNNING,
        )

    async def run_next(self, *, wait_seconds=900):
        if (
            type(wait_seconds) not in (int, float)
            or not 0.01 <= wait_seconds <= 900
        ):
            raise ValueError("Invalid observation timeout")

        async with self._lock:
            if not self._store.execution_approved(self._snapshot):
                raise RuntimeError("Execution not approved")

            current = next((
                item for item in self._store.snapshot()
                if item.state is ScheduleState.RUNNING
            ), None)

            fresh = current is None

            if fresh:
                if not self._available():
                    raise RuntimeError("Linux Worker unavailable")

                current = self._store.claim_next(
                    snapshot=self._snapshot,
                    platform=TestPlatform.LINUX,
                )

            if current is None:
                return None

            if current.task.platform != TestPlatform.LINUX:
                return None

            job = LinuxWorkerJob(
                LinuxWorkerOperation.PYTEST,
                self._suite.encode_baseline(
                    current.task.path,
                    current.task.node_ids,
                ),
                timeout_seconds=current.task.timeout_seconds,
                job_id=current.attempt_id,
            )

            if fresh:
                self._runtime.submit(job)

            return await self._observe(
                current, job, wait_seconds
            )

    async def _observe(self, current, job, wait_seconds):
        async with asyncio.timeout(wait_seconds):
            while True:
                record = self._runtime.get_job(job.job_id)

                if record is None or record.job != job:
                    raise RuntimeError("Worker job identity mismatch")

                if record.state is LinuxWorkerQueueState.FINISHED:
                    if record.container_name is not None:
                        raise RuntimeError("Container cleanup pending")

                    result = record.result

                    if (
                        result is None
                        or result.job_id != job.job_id
                        or result.job_digest != job.digest
                    ):
                        raise RuntimeError("Worker result mismatch")

                    state, diagnostics = self._completion(
                        result, current.task
                    )

                    return self._store.finish(
                        current.position,
                        current.attempt_id,
                        state,
                        diagnostics=diagnostics,
                    )

                if not self._available():
                    raise RuntimeError("Worker interrupted")

                await asyncio.sleep(0.1)

    def _completion(self, result, task):
        from development_manager.execution.sandbox_diagnostics import (
            selected_test_ids,
            trusted_test_ids,
        )

        state = self._classify(result, len(task.node_ids))

        if state not in (ScheduleState.PASSED, ScheduleState.FAILED):
            return state, ()

        try:
            outcome = self._suite.parse_report(result.pytest_report)

            allowed = (
                selected_test_ids(task.path, task.node_ids)
                & trusted_test_ids(
                    dict(self._snapshot.files), (task.path,)
                )
            )

            diagnostics = outcome.diagnostics

            if any(
                item.test_id is not None
                and item.test_id not in allowed
                for item in diagnostics
            ):
                return ScheduleState.ERROR, ()

            if state is ScheduleState.PASSED and diagnostics:
                return ScheduleState.ERROR, ()

            return state, diagnostics

        except Exception:
            return ScheduleState.ERROR, ()

    def _classify(self, result, expected_count):
        if result.state is LinuxWorkerJobState.TIMEOUT:
            return ScheduleState.TIMEOUT

        if result.state is LinuxWorkerJobState.BLOCKED:
            return ScheduleState.BLOCKED

        if result.state not in (
            LinuxWorkerJobState.PASSED,
            LinuxWorkerJobState.FAILED,
        ):
            return ScheduleState.ERROR

        try:
            outcome = self._suite.parse_report(
                result.pytest_report
            )

        except Exception:
            return ScheduleState.ERROR

        if (
            outcome.errors
            or outcome.exit_code not in (0, 1)
            or outcome.passed + outcome.failed
            + outcome.skipped != expected_count
        ):
            return ScheduleState.ERROR

        if outcome.skipped:
            return ScheduleState.BLOCKED

        if (
            result.state is LinuxWorkerJobState.PASSED
            and outcome.exit_code == 0
            and outcome.failed == 0
            and outcome.passed == expected_count
        ):
            return ScheduleState.PASSED

        if (
            result.state is LinuxWorkerJobState.FAILED
            and outcome.exit_code == 1
            and outcome.failed > 0
        ):
            return ScheduleState.FAILED

        return ScheduleState.ERROR
