from dataclasses import dataclass
from enum import StrEnum


class RegressionState(StrEnum):
    NOT_APPROVED = "not_approved"
    PENDING = "pending"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    BLOCKED = "blocked"
    ERROR = "error"
    TIMEOUT = "timeout"


@dataclass(frozen=True, slots=True)
class RegressionReport:
    plan_digest: str
    schedule_digest: str
    source_digest: str
    execution_digest: str
    full_suite: bool

    state: RegressionState

    total_files: int
    passed_files: int
    failed_files: int
    queued_files: int
    running_files: int
    blocked_files: int
    error_files: int
    timeout_files: int

    total_cases: int
    passed_cases: int
    coverage_digest: str | None = None

    @property
    def successful(self):
        return self.state is RegressionState.PASSED

    @property
    def coverage_verified(self):
        return self.coverage_digest is not None

    @property
    def verified_successful(self):
        return self.successful and self.coverage_verified

    @property
    def full_regression_passed(self):
        return self.full_suite and self.verified_successful

class RegressionManager:

    @staticmethod
    def evaluate(plan, store, snapshot):
        from development_manager.execution.testing_selector import (
            TestSelectionPlan,
        )
        from development_manager.execution.testing_schedule_store import (
            TestScheduleStore,
            ScheduleState,
        )
        from development_manager.execution.testing_source_snapshot import (
            TestSourceSnapshot,
        )

        if type(plan) is not TestSelectionPlan or not plan.ready:
            raise ValueError("Invalid selection plan")

        if type(store) is not TestScheduleStore:
            raise TypeError("Invalid schedule store")

        if type(snapshot) is not TestSourceSnapshot:
            raise TypeError("Invalid source snapshot")

        schedule = store.schedule

        if (
            schedule.plan_digest != plan.digest
            or len(schedule.tasks) != len(plan.files)
            or len({task.path for task in plan.files}) != len(plan.files)
            or len({task.path for task in schedule.tasks}) != len(schedule.tasks)
            or {task.path: task for task in schedule.tasks}
            != {task.path: task for task in plan.files}
        ):
            raise ValueError("Regression schedule mismatch")

        binding = snapshot.bind(schedule)
        approved = store.execution_approved(snapshot)
        records = store.snapshot()

        counts = {
            state: sum(item.state is state for item in records)
            for state in ScheduleState
        }

        state = RegressionManager._classify(
            approved, counts, len(records)
        )

        return RegressionReport(
            plan_digest=plan.digest,
            schedule_digest=schedule.digest,
            source_digest=snapshot.digest,
            execution_digest=binding,
            full_suite=plan.full_suite,
            state=state,
            total_files=len(records),
            passed_files=counts[ScheduleState.PASSED],
            failed_files=counts[ScheduleState.FAILED],
            queued_files=counts[ScheduleState.QUEUED],
            running_files=counts[ScheduleState.RUNNING],
            blocked_files=counts[ScheduleState.BLOCKED],
            error_files=counts[ScheduleState.ERROR],
            timeout_files=counts[ScheduleState.TIMEOUT],
            total_cases=sum(len(r.task.node_ids) for r in records),
            passed_cases=sum(
                len(r.task.node_ids) for r in records
                if r.state is ScheduleState.PASSED
            ),
        )

    @staticmethod
    def _classify(approved, counts, total):
        from development_manager.execution.testing_schedule_store import (
            ScheduleState as State,
        )

        if not approved:
            return RegressionState.NOT_APPROVED

        for source, target in (
            (State.ERROR, RegressionState.ERROR),
            (State.TIMEOUT, RegressionState.TIMEOUT),
            (State.BLOCKED, RegressionState.BLOCKED),
            (State.RUNNING, RegressionState.RUNNING),
            (State.QUEUED, RegressionState.PENDING),
            (State.FAILED, RegressionState.FAILED),
        ):
            if counts[source]:
                return target

        if total > 0 and counts[State.PASSED] == total:
            return RegressionState.PASSED

        return RegressionState.ERROR

    @staticmethod
    def evaluate_verified(
        plan, store, snapshot, *,
        impact, registry, catalog, force_full=False,
    ):
        from dataclasses import asdict, replace

        from development_manager.execution.testing_regression_policy import (
            RegressionPolicy,
        )
        from development_manager.execution.runtime_release_builder import (
            digest_of,
        )

        RegressionPolicy.validate(
            plan, impact, registry, catalog,
            force_full=force_full,
        )

        report = RegressionManager.evaluate(
            plan, store, snapshot
        )

        coverage = digest_of({
            "version": 1,
            "plan_digest": plan.digest,
            "registry_digest": registry.digest,
            "catalog_digest": catalog.digest,
            "impact": asdict(impact),
            "force_full": force_full,
        })

        return replace(report, coverage_digest=coverage)
