from dataclasses import dataclass

from development_manager.execution.testing_resource_monitor import (
    ResourceSample,
)


@dataclass(frozen=True, slots=True)
class ResourceBudget:
    max_cpu_seconds: float
    max_rss_bytes: int
    max_growth_bytes: int

    def __post_init__(self):
        if (
            type(self.max_cpu_seconds) not in (int, float)
            or not 0 < self.max_cpu_seconds <= 3600
            or type(self.max_rss_bytes) is not int
            or not 1 <= self.max_rss_bytes <= 1024 ** 4
            or type(self.max_growth_bytes) is not int
            or not 0 <= self.max_growth_bytes <= self.max_rss_bytes
        ):
            raise ValueError("Invalid resource budget")


@dataclass(frozen=True, slots=True)
class ResourceComparison:
    reasons: tuple[str, ...]

    @property
    def successful(self):
        return not self.reasons


class ResourceEvaluator:

    @staticmethod
    def compare(sample, budget):
        if (
            type(sample) is not ResourceSample
            or type(budget) is not ResourceBudget
        ):
            raise TypeError("Invalid resource comparison")

        reasons = []

        if sample.cpu_seconds > budget.max_cpu_seconds:
            reasons.append("CPU budget exceeded")

        if sample.rss_peak > budget.max_rss_bytes:
            reasons.append("Memory budget exceeded")

        if sample.rss_growth > budget.max_growth_bytes:
            reasons.append("Memory growth exceeded")

        return ResourceComparison(tuple(reasons))
