import json
import hashlib

from dataclasses import dataclass, asdict

from development_manager.execution.testing_schedule_store import (
    TestScheduleStore,
    ScheduleState,
)
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot,
)
from development_manager.execution.testing_profiles import (
    TestPlatform,
)
from development_manager.execution.sandbox_diagnostics import (
    SandboxTestDiagnostic,
)


@dataclass(frozen=True, slots=True)
class TestFileReport:
    path: str
    sha256: str
    platform: TestPlatform
    state: ScheduleState
    attempt_id: str | None
    selected_cases: int
    diagnostics: tuple[SandboxTestDiagnostic, ...]


@dataclass(frozen=True, slots=True)
class TestExecutionReport:
    plan_digest: str
    schedule_digest: str
    source_digest: str
    execution_digest: str
    approved: bool
    files: tuple[TestFileReport, ...]

    @property
    def total_files(self):
        return len(self.files)

    @property
    def total_cases(self):
        return sum(item.selected_cases for item in self.files)

    @property
    def passed_files(self):
        return sum(
            item.state is ScheduleState.PASSED
            for item in self.files
        )

    @property
    def passed_cases(self):
        return sum(
            item.selected_cases for item in self.files
            if item.state is ScheduleState.PASSED
        )

    @property
    def counts(self):
        return {
            state.value: sum(
                item.state is state for item in self.files
            )
            for state in ScheduleState
        }

    def serialize(self):
        return json.dumps(
            {
                "version": 1,
                "report": asdict(self),
                "summary": {
                    "total_files": self.total_files,
                    "total_cases": self.total_cases,
                    "passed_cases": self.passed_cases,
                    "states": self.counts,
                },
            },
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")

    @property
    def digest(self):
        return hashlib.sha256(self.serialize()).hexdigest()

class TestReportBuilder:

    @staticmethod
    def build(store, snapshot):
        if (
            type(store) is not TestScheduleStore
            or type(snapshot) is not TestSourceSnapshot
        ):
            raise TypeError("Invalid report source")

        schedule = store.schedule
        execution_digest = snapshot.bind(schedule)
        approved = store.execution_approved(snapshot)
        records = store.snapshot()

        if not approved and any(
            item.state is not ScheduleState.QUEUED
            for item in records
        ):
            raise RuntimeError("Unverified execution report")

        return TestExecutionReport(
            plan_digest=schedule.plan_digest,
            schedule_digest=schedule.digest,
            source_digest=snapshot.digest,
            execution_digest=execution_digest,
            approved=approved,
            files=tuple(
                TestFileReport(
                    path=item.task.path,
                    sha256=item.task.sha256,
                    platform=item.task.platform,
                    state=item.state,
                    attempt_id=item.attempt_id,
                    selected_cases=len(item.task.node_ids),
                    diagnostics=item.diagnostics,
                )
                for item in records
            ),
        )
