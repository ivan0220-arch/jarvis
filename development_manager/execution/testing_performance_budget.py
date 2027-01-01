import math

from dataclasses import dataclass
from enum import StrEnum

from development_manager.execution.testing_performance import PerformanceSample


class PerformanceState(StrEnum):
    PASSED = "passed"
    REGRESSION = "regression"
    INCOMPARABLE = "incomparable"
    INSUFFICIENT = "insufficient"


@dataclass(frozen=True, slots=True)
class PerformanceBudget:
    max_median_seconds: float
    max_peak_seconds: float
    max_slowdown_ratio: float = 1.25
    min_samples: int = 3

    def __post_init__(self):
        for value in (
            self.max_median_seconds,
            self.max_peak_seconds,
        ):
            if type(value) not in (int, float) or not 0 < value <= 3600:
                raise ValueError("Invalid performance limit")

        if self.max_peak_seconds < self.max_median_seconds:
            raise ValueError("Invalid peak limit")

        if (
            type(self.max_slowdown_ratio) not in (int, float)
            or not 1 <= self.max_slowdown_ratio <= 10
            or type(self.min_samples) is not int
            or not 3 <= self.min_samples <= 30
        ):
            raise ValueError("Invalid comparison policy")


@dataclass(frozen=True, slots=True)
class PerformanceComparison:
    state: PerformanceState
    baseline_seconds: float
    current_seconds: float
    slowdown_ratio: float | None = None
    reasons: tuple[str, ...] = ()

    @property
    def successful(self):
        return self.state is PerformanceState.PASSED

class PerformanceEvaluator:

    @staticmethod
    def compare(baseline, current, budget):
        if (
            type(baseline) is not PerformanceSample
            or type(current) is not PerformanceSample
            or type(budget) is not PerformanceBudget
        ):
            raise TypeError("Invalid performance comparison")

        before = baseline.median_seconds
        after = current.median_seconds

        if (
            baseline.workload_digest != current.workload_digest
            or baseline.environment_digest != current.environment_digest
            or baseline.platform != current.platform
        ):
            return PerformanceComparison(
                PerformanceState.INCOMPARABLE, before, after
            )

        if (
            len(baseline.measurements) < budget.min_samples
            or len(current.measurements) < budget.min_samples
            or before <= 0
            or after <= 0
        ):
            return PerformanceComparison(
                PerformanceState.INSUFFICIENT, before, after
            )

        reasons = []
        ratio = after / before

        if after > budget.max_median_seconds:
            reasons.append("Median limit exceeded")

        if current.maximum_seconds > budget.max_peak_seconds:
            reasons.append("Peak limit exceeded")

        if after > before * budget.max_slowdown_ratio:
            reasons.append("Performance regression detected")

        return PerformanceComparison(
            PerformanceState.REGRESSION
            if reasons else PerformanceState.PASSED,
            before,
            after,
            ratio,
            tuple(reasons),
        )
