import hashlib

from dataclasses import dataclass
from enum import StrEnum

from development_manager.execution.testing_selector import TestSelector
from development_manager.execution.testing_regression import (
    RegressionManager,
    RegressionReport,
)
from development_manager.execution.testing_fault_coverage import (
    FaultTestManager,
)
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot,
)


class QualityGateState(StrEnum):
    TESTS_PASSED = "tests_passed"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class QualityGateReport:
    state: QualityGateState
    source_digest: str | None = None
    execution_digest: str | None = None
    regression: RegressionReport | None = None
    fault_verified: bool = False
    reasons: tuple[str, ...] = ()

    @property
    def successful(self):
        return self.state is QualityGateState.TESTS_PASSED


class QualityGate:
    @staticmethod
    def evaluate_tests(
        plan, store, snapshot, *,
        registry, profiles, catalog, impact,
        available_platforms, expected_source_digest,
    ):
        def blocked(reason):
            return QualityGateReport(
                QualityGateState.BLOCKED,
                reasons=(reason,),
            )

        if type(snapshot) is not TestSourceSnapshot:
            return blocked("Invalid source snapshot")

        if snapshot.digest != expected_source_digest:
            return blocked("Source identity mismatch")

        try:
            files = dict(snapshot.files)

            for record in registry.records:
                content = files.get(record.path)

                if (
                    type(content) is not bytes
                    or hashlib.sha256(content).hexdigest()
                    != record.sha256
                ):
                    return blocked("Test registry mismatch")

            expected = TestSelector(
                registry, profiles, catalog
            ).select(
                impact,
                available_platforms=available_platforms,
            )

            if not expected.ready:
                return blocked("Test selection blocked")

            if expected.digest != plan.digest:
                return blocked("Test selection mismatch")

            if not store.execution_approved(snapshot):
                return blocked("Execution not approved")

        except Exception:
            return blocked("Evidence validation failed")

        try:
            regression = RegressionManager.evaluate_verified(
                plan, store, snapshot,
                impact=impact,
                registry=registry,
                catalog=catalog,
            )

            if not regression.verified_successful:
                return QualityGateReport(
                    QualityGateState.BLOCKED,
                    source_digest=snapshot.digest,
                    execution_digest=regression.execution_digest,
                    regression=regression,
                    reasons=("Regression not passed",),
                )

            fault_verified = False

            if plan.full_suite:
                fault = FaultTestManager.evaluate(
                    plan, store, snapshot,
                    registry, catalog,
                )

                if (
                    not fault.successful
                    or fault.execution_digest
                    != regression.execution_digest
                ):
                    return blocked("Fault verification failed")

                fault_verified = True

            return QualityGateReport(
                QualityGateState.TESTS_PASSED,
                source_digest=snapshot.digest,
                execution_digest=regression.execution_digest,
                regression=regression,
                fault_verified=fault_verified,
            )

        except Exception:
            return blocked("Quality verification failed")
