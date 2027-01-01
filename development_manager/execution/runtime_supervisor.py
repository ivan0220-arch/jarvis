from __future__ import annotations

import asyncio
import math
import secrets

from dataclasses import dataclass
from enum import StrEnum

from development_manager.execution.managed_process import (
    PythonProcessBackend,
    ProcessExit,
    ProcessCleanupUncertain,
)

from development_manager.execution.runtime_health import RuntimeHealthReport
from development_manager.execution.runtime_health_monitor import (
    RuntimeHealthMonitor,
    HealthFailure,
)

from development_manager.execution.restart_policy import (
    RestartController,
    RestartPolicy,
    RestartAction,
)


from development_manager.execution.runtime_journal import (
    RuntimeJournal,
    RuntimeEventKind,
)


from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
    RuntimeLockBusy,
)


from development_manager.execution.runtime_restart_store import (
    RuntimeRestartStore,
    RestartStoreIdentity,
)


from development_manager.execution.runtime_boot_evidence import (
    read_windows_boot_evidence,
)


class RuntimeState(StrEnum):
    IDLE = "idle"
    STARTING = "starting"
    RUNNING = "running"
    BACKOFF = "backoff"
    STOPPED = "stopped"
    LOCKED_OUT = "locked_out"
    BUSY = "busy"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class RuntimeSnapshot:
    state: RuntimeState
    pid: int | None
    starts: int
    launch_failures: int
    last_exit: ProcessExit | None
    health: RuntimeHealthReport | None = None
    health_failures: int = 0
    last_health_failure: HealthFailure | None = None
    instance_id: str | None = None
    run_id: str | None = None


class RuntimeSupervisor:
    def __init__(
        self,
        backend,
        policy=None,
        *,
        grace_seconds=5.0,
        monitor=None,
        journal=None,
        instance_lock=None,
        restart_store=None,
        recovery_timeout=25.0,
    ):
        if type(backend) is not PythonProcessBackend:
            raise TypeError("Invalid process backend")

        if policy is not None and type(policy) is not RestartPolicy:
            raise TypeError("Invalid restart policy")

        if (
            isinstance(grace_seconds, bool)
            or not isinstance(grace_seconds, (int, float))
            or not math.isfinite(grace_seconds)
            or not 0.01 <= grace_seconds <= 60
        ):
            raise ValueError("Invalid stop timeout")

        if monitor is not None and type(monitor) is not RuntimeHealthMonitor:
            raise TypeError("Invalid health monitor")

        if journal is not None and type(journal) is not RuntimeJournal:
            raise TypeError("Invalid runtime journal")

        if (
            instance_lock is not None
            and type(instance_lock) is not RuntimeInstanceLock
        ):
            raise TypeError("Invalid runtime lock")

        if restart_store is not None:
            if type(restart_store) is not RuntimeRestartStore:
                raise TypeError("Invalid restart store")

            if instance_lock is None:
                raise ValueError("Persistent restart store requires instance lock")

            effective = RestartPolicy() if policy is None else policy

            if restart_store.policy != effective:
                raise ValueError("Restart policy mismatch")

        if (
            isinstance(recovery_timeout, bool)
            or not isinstance(recovery_timeout, (float, int))
            or not math.isfinite(recovery_timeout)
            or not 0.1 <= recovery_timeout <= 60
        ):
            raise ValueError("Invalid recovery timeout")

        self._recovery_timeout = float(recovery_timeout)
        self._restart_store = restart_store
        self._expected_restart_identity = None
        self._restart_token = None
        self._instance_lock = instance_lock
        self._journal = journal
        self._run_id = secrets.token_hex(16)
        self._monitor = monitor
        self._health_failures = 0
        self._last_health_failure = None
        self._backend = backend
        self._controller = RestartController(policy)
        self._grace = float(grace_seconds)
        self._state = RuntimeState.IDLE
        self._stop = asyncio.Event()
        self._used = False
        self._child = None
        self._starts = 0
        self._launch_failures = 0
        self._last_exit = None

    def snapshot(self):
        return RuntimeSnapshot(
            state=self._state,
            pid=(
                self._child.pid
                if self._child is not None and self._child.running
                else None
            ),
            starts=self._starts,
            launch_failures=self._launch_failures,
            last_exit=self._last_exit,
            health=self._monitor.latest if self._monitor else None,
            health_failures=self._health_failures,
            last_health_failure=self._last_health_failure,
            run_id=self._run_id,
            instance_id=(
                self._child.instance_id
                if self._child is not None and self._child.running
                else None
            ),
        )

    def _record(self, kind, **details):
        if self._journal is not None:
            self._journal.record(
                kind, run_id=self._run_id, **details
            )

    def _record_exit(self, child, result, failure=None):
        self._record(
            RuntimeEventKind.EXITED,
            instance_id=child.instance_id,
            pid=child.pid,
            exit_code=result.exit_code,
            health_failure=failure,
        )

    @property
    def guarded_restart_store(self):
        if (
            self._backend.windows_job_enabled
            and self._instance_lock is not None
        ):
            return self._restart_store

        return None

    def bind_restart_identity(self, identity):
        store = self.guarded_restart_store

        if (
            self._used
            or self._expected_restart_identity is not None
            or store is None
            or type(identity) is not RestartStoreIdentity
            or store.identity() != identity
        ):
            raise RuntimeError("Invalid restart identity binding")

        self._expected_restart_identity = identity

    def request_stop(self):
        already_requested = self._stop.is_set()
        self._stop.set()

        store = self.guarded_restart_store

        if (
            not already_requested
            and store is not None
            and self._state in (
                RuntimeState.STARTING,
                RuntimeState.RUNNING,
                RuntimeState.BACKOFF,
            )
        ):
            store.record_stop_request()

    def _complete_restart_attempt(
        self, exit_code, uptime, *, requested_stop=False
    ):
        if self._restart_store is not None:
            self._restart_store.complete(
                self._restart_token,
                exit_code,
                uptime,
                requested_stop=requested_stop,
            )
            self._restart_token = None

    def _restart_decision(
        self, exit_code, uptime, *, requested_stop=False
    ):
        self._complete_restart_attempt(
            exit_code,
            uptime,
            requested_stop=requested_stop,
        )

        decision = self._controller.record_exit(
            exit_code,
            uptime,
            requested_stop=requested_stop,
        )

        if (
            self._restart_store is not None
            and decision.action == RestartAction.LOCKED_OUT
        ):
            self._restart_store.lock_out()

        return decision

    async def _launch(self):
        if (
            self._restart_token is not None
            and self._backend.windows_job_enabled
        ):
            operation = self._backend.start(
                attempt_id=self._restart_token,
                restart_store=self._restart_store,
            )
        else:
            operation = self._backend.start()

        task = asyncio.create_task(operation)

        try:
            self._child = await asyncio.shield(task)

        except asyncio.CancelledError:
            try:
                self._child = await task
            except Exception:
                pass

            raise

    async def _wait_child(self):
        child = self._child
        exited = asyncio.create_task(child.wait())
        stopped = asyncio.create_task(self._stop.wait())

        tasks = [exited, stopped]

        health = None

        if self._monitor is not None:
            health = asyncio.create_task(
                self._monitor.wait_for_failure()
            )

            tasks.append(health)

        try:
            await asyncio.wait(
                tasks,
                return_when=asyncio.FIRST_COMPLETED,
            )

            if self._stop.is_set():
                result = await child.stop(
                    grace_seconds=self._grace
                )
                return result, None

            if exited.done():
                return await exited, None

            failure = await health

            result = await child.stop(
                grace_seconds=self._grace
            )

            return result, failure

        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()

            await asyncio.gather(
                *tasks, return_exceptions=True
            )

    async def run(self):
        if self._used:
            raise RuntimeError("Supervisor already used")

        if self._instance_lock is None:
            return await self._run_owned()

        try:
            self._instance_lock.acquire()

        except RuntimeLockBusy:
            self._used = True
            self._state = RuntimeState.BUSY
            try:
                self._record(RuntimeEventKind.LOCK_BUSY)
            except Exception:
                self._state = RuntimeState.ERROR

            return self.snapshot()

        except Exception:
            self._used = True
            self._state = RuntimeState.ERROR
            try:
                self._record(RuntimeEventKind.ERROR)
            except Exception:
                pass

            return self.snapshot()

        try:
            await self._run_owned()

        finally:
            if self._child is None or (
                not self._child.running
                and not self._child.cleanup_pending
            ):
                try:
                    self._instance_lock.release()
                except Exception:
                    self._state = RuntimeState.ERROR
                    try:
                        self._record(RuntimeEventKind.ERROR)
                    except Exception:
                        pass

        return self.snapshot()

    async def _recover_previous_attempt(self):
        store = self._restart_store

        if (
            store is None
            or not self._backend.windows_job_enabled
            or store.pending_attempt() is None
        ):
            return

        self._state = RuntimeState.STARTING

        reboot_checked = False

        async with asyncio.timeout(self._recovery_timeout):
            while not self._stop.is_set():
                if store.recover_verified():
                    return

                if not reboot_checked:
                    reboot_checked = True

                    if store.recover_after_reboot(
                        read_windows_boot_evidence()
                    ):
                        return

                await asyncio.sleep(0.1)

    async def _run_owned(self):
        if self._used:
            raise RuntimeError("Supervisor already used")

        self._used = True

        try:
            if (
                self._expected_restart_identity is not None
                and self._restart_store.identity()
                != self._expected_restart_identity
            ):
                raise RuntimeError("Restart identity changed")

            await self._recover_previous_attempt()

            while not self._stop.is_set():
                self._state = RuntimeState.STARTING

                if self._restart_store is not None:
                    if self._backend.windows_job_enabled:
                        self._restart_token = self._restart_store.reserve(
                            boot_evidence=read_windows_boot_evidence(),
                            **(
                                {}
                                if self._expected_restart_identity is None
                                else {"expected_identity": self._expected_restart_identity}
                            ),
                        )
                    else:
                        self._restart_token = self._restart_store.reserve()

                    if self._restart_token is None:
                        self._state = RuntimeState.LOCKED_OUT
                        break

                try:
                    await self._launch()

                except asyncio.CancelledError:
                    raise

                except ProcessCleanupUncertain:
                    raise
                except Exception:
                    self._launch_failures += 1
                    self._record(RuntimeEventKind.LAUNCH_FAILED)

                    decision = self._restart_decision(
                        1, 0,
                        requested_stop=self._stop.is_set(),
                    )

                else:
                    if self._monitor is not None:
                        self._monitor.bind_instance(
                            self._child.instance_id,
                            health_token=self._child.health_token,
                        )

                    self._starts += 1
                    self._record(
                        RuntimeEventKind.STARTED,
                        instance_id=self._child.instance_id,
                        pid=self._child.pid,
                    )
                    self._state = RuntimeState.RUNNING

                    child = self._child
                    self._last_exit, health_failure = await self._wait_child()
                    self._child = None
                    self._record_exit(
                        child, self._last_exit, health_failure
                    )

                    if health_failure is not None:
                        self._health_failures += 1
                        self._last_health_failure = health_failure

                    decision = self._restart_decision(
                        1 if health_failure is not None else self._last_exit.exit_code,
                        self._last_exit.uptime,
                        requested_stop=(
                            self._stop.is_set()
                            or (
                                self._last_exit.requested_stop
                                and health_failure is None
                            )
                        ),
                    )

                if decision.action == RestartAction.STOP:
                    self._state = RuntimeState.STOPPED
                    break

                if (
                    decision.action == RestartAction.LOCKED_OUT
                    or (
                        self._restart_store is not None
                        and self._restart_store.snapshot().locked_out
                    )
                ):
                    self._state = RuntimeState.LOCKED_OUT
                    break

                self._record(RuntimeEventKind.RESTART_SCHEDULED)
                self._state = RuntimeState.BACKOFF

                try:
                    await asyncio.wait_for(
                        self._stop.wait(),
                        timeout=decision.delay,
                    )

                except TimeoutError:
                    pass

            else:
                self._state = RuntimeState.STOPPED

        except asyncio.CancelledError:
            self._state = RuntimeState.STOPPED
            raise

        except Exception:
            self._state = RuntimeState.ERROR

        finally:
            if self._child is not None:
                try:
                    child = self._child

                    if child.running:
                        self._last_exit = await child.stop(
                            grace_seconds=self._grace
                        )
                    else:
                        self._last_exit = await child.wait()

                    self._child = None
                    if self._restart_token is not None:
                        self._complete_restart_attempt(
                            1, 0,
                            requested_stop=self._stop.is_set(),
                        )

                    self._record_exit(child, self._last_exit)

                except Exception:
                    self._state = RuntimeState.ERROR

            terminal = {
                RuntimeState.STOPPED: RuntimeEventKind.STOPPED,
                RuntimeState.LOCKED_OUT: RuntimeEventKind.LOCKED_OUT,
                RuntimeState.ERROR: RuntimeEventKind.ERROR,
            }

            try:
                self._record(
                    terminal.get(self._state, RuntimeEventKind.ERROR)
                )
            except Exception:
                self._state = RuntimeState.ERROR

        return self.snapshot()
