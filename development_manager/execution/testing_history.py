import re

from dataclasses import dataclass, asdict

from development_manager.execution.testing_schedule_store import (
    ScheduleState,
    TestScheduleStore,
)
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot,
)
from development_manager.execution.testing_profiles import TestPlatform
from development_manager.execution.sandbox_diagnostics import (
    SandboxTestDiagnostic,
    MAX_DIAGNOSTICS,
)
from development_manager.execution.runtime_release_builder import digest_of


@dataclass(frozen=True, slots=True)
class TestHistoryEntry:
    execution_digest: str
    schedule_digest: str
    source_digest: str
    attempt_id: str
    position: int
    path: str
    test_sha256: str
    platform: TestPlatform
    state: ScheduleState
    selected_cases: int
    diagnostics: tuple[SandboxTestDiagnostic, ...] = ()

    @property
    def digest(self):
        return digest_of(asdict(self))

    def __post_init__(self):
        for value in (
            self.execution_digest,
            self.schedule_digest,
            self.source_digest,
            self.test_sha256,
        ):
            if type(value) is not str or not re.fullmatch(r"[a-f0-9]{64}", value):
                raise ValueError("Invalid history digest")

        if type(self.attempt_id) is not str or not re.fullmatch(
            r"[a-f0-9]{32}", self.attempt_id
        ):
            raise ValueError("Invalid attempt identity")

        if (
            type(self.position) is not int
            or not 0 <= self.position < 1500
            or type(self.state) is not ScheduleState
            or self.state in (ScheduleState.QUEUED, ScheduleState.RUNNING)
            or type(self.selected_cases) is not int
            or not 1 <= self.selected_cases <= 20000
        ):
            raise ValueError("Invalid history state")

        TestSourceSnapshot._validate_path(self.path)

        if (
            not self.path.endswith(".py")
            or type(self.platform) is not TestPlatform
            or self.platform not in (TestPlatform.WINDOWS, TestPlatform.LINUX)
            or type(self.diagnostics) is not tuple
            or len(self.diagnostics) > MAX_DIAGNOSTICS
            or any(
                type(item) is not SandboxTestDiagnostic
                for item in self.diagnostics
            )
        ):
            raise ValueError("Invalid history evidence")


class TestHistoryCollector:

    @staticmethod
    def collect(store, snapshot):
        if type(store) is not TestScheduleStore:
            raise TypeError("Invalid schedule store")

        if type(snapshot) is not TestSourceSnapshot:
            raise TypeError("Invalid snapshot")

        if not store.execution_approved(snapshot):
            raise PermissionError("Execution not approved")

        binding = snapshot.bind(store.schedule)

        return tuple(
            TestHistoryEntry(
                execution_digest=binding,
                schedule_digest=store.schedule.digest,
                source_digest=snapshot.digest,
                attempt_id=record.attempt_id,
                position=record.position,
                path=record.task.path,
                test_sha256=record.task.sha256,
                platform=record.task.platform,
                state=record.state,
                selected_cases=len(record.task.node_ids),
                diagnostics=record.diagnostics,
            )
            for record in store.snapshot()
            if record.state not in (
                ScheduleState.QUEUED,
                ScheduleState.RUNNING,
            )
        )
