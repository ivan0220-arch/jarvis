import asyncio

from dataclasses import dataclass

from development_manager.execution.linux_worker_queue import (
    LinuxWorkerQueueStore,
    LinuxWorkerQueueSummary,
)
from development_manager.execution.linux_worker_queue_runner import (
    LinuxWorkerQueueRunner,
)
from development_manager.execution.linux_worker_loop import (
    LinuxWorkerLoop,
    LinuxWorkerLoopSnapshot,
    LinuxWorkerLoopState,
)
from development_manager.execution.linux_worker_health_monitor import (
    LinuxWorkerHealthSnapshot,
)


@dataclass(frozen=True, slots=True)
class LinuxWorkerRuntimeSnapshot:
    active: bool
    queue: LinuxWorkerQueueSummary
    loop: LinuxWorkerLoopSnapshot
    health: LinuxWorkerHealthSnapshot

    @property
    def ready(self):
        return (
            self.active
            and self.loop.state == LinuxWorkerLoopState.RUNNING
            and self.health.ready
        )


class LinuxWorkerRuntime:
    def __init__(
        self, store, instance_lock, *,
        policy=None, poll_interval=1.0,
        pytest_suite=None,
    ):
        if type(store) is not LinuxWorkerQueueStore:
            raise TypeError("Invalid runtime queue")

        self._store = store
        self._instance_lock = instance_lock
        self._policy = policy
        self._pytest_suite = pytest_suite
        self._poll_interval = poll_interval

        self._runner = None
        self._loop = None
        self._task = None

        self._lifecycle_lock = asyncio.Lock()

        self._new_session()

    @property
    def pytest_suite_digest(self):
        if self._pytest_suite is None:
            return None
        return self._pytest_suite.digest

    def _new_session(self):
        self._runner = LinuxWorkerQueueRunner(
            self._store,
            self._instance_lock,
            policy=self._policy,
            pytest_suite=self._pytest_suite,
        )

        self._loop = LinuxWorkerLoop(
            self._runner,
            poll_interval=self._poll_interval,
        )

    def snapshot(self):
        return LinuxWorkerRuntimeSnapshot(
            active=(
                self._task is not None
                and not self._task.done()
            ),
            queue=self._store.summary(),
            loop=self._loop.snapshot(),
            health=self._runner.health_snapshot(),
        )

    def submit(self, job):
        return self._store.enqueue(job)

    def get_job(self, job_id):
        return self._store.get(job_id)

    async def start(self):
        async with self._lifecycle_lock:
            if self._task is not None:
                if not self._task.done():
                    if (
                        self._loop.snapshot().state
                        == LinuxWorkerLoopState.STOPPING
                    ):
                        raise RuntimeError(
                            "Worker shutdown in progress"
                        )

                    return self.snapshot()

                self._new_session()

            self._task = asyncio.create_task(
                self._loop.run()
            )

            return self.snapshot()

    async def stop(self, *, timeout_seconds=240):
        if (
            type(timeout_seconds) not in (int, float)
            or not 0.01 <= timeout_seconds <= 600
        ):
            raise ValueError("Invalid shutdown timeout")

        async with self._lifecycle_lock:
            if self._task is None:
                return self.snapshot()

            self._loop.request_stop()

            await asyncio.wait_for(
                asyncio.shield(self._task),
                timeout_seconds,
            )

            return self.snapshot()
