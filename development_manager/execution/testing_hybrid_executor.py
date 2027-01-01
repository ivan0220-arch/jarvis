import asyncio

from development_manager.execution.testing_schedule_store import (
    TestScheduleStore,
    ScheduleState,
)
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot,
)
from development_manager.execution.testing_profiles import TestPlatform
from development_manager.execution.testing_windows_executor import WindowsTestExecutor
from development_manager.execution.testing_linux_executor import LinuxTestExecutor


class HybridTestExecutor:

    def __init__(self, store, snapshot, *, runtime=None, suite=None):
        if type(store) is not TestScheduleStore:
            raise TypeError("Invalid schedule store")

        if type(snapshot) is not TestSourceSnapshot:
            raise TypeError("Invalid snapshot")

        if (runtime is None) != (suite is None):
            raise ValueError("Incomplete Linux configuration")

        self._store = store
        self._snapshot = snapshot
        self._windows = WindowsTestExecutor(store, snapshot)

        self._linux = (
            LinuxTestExecutor(store, snapshot, runtime, suite)
            if runtime is not None else None
        )

        self._lock = asyncio.Lock()

    async def run_next(self):
        async with self._lock:
            return await self._run_next()

    async def run_all(self):
        async with self._lock:
            while await self._run_next() is not None:
                pass

            return self._store.snapshot()

    async def _run_next(self):
        if not self._store.execution_approved(self._snapshot):
            raise RuntimeError("Execution not approved")

        for record in self._store.snapshot():
            if record.state in (
                ScheduleState.PASSED,
                ScheduleState.FAILED,
            ):
                continue

            if record.state in (
                ScheduleState.ERROR,
                ScheduleState.TIMEOUT,
                ScheduleState.BLOCKED,
            ):
                return None

            platform = record.task.platform

            if platform is TestPlatform.WINDOWS:
                if record.state is ScheduleState.RUNNING:
                    raise RuntimeError(
                        "Windows attempt requires verified recovery"
                    )

                return await self._windows.run_next()

            if platform is TestPlatform.LINUX:
                if self._linux is None:
                    raise RuntimeError("Linux executor unavailable")

                return await self._linux.run_next()

            raise RuntimeError("Unsupported execution platform")

        return None
