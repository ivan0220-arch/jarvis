from __future__ import annotations

import asyncio
import re

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum

from development_manager.execution.sandbox_diagnostics import (
    SandboxTestDiagnostic,
    MAX_DIAGNOSTICS,
)

from development_manager.execution.code_change_proposal import (
    CodeChangeProposal,
    ChangeOperation,
)

from development_manager.execution.patch_builder import PatchSet

from development_manager.execution.sandbox_workspace import (
    SandboxWorkspace,
    SandboxWorkspaceError,
)


class TestRunState(StrEnum):
    __test__ = False

    PASSED = "passed"
    FAILED = "failed"
    BLOCKED = "blocked"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class SandboxTestFile:
    path: str
    operation: ChangeOperation
    base_sha256: str | None
    content_sha256: str
    content: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class SandboxTestRequest:
    baseline_revision: str
    proposal_digest: str
    patch_digest: str
    files: tuple[SandboxTestFile, ...]


@dataclass(frozen=True, slots=True)
class SandboxTestOutcome:
    exit_code: int
    passed: int
    failed: int
    errors: int
    skipped: int = 0
    diagnostics: tuple[SandboxTestDiagnostic, ...] = ()


class SandboxTestBackend(ABC):
    @abstractmethod
    async def run_tests(
        self,
        request: SandboxTestRequest,
        *,
        timeout_seconds: float,
    ) -> SandboxTestOutcome:
        ...


@dataclass(frozen=True, slots=True)
class AutomaticTestReport:
    state: TestRunState
    baseline_revision: str | None
    proposal_digest: str | None = None
    patch_digest: str | None = None
    outcome: SandboxTestOutcome | None = None

    @property
    def successful(self) -> bool:
        return self.state == TestRunState.PASSED


class AutomaticTestingService:
    def __init__(
        self,
        backend: SandboxTestBackend | None = None,
        *,
        timeout_seconds: float = 600.0,
    ) -> None:
        if backend is not None and not isinstance(
            backend, SandboxTestBackend
        ):
            raise TypeError("Invalid sandbox test backend")

        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not 0.01 <= timeout_seconds <= 900
        ):
            raise ValueError("Invalid test timeout")

        self._backend = backend
        self._timeout = float(timeout_seconds)
        self._workspace = SandboxWorkspace()

    @staticmethod
    def _classify(outcome):
        if (
            type(outcome) is not SandboxTestOutcome
            or type(outcome.diagnostics) is not tuple
            or len(outcome.diagnostics) > MAX_DIAGNOSTICS
            or any(
                type(item) is not SandboxTestDiagnostic
                for item in outcome.diagnostics
            )
        ):
            return TestRunState.ERROR

        values = (
            outcome.exit_code,
            outcome.passed,
            outcome.failed,
            outcome.errors,
            outcome.skipped,
        )

        if any(
            type(value) is not int or not 0 <= value <= 1_000_000
            for value in values
        ):
            return TestRunState.ERROR

        if outcome.exit_code == 1:
            return TestRunState.FAILED

        if outcome.exit_code != 0:
            return TestRunState.ERROR

        if outcome.passed == 0:
            return TestRunState.ERROR

        if outcome.failed or outcome.errors or outcome.skipped:
            return TestRunState.FAILED

        return TestRunState.PASSED

    async def run(
        self, proposal, originals, patch, *, baseline_revision
    ):
        if (
            not isinstance(baseline_revision, str)
            or re.fullmatch(
                r"(?:[a-f0-9]{40}|[a-f0-9]{64})",
                baseline_revision,
            ) is None
        ):
            return AutomaticTestReport(TestRunState.BLOCKED, None)

        try:
            with self._workspace.stage(
                proposal, originals, patch
            ) as workspace:

                if not workspace.verify():
                    raise SandboxWorkspaceError("Workspace changed")

                request = SandboxTestRequest(
                    baseline_revision=baseline_revision,
                    proposal_digest=workspace.proposal_digest,
                    patch_digest=workspace.patch_digest,
                    files=tuple(
                        SandboxTestFile(
                            path=item.path,
                            operation=item.operation,
                            base_sha256=item.base_sha256,
                            content_sha256=item.content_sha256,
                            content=item.content.encode("utf-8"),
                        )
                        for item in proposal.changes
                    ),
                )

                return await self._execute(request)

        except SandboxWorkspaceError:
            return AutomaticTestReport(
                TestRunState.BLOCKED, baseline_revision
            )

        except OSError:
            return AutomaticTestReport(
                TestRunState.ERROR, baseline_revision
            )

    async def _execute(self, request):

        def report(state, outcome=None):
            return AutomaticTestReport(
                state=state,
                baseline_revision=request.baseline_revision,
                proposal_digest=request.proposal_digest,
                patch_digest=request.patch_digest,
                outcome=outcome,
            )

        if self._backend is None:
            return report(TestRunState.UNAVAILABLE)

        try:
            async with asyncio.timeout(self._timeout) as timer:
                outcome = await self._backend.run_tests(
                    request, timeout_seconds=self._timeout
                )

            if timer.expired():
                return report(TestRunState.TIMEOUT)

        except asyncio.CancelledError:
            raise

        except TimeoutError:
            return report(TestRunState.TIMEOUT)

        except Exception:
            return report(TestRunState.ERROR)

        state = self._classify(outcome)

        return report(
            state,
            outcome if state != TestRunState.ERROR else None,
        )
