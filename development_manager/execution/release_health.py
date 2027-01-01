from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from development_manager.execution.release_manager import (
    ReleaseManager,
    ReleaseManagerError,
)

from development_manager.execution.release_testing import (
    ReleaseTestingService,
    ReleaseTestReport,
)

from development_manager.execution.automatic_testing import (
    AutomaticTestingService,
    TestRunState,
)


class ReleaseHealthState(StrEnum):
    HEALTHY = "healthy"
    UNHEALTHY = "unhealthy"
    BLOCKED = "blocked"
    TIMEOUT = "timeout"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class ReleaseHealthReport:
    release_id: str
    state: ReleaseHealthState
    testing: ReleaseTestReport | None = None

    @property
    def healthy(self):
        return self.state == ReleaseHealthState.HEALTHY


class ReleaseHealthCheck:
    def __init__(self, registry, tester):
        if type(registry) is not ReleaseManager:
            raise TypeError("Invalid release registry")

        if type(tester) is not ReleaseTestingService:
            raise TypeError("Invalid testing service")

        self._registry = registry
        self._tester = tester

    async def check(self, release_id, *, owner_context):
        def report(state, testing=None):
            return ReleaseHealthReport(
                release_id=release_id,
                state=state,
                testing=testing,
            )

        try:
            release = self._registry.get_release(
                release_id,
                owner_context=owner_context,
            )

        except ReleaseManagerError:
            return report(ReleaseHealthState.BLOCKED)

        except Exception:
            return report(ReleaseHealthState.ERROR)

        if (
            release is None
            or release.suite_digest != self._tester.suite_digest
        ):
            return report(ReleaseHealthState.BLOCKED)

        try:
            result = await self._tester.run(
                release.receipt,
                release_id,
            )

        except Exception:
            return report(ReleaseHealthState.ERROR)

        if type(result) is not ReleaseTestReport:
            return report(ReleaseHealthState.ERROR)

        if result.state == TestRunState.BLOCKED:
            return report(ReleaseHealthState.BLOCKED, result)

        if (
            result.transaction_id != release.receipt.transaction_id
            or result.revision != release.receipt.revision
            or result.manifest_sha256 != release_id
            or result.suite_digest != release.suite_digest
        ):
            return report(ReleaseHealthState.ERROR)

        if result.state == TestRunState.TIMEOUT:
            return report(ReleaseHealthState.TIMEOUT, result)

        if result.state == TestRunState.FAILED:
            return report(ReleaseHealthState.UNHEALTHY, result)

        if (
            result.successful
            and AutomaticTestingService._classify(
                result.outcome
            ) == TestRunState.PASSED
        ):
            return report(ReleaseHealthState.HEALTHY, result)

        return report(ReleaseHealthState.ERROR, result)
