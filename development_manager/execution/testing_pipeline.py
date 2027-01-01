import asyncio

from development_manager.execution.testing_schedule_store import (
    TestScheduleStore,
)
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot,
)
from development_manager.execution.testing_history_store import (
    TestHistoryStore,
)
from development_manager.execution.testing_hybrid_executor import (
    HybridTestExecutor,
)
from development_manager.execution.testing_report import (
    TestReportBuilder,
)
from development_manager.execution.testing_report_renderer import (
    TestReportRenderer,
)


class TestingPipeline:
    __test__ = False

    def __init__(
        self, store, snapshot, history, *,
        runtime=None, suite=None,
    ):
        if type(store) is not TestScheduleStore:
            raise TypeError("Invalid schedule store")

        if type(snapshot) is not TestSourceSnapshot:
            raise TypeError("Invalid source snapshot")

        if type(history) is not TestHistoryStore:
            raise TypeError("Invalid history store")

        self._store = store
        self._snapshot = snapshot
        self._history = history

        self._executor = HybridTestExecutor(
            store, snapshot,
            runtime=runtime,
            suite=suite,
        )

        self._lock = asyncio.Lock()

    def report(self):
        return TestReportBuilder.build(
            self._store, self._snapshot
        )

    def render(self):
        return TestReportRenderer.render(self.report())

    def _capture(self):
        return self._history.capture(
            self._store, self._snapshot
        )

    async def run(self):
        async with self._lock:
            if not self._store.execution_approved(self._snapshot):
                raise PermissionError("Execution not approved")

            self._capture()

            while True:
                try:
                    record = await self._executor.run_next()

                finally:
                    self._capture()

                if record is None:
                    break

            return self.report()
