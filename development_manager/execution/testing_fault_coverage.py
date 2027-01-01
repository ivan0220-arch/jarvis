from dataclasses import dataclass

from development_manager.execution.testing_registry import TestRegistry
from development_manager.execution.testing_catalog import CollectedTestCatalog


PREFIX = "development_manager/tests/"

FAULT_SCENARIOS = (
    ("runtime_guardian", "test_guardian_real_process_group"),
    ("runtime_persistent_budget", "test_real_automatic_supervisor_recovery"),
    ("runtime_boot_evidence", "test_supervisor_same_boot_blocked"),
    ("runtime_boot_evidence", "test_supervisor_reboot_recovery"),
    ("real_jarvis_resume", "test_real_jarvis_resume"),
    ("runtime_recovery", "test_real_jarvis_version_rollback"),
    ("real_queued_pytest", "test_real_queued_pytest"),
    ("testing_windows_executor", "test_real_timeout"),
    ("testing_linux_executor", "test_resume_observation"),
    ("testing_executor_faults", "test_uncertain_windows_cleanup"),
    ("testing_executor_faults", "test_missing_linux_job"),
    ("testing_executor_faults", "test_windows_infrastructure_error"),
)


class FaultCoverageError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class FaultCoverage:
    registry_digest: str
    catalog_digest: str
    node_ids: tuple[str, ...]

    @property
    def required_files(self):
        return tuple(sorted({
            node.split("::", 1)[0]
            for node in self.node_ids
        }))

    @property
    def scenario_count(self):
        return len(self.node_ids)

class FaultTestPolicy:

    @staticmethod
    def resolve(registry, catalog):
        if (
            type(registry) is not TestRegistry
            or type(catalog) is not CollectedTestCatalog
            or catalog.registry_digest != registry.digest
        ):
            raise FaultCoverageError("Invalid fault catalog")

        registered = {item.path for item in registry.records}

        required = []

        for module, name in FAULT_SCENARIOS:
            path = PREFIX + "test_" + module + ".py"
            node = path + "::" + name

            if path not in registered:
                raise FaultCoverageError("Missing fault test file")

            available = {
                case.node_id for case in catalog.for_file(path)
            }

            if node not in available:
                raise FaultCoverageError("Missing fault scenario")

            required.append(node)

        return FaultCoverage(
            registry_digest=registry.digest,
            catalog_digest=catalog.digest,
            node_ids=tuple(sorted(required)),
        )

    @staticmethod
    def validate_plan(plan, registry, catalog):
        from development_manager.execution.testing_selector import (
            TestSelectionPlan,
        )

        coverage = FaultTestPolicy.resolve(registry, catalog)

        if (
            type(plan) is not TestSelectionPlan
            or not plan.ready
            or plan.registry_digest != coverage.registry_digest
            or plan.catalog_digest != coverage.catalog_digest
        ):
            raise FaultCoverageError("Invalid fault plan")

        selected = {task.path: task for task in plan.files}

        if len(selected) != len(plan.files):
            raise FaultCoverageError("Duplicate fault plan files")

        for path in coverage.required_files:
            task = selected.get(path)

            if task is None:
                raise FaultCoverageError("Required fault file missing")

            cases = catalog.for_file(path)

            if (
                task.sha256 != registry.get(path).sha256
                or tuple(sorted(task.node_ids))
                != tuple(sorted(case.node_id for case in cases))
            ):
                raise FaultCoverageError("Fault test coverage mismatch")

        return coverage

@dataclass(frozen=True, slots=True)
class FaultTestReport:
    coverage: FaultCoverage
    execution_digest: str
    approved: bool
    passed_scenarios: tuple[str, ...]

    @property
    def successful(self):
        return (
            self.approved
            and self.passed_scenarios == self.coverage.node_ids
        )


class FaultTestManager:

    @staticmethod
    def evaluate(plan, store, snapshot, registry, catalog):
        from development_manager.execution.testing_regression import (
            RegressionManager,
            RegressionState,
        )
        from development_manager.execution.testing_schedule_store import (
            ScheduleState,
        )

        coverage = FaultTestPolicy.validate_plan(
            plan, registry, catalog
        )

        regression = RegressionManager.evaluate(
            plan, store, snapshot
        )

        passed_files = {
            item.task.path for item in store.snapshot()
            if item.state is ScheduleState.PASSED
        }

        return FaultTestReport(
            coverage=coverage,
            execution_digest=regression.execution_digest,
            approved=regression.state is not RegressionState.NOT_APPROVED,
            passed_scenarios=tuple(
                node for node in coverage.node_ids
                if node.split("::", 1)[0] in passed_files
            ),
        )
