import asyncio

from dataclasses import dataclass
from enum import StrEnum

from development_manager.execution.linux_worker_queue import (
    LinuxWorkerQueueError,
    LinuxWorkerQueueState,
)
from development_manager.execution.linux_worker_queue_runner import (
    LinuxWorkerQueueRunner,
)
from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerJobState,
)


class LinuxWorkerLoopState(StrEnum):
    IDLE = "idle"
    RUNNING = "running"
    STOPPING = "stopping"
    STOPPED = "stopped"
    BLOCKED = "blocked"
    ERROR = "error"
    INTERRUPTED = "interrupted"


@dataclass(frozen=True, slots=True)
class LinuxWorkerLoopSnapshot:
    state: LinuxWorkerLoopState
    recovered: int
    finished: int
    last_job_id: str | None
    last_result: LinuxWorkerJobState | None
    error: str | None


class LinuxWorkerLoop:
    def __init__(self, runner, *, poll_interval=1.0):
        if type(runner) is not LinuxWorkerQueueRunner:
            raise TypeError("Invalid worker runner")

        if (
            type(poll_interval) not in (int, float)
            or not 0.05 <= poll_interval <= 30
        ):
            raise ValueError("Invalid poll interval")

        self._runner = runner
        self._interval = poll_interval
        self._stop = asyncio.Event()
        self._started = False
        self._state = LinuxWorkerLoopState.IDLE
        self._recovered = 0
        self._finished = 0
        self._last_job_id = None
        self._last_result = None
        self._error = None

    def snapshot(self):
        return LinuxWorkerLoopSnapshot(
            self._state,
            self._recovered,
            self._finished,
            self._last_job_id,
            self._last_result,
            self._error,
        )

    def request_stop(self):
        self._stop.set()

        if self._state == LinuxWorkerLoopState.RUNNING:
            self._state = LinuxWorkerLoopState.STOPPING

    def _record_finished(self, record):
        self._finished += 1
        self._last_job_id = record.job.job_id
        self._last_result = record.result.state

    async def run(self):
        if self._started:
            raise RuntimeError("Worker loop already used")

        self._started = True
        self._state = LinuxWorkerLoopState.RUNNING

        try:
            while not self._stop.is_set():
                recovered = await self._runner.recover_pending()

                if recovered is not None:
                    self._recovered += 1

                    if recovered.state == LinuxWorkerQueueState.FINISHED:
                        self._record_finished(recovered)

                if self._stop.is_set():
                    break

                result = await self._runner.run_next()

                if result is None:
                    try:
                        await asyncio.wait_for(
                            self._stop.wait(),
                            self._interval,
                        )
                    except TimeoutError:
                        pass

                    continue

                self._record_finished(result)

                if self._last_result not in (
                    LinuxWorkerJobState.PASSED,
                    LinuxWorkerJobState.FAILED,
                ):
                    self._state = LinuxWorkerLoopState.BLOCKED
                    self._error = "Worker operation unsuccessful"
                    return self.snapshot()

            self._state = LinuxWorkerLoopState.STOPPED

        except asyncio.CancelledError:
            self._state = LinuxWorkerLoopState.INTERRUPTED
            raise

        except LinuxWorkerQueueError:
            self._state = LinuxWorkerLoopState.BLOCKED
            self._error = "Queue recovery blocked"

        except Exception as exc:
            self._state = LinuxWorkerLoopState.ERROR
            self._error = type(exc).__name__

        return self.snapshot()
