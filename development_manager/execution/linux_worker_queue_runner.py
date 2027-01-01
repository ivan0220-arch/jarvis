from development_manager.execution.linux_pytest_suite import (
    LinuxPytestSuite,
)

from development_manager.execution.linux_worker_health_monitor import (
    LinuxWorkerHealthMonitor,
)

from development_manager.execution.linux_worker_fence import (
    LinuxWorkerFenceCommand,
)
from development_manager.execution.podman_sandbox_command import (
    PodmanSandboxCommand,
)

from development_manager.execution.linux_worker_queue import (
    LinuxWorkerQueueStore,
    LinuxWorkerQueueError,
)
from development_manager.execution.linux_worker_service import (
    LinuxWorkerService,
)
from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
)
from development_manager.execution.sandbox_policy import (
    SandboxPolicy,
)


class LinuxWorkerQueueRunner:
    def __init__(self, store, instance_lock, *, policy=None, pytest_suite=None):
        if type(store) is not LinuxWorkerQueueStore:
            raise TypeError("Invalid worker queue")

        if type(instance_lock) is not RuntimeInstanceLock:
            raise TypeError("Invalid worker lock")

        if policy is not None and type(policy) is not SandboxPolicy:
            raise TypeError("Invalid sandbox policy")

        self._store = store
        self._lock = instance_lock
        self._policy = policy

        if (
            pytest_suite is not None
            and type(pytest_suite) is not LinuxPytestSuite
        ):
            raise TypeError("Invalid trusted pytest suite")

        self._pytest_suite = pytest_suite

        self._health_monitor = LinuxWorkerHealthMonitor()

    def health_snapshot(self):
        return self._health_monitor.snapshot()


    async def run_next(self):
        self._lock.acquire()

        try:
            if self._store.current() is not None:
                raise LinuxWorkerQueueError(
                    "Unfinished worker attempt"
                )

            record = self._store.claim_next()

            if record is None:
                return None

            job_id = record.job.job_id
            attempt_id = record.attempt_id

            def reserve(name):
                self._store.reserve_container(
                    job_id, attempt_id, name, fenced=True
                )

            def cleanup(name):
                self._store.confirm_container_removed(
                    job_id, attempt_id, name
                )

            self._health_monitor.invalidate()

            worker = LinuxWorkerService(
                self._policy,
                on_reserve=reserve,
                on_cleanup=cleanup,
                health_monitor=self._health_monitor,
                pytest_suite=self._pytest_suite,
            )

            result = await worker.execute(record.job)

            return self._store.finish(
                job_id, attempt_id, result
            )

        except BaseException:
            self._health_monitor.invalidate()
            raise

        finally:
            self._lock.release()


    async def recover_pending(self):
        self._lock.acquire()

        try:
            record = self._store.current()

            if record is None:
                return None

            job_id = record.job.job_id
            attempt_id = record.attempt_id
            self._health_monitor.invalidate()

            name = record.container_name

            if name is not None:
                if not record.container_fenced:
                    raise LinuxWorkerQueueError(
                        "Unprotected container recovery blocked"
                    )

                fence = LinuxWorkerFenceCommand(
                    PodmanSandboxCommand(policy=self._policy)
                )

                if not await fence.seal(name):
                    raise LinuxWorkerQueueError(
                        "Container cleanup unverified"
                    )

                self._store.confirm_container_removed(
                    job_id, attempt_id, name
                )

            return self._store.requeue_interrupted(
                job_id, attempt_id
            )

        except BaseException:
            self._health_monitor.invalidate()
            raise

        finally:
            self._lock.release()
