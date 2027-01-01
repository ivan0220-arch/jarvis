from dataclasses import dataclass, asdict
from enum import StrEnum

from development_manager.execution.runtime_release_builder import digest_of
from development_manager.execution.testing_quality_gate import (
    QualityGate,
    QualityGateReport,
)
from development_manager.execution.testing_performance_gate import (
    PerformanceQualityGate,
    PerformanceGateReport,
)


class ReleaseQualityState(StrEnum):
    READY_FOR_OWNER = "ready_for_owner"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class ReleaseQualityReport:
    state: ReleaseQualityState
    testing: QualityGateReport
    performance: PerformanceGateReport | None = None
    performance_policy_digest: str | None = None
    performance_evidence_digest: str | None = None
    reasons: tuple[str, ...] = ()

    @property
    def successful(self):
        return (
            self.state is ReleaseQualityState.READY_FOR_OWNER
            and self.testing.successful
            and self.performance is not None
            and self.performance.successful
        )

    @property
    def digest(self):
        return digest_of({
            "version": 1,
            "report": asdict(self),
        })

class ReleaseQualityGate:

    @staticmethod
    def evaluate(
        plan, store, snapshot, *,
        registry, profiles, catalog, impact,
        available_platforms, expected_source_digest,
        performance_store, performance_policy,
        performance_report, expected_policy_digest,
    ):
        testing = QualityGate.evaluate_tests(
            plan, store, snapshot,
            registry=registry,
            profiles=profiles,
            catalog=catalog,
            impact=impact,
            available_platforms=available_platforms,
            expected_source_digest=expected_source_digest,
        )

        if not testing.successful:
            return ReleaseQualityReport(
                ReleaseQualityState.BLOCKED,
                testing=testing,
                reasons=testing.reasons,
            )

        performance = PerformanceQualityGate.evaluate(
            performance_store,
            performance_policy,
            performance_report,
            expected_policy_digest=expected_policy_digest,
            expected_source_digest=testing.source_digest,
        )

        if not performance.successful:
            return ReleaseQualityReport(
                ReleaseQualityState.BLOCKED,
                testing=testing,
                performance=performance,
                reasons=performance.reasons,
            )

        return ReleaseQualityReport(
            ReleaseQualityState.READY_FOR_OWNER,
            testing=testing,
            performance=performance,
            performance_policy_digest=performance_policy.digest,
            performance_evidence_digest=digest_of(
                asdict(performance_report)
            ),
        )
