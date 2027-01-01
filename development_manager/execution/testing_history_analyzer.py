from collections import Counter
from dataclasses import dataclass

from development_manager.execution.testing_history_store import (
    TestHistoryStore,
)
from development_manager.execution.testing_schedule_store import (
    ScheduleState,
)
from development_manager.execution.testing_profiles import (
    TestPlatform,
)


@dataclass(frozen=True, slots=True)
class TestHistoryTrend:
    path: str
    platform: TestPlatform
    test_sha256: str
    attempts: int
    passed: int
    failed: int
    other: int
    consecutive_failures: int
    source_versions: int
    repeated_failure_ids: tuple[str, ...]


class TestHistoryAnalyzer:
    def __init__(self, store):
        if type(store) is not TestHistoryStore:
            raise TypeError("Invalid history store")

        self._store = store

    def analyze(self, path, *, limit=100):
        records = self._store.list_recent(
            path=path, limit=limit
        )

        if not records:
            return None

        latest = records[0].entry

        entries = tuple(
            item.entry for item in records
            if item.entry.platform == latest.platform
            and item.entry.test_sha256 == latest.test_sha256
        )

        counts = Counter(item.state for item in entries)

        consecutive = 0

        for item in entries:
            if item.state is not ScheduleState.FAILED:
                break

            consecutive += 1

        failures = Counter()

        for item in entries:
            if item.state is ScheduleState.FAILED:
                failures.update({
                    diagnostic.test_id
                    for diagnostic in item.diagnostics
                    if diagnostic.kind == "failure"
                    and diagnostic.test_id is not None
                })

        passed = counts[ScheduleState.PASSED]
        failed = counts[ScheduleState.FAILED]

        return TestHistoryTrend(
            path=latest.path,
            platform=latest.platform,
            test_sha256=latest.test_sha256,
            attempts=len(entries),
            passed=passed,
            failed=failed,
            other=len(entries) - passed - failed,
            consecutive_failures=consecutive,
            source_versions=len({
                item.source_digest for item in entries
            }),
            repeated_failure_ids=tuple(sorted(
                test_id for test_id, count in failures.items()
                if count >= 2
            )),
        )
