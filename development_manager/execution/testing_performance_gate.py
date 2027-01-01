import re

from dataclasses import dataclass, asdict

from development_manager.execution.runtime_release_builder import digest_of
from development_manager.execution.testing_performance_store import (
    PerformanceBaselineStore,
)
from development_manager.execution.testing_performance_manager import (
    PerformanceTestReport,
)
from development_manager.execution.testing_resource_budget import (
    ResourceBudget,
    ResourceEvaluator,
)


@dataclass(frozen=True, slots=True)
class PerformanceGatePolicy:
    baseline_digest: str
    resource_budget: ResourceBudget

    def __post_init__(self):
        if (
            type(self.baseline_digest) is not str
            or not re.fullmatch(
                r"[a-f0-9]{64}", self.baseline_digest
            )
            or type(self.resource_budget) is not ResourceBudget
        ):
            raise ValueError("Invalid performance gate policy")

    @property
    def digest(self):
        return digest_of({
            "version": 1,
            "policy": asdict(self),
        })


@dataclass(frozen=True, slots=True)
class PerformanceGateReport:
    reasons: tuple[str, ...] = ()

    @property
    def successful(self):
        return not self.reasons

class PerformanceQualityGate:

    @staticmethod
    def evaluate(
        store, policy, report, *,
        expected_policy_digest,
        expected_source_digest,
    ):
        def blocked(reason):
            return PerformanceGateReport((reason,))

        if (
            type(store) is not PerformanceBaselineStore
            or type(policy) is not PerformanceGatePolicy
            or type(report) is not PerformanceTestReport
        ):
            return blocked("Invalid performance evidence")

        try:
            if policy.digest != expected_policy_digest:
                return blocked("Performance policy mismatch")

            if report.baseline_digest != policy.baseline_digest:
                return blocked("Performance baseline mismatch")

            if report.timing.source_digest != expected_source_digest:
                return blocked("Performance source mismatch")

            if report.resource_budget != policy.resource_budget:
                return blocked("Resource budget mismatch")

            baseline = store.get(policy.baseline_digest)

            if baseline is None:
                return blocked("Performance baseline missing")

        except Exception:
            return blocked("Performance identity validation failed")

        try:
            timing = store.evaluate(
                policy.baseline_digest,
                report.timing,
            )

            resources = ResourceEvaluator.compare(
                report.resources,
                policy.resource_budget,
            )

            if (
                timing != report.performance_result
                or resources != report.resource_result
            ):
                return blocked("Performance result mismatch")

            reasons = []

            if not timing.successful:
                reasons.append("Performance budget not satisfied")

            if not resources.successful:
                reasons.extend(resources.reasons)

            return PerformanceGateReport(tuple(reasons))

        except Exception:
            return blocked("Performance verification failed")
