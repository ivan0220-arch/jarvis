import asyncio

from dataclasses import dataclass

from development_manager.execution.testing_performance import PerformanceSample
from development_manager.execution.testing_performance_monitor import PerformanceMonitor
from development_manager.execution.testing_performance_budget import PerformanceComparison
from development_manager.execution.testing_performance_store import PerformanceBaselineStore
from development_manager.execution.testing_resource_monitor import (
    ResourceSample,
    ResourcePerformanceMonitor,
)
from development_manager.execution.testing_resource_budget import (
    ResourceBudget,
    ResourceComparison,
    ResourceEvaluator,
)


@dataclass(frozen=True, slots=True)
class PerformanceTestReport:
    baseline_digest: str
    timing: PerformanceSample
    resources: ResourceSample
    performance_result: PerformanceComparison
    resource_result: ResourceComparison
    resource_budget: ResourceBudget

    @property
    def successful(self):
        return (
            self.performance_result.successful
            and self.resource_result.successful
        )


class PerformanceTestManager:

    def __init__(self, store):
        if type(store) is not PerformanceBaselineStore:
            raise TypeError("Invalid performance baseline store")

        self._store = store
        self._timing = PerformanceMonitor()
        self._resources = ResourcePerformanceMonitor()
        self._lock = asyncio.Lock()

    async def run(
        self, baseline_digest, operation, *,
        workload_digest,
        source_digest,
        environment_digest,
        platform,
        resource_budget,
        repeats=5,
        warmup=1,
        timeout_seconds=60,
    ):
        if type(resource_budget) is not ResourceBudget:
            raise TypeError("Invalid resource budget")

        baseline = self._store.get(baseline_digest)

        if baseline is None:
            raise RuntimeError("Performance baseline not found")

        if (
            baseline.sample.workload_digest != workload_digest
            or baseline.sample.environment_digest != environment_digest
            or baseline.sample.platform != platform
        ):
            raise ValueError("Incompatible benchmark environment")

        async with self._lock:
            timing = await self._timing.measure(
                operation,
                workload_digest=workload_digest,
                source_digest=source_digest,
                environment_digest=environment_digest,
                platform=platform,
                repeats=repeats,
                warmup=warmup,
                timeout_seconds=timeout_seconds,
            )

            resources = await self._resources.measure(
                operation,
                timeout_seconds=timeout_seconds,
            )

            return PerformanceTestReport(
                baseline_digest=baseline_digest,
                timing=timing,
                resources=resources,
                performance_result=self._store.evaluate(
                    baseline_digest, timing
                ),
                resource_result=ResourceEvaluator.compare(
                    resources, resource_budget
                ),
                resource_budget=resource_budget,
            )
