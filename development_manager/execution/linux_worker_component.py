import asyncio

from dataclasses import asdict

from development_manager.core.base_component import BaseComponent
from development_manager.core.contracts import (
    ComponentMetadata,
    ComponentState,
    HealthStatus,
)
from development_manager.core.exceptions import ComponentError

from development_manager.execution.linux_worker_runtime import (
    LinuxWorkerRuntime,
)
from development_manager.execution.linux_worker_loop import (
    LinuxWorkerLoopState,
)
from development_manager.execution.linux_worker_health_monitor import (
    LinuxWorkerHealthState,
)


class LinuxWorkerComponent(BaseComponent):
    def __init__(self, runtime, *, shutdown_timeout=240):
        if type(runtime) is not LinuxWorkerRuntime:
            raise TypeError("Invalid Linux Worker runtime")

        if (
            type(shutdown_timeout) not in (int, float)
            or not 0.01 <= shutdown_timeout <= 600
        ):
            raise ValueError("Invalid shutdown timeout")

        super().__init__(
            metadata=ComponentMetadata(
                name="Linux Worker",
                version="0.1.0",
                description="Managed isolated Linux execution",
            )
        )

        self._runtime = runtime
        self._shutdown_timeout = shutdown_timeout

    def snapshot(self):
        return self._runtime.snapshot()

    def submit(self, job):
        snapshot = self._runtime.snapshot()

        if (
            self.state != ComponentState.RUNNING
            or not snapshot.active
            or snapshot.loop.state != LinuxWorkerLoopState.RUNNING
        ):
            raise ComponentError("Linux Worker is not running")

        return self._runtime.submit(job)

    def get_job(self, job_id):
        return self._runtime.get_job(job_id)

    async def on_initialize(self):
        self._runtime.snapshot()

    async def on_start(self):
        await self._runtime.start()
        await asyncio.sleep(0)

        snapshot = self._runtime.snapshot()

        if (
            not snapshot.active
            or snapshot.loop.state != LinuxWorkerLoopState.RUNNING
        ):
            raise ComponentError("Linux Worker failed to start")

    async def on_stop(self):
        result = await self._runtime.stop(
            timeout_seconds=self._shutdown_timeout
        )

        if result.active:
            raise ComponentError("Linux Worker shutdown incomplete")

    async def on_rollback(self):
        await self.on_stop()

    async def _recover_after_rollback(self):
        await self.on_stop()

    async def health_check(self) -> HealthStatus:
        status = await super().health_check()

        try:
            snapshot = self._runtime.snapshot()

        except Exception:
            status.healthy = False
            status.message = "Worker status unavailable"
            return status

        health = snapshot.health

        status.details["linux_worker"] = {
            "active": snapshot.active,
            "execution_ready": snapshot.ready,
            "loop_state": snapshot.loop.state.value,
            "queue": asdict(snapshot.queue),
            "health_state": health.state.value,
            "age_seconds": health.age_seconds,
            "last_success_at": (
                health.last_success_at.isoformat()
                if health.last_success_at else None
            ),
            "resources": (
                asdict(health.report)
                if health.report else None
            ),
        }

        if self.state == ComponentState.RUNNING:
            status.healthy = (
                status.healthy
                and snapshot.active
                and snapshot.loop.state == LinuxWorkerLoopState.RUNNING
                and health.state not in (
                    LinuxWorkerHealthState.UNAVAILABLE,
                    LinuxWorkerHealthState.TIMEOUT,
                    LinuxWorkerHealthState.UNSAFE,
                    LinuxWorkerHealthState.ERROR,
                )
            )

            if not status.healthy:
                status.message = "Linux Worker not operational"

        return status
