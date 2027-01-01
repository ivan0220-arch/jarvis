import math
import re

from dataclasses import dataclass
from statistics import median

from development_manager.execution.testing_profiles import (
    TestPlatform,
)


@dataclass(frozen=True, slots=True)
class PerformanceSample:
    workload_digest: str
    source_digest: str
    environment_digest: str
    platform: TestPlatform
    measurements: tuple[float, ...]

    def __post_init__(self):
        for digest in (
            self.workload_digest,
            self.source_digest,
            self.environment_digest,
        ):
            if type(digest) is not str or not re.fullmatch(
                r"[a-f0-9]{64}", digest
            ):
                raise ValueError("Invalid performance identity")

        if type(self.platform) is not TestPlatform or self.platform not in (
            TestPlatform.WINDOWS,
            TestPlatform.LINUX,
        ):
            raise ValueError("Invalid performance platform")

        if (
            type(self.measurements) is not tuple
            or not 1 <= len(self.measurements) <= 30
            or any(
                type(value) not in (int, float)
                or not math.isfinite(value)
                or value < 0
                for value in self.measurements
            )
        ):
            raise ValueError("Invalid performance measurements")

    @property
    def median_seconds(self):
        return median(self.measurements)

    @property
    def maximum_seconds(self):
        return max(self.measurements)

    @property
    def minimum_seconds(self):
        return min(self.measurements)
