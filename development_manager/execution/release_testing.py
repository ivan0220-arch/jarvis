from __future__ import annotations

import asyncio
import hashlib
import json

from dataclasses import dataclass

from development_manager.execution.release_validator import (
    ReleaseValidator,
)

from development_manager.execution.memory_apply_backend import (
    MemoryApplyBackend,
)

from development_manager.execution.automatic_testing import (
    AutomaticTestingService,
    SandboxTestBackend,
    SandboxTestRequest,
    SandboxTestFile,
    SandboxTestOutcome,
    TestRunState,
)

from development_manager.execution.code_change_proposal import (
    ChangeOperation,
)

from development_manager.execution.podman_sandbox_backend import (
    PodmanSandboxBackend,
)

from development_manager.execution.sandbox_payload import (
    SandboxPayloadBuilder,
)


@dataclass(frozen=True, slots=True)
class ReleaseTestReport:
    state: TestRunState
    suite_digest: str
    transaction_id: str | None = None
    revision: str | None = None
    manifest_sha256: str | None = None
    outcome: SandboxTestOutcome | None = None

    @property
    def successful(self):
        return self.state == TestRunState.PASSED


def _digest(content):
    return hashlib.sha256(content).hexdigest()


def _protected(path):
    parts = path.casefold().split("/")
    filename = parts[-1]

    return (
        "tests" in parts
        or filename == "conftest.py"
        or filename.startswith("test_")
        or filename.endswith("_test.py")
    )


class ReleaseTestingService:
    def __init__(
        self,
        validator,
        *,
        baseline_revision,
        baseline,
        test_paths,
        backend=None,
        timeout_seconds=600.0,
    ):
        if type(validator) is not ReleaseValidator:
            raise TypeError("Invalid release validator")

        if backend is not None and not isinstance(
            backend, SandboxTestBackend
        ):
            raise TypeError("Invalid sandbox backend")

        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not 0.01 <= timeout_seconds <= 900
        ):
            raise ValueError("Invalid test timeout")

        MemoryApplyBackend(baseline_revision, baseline)

        if (
            type(test_paths) is not tuple
            or not 1 <= len(test_paths) <= 400
            or any(
                not isinstance(path, str)
                or path not in baseline
                or not path.endswith(".py")
                or not (
                    path.split("/")[-1].startswith("test_")
                    or path.endswith("_test.py")
                )
                for path in test_paths
            )
            or len({p.casefold() for p in test_paths}) != len(test_paths)
        ):
            raise ValueError("Invalid trusted tests")

        self._validator = validator
        self._revision = baseline_revision
        self._baseline = dict(baseline)
        self._timeout = float(timeout_seconds)

        suite = {
            "baseline_revision": baseline_revision,
            "test_paths": test_paths,
            "files": [
                (path, _digest(content))
                for path, content in sorted(self._baseline.items())
            ],
        }

        self._suite_digest = _digest(
            json.dumps(
                suite,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        )

        self._backend = (
            PodmanSandboxBackend(
                baseline_revision,
                self._baseline,
                test_paths,
            )
            if backend is None else backend
        )

    @property
    def suite_digest(self):
        return self._suite_digest

    async def run(self, receipt, expected_manifest_sha256):
        try:
            release = self._validator.validate(
                receipt,
                expected_manifest_sha256,
            )
        except Exception:
            return ReleaseTestReport(
                TestRunState.BLOCKED,
                self._suite_digest,
            )

        def report(state, outcome=None):
            return ReleaseTestReport(
                state=state,
                suite_digest=self._suite_digest,
                transaction_id=release.transaction_id,
                revision=release.revision,
                manifest_sha256=release.manifest_sha256,
                outcome=outcome,
            )

        actual = release.as_baseline()

        if not set(self._baseline).issubset(actual):
            return report(TestRunState.BLOCKED)

        changes = []

        for path, content in sorted(actual.items()):
            original = self._baseline.get(path)

            if original == content:
                continue

            if _protected(path):
                return report(TestRunState.BLOCKED)

            operation = (
                ChangeOperation.CREATE
                if original is None
                else ChangeOperation.MODIFY
            )

            changes.append(
                SandboxTestFile(
                    path=path,
                    operation=operation,
                    base_sha256=(
                        _digest(original)
                        if original is not None else None
                    ),
                    content_sha256=_digest(content),
                    content=content,
                )
            )

        if not changes:
            return report(TestRunState.BLOCKED)

        request = SandboxTestRequest(
            baseline_revision=self._revision,
            proposal_digest=release.manifest_sha256,
            patch_digest=release.preflight_digest,
            files=tuple(changes),
        )

        try:
            SandboxPayloadBuilder().build(
                request,
                baseline_revision=self._revision,
                baseline=self._baseline,
            )
        except Exception:
            return report(TestRunState.BLOCKED)

        try:
            async with asyncio.timeout(self._timeout) as timer:
                outcome = await self._backend.run_tests(
                    request,
                    timeout_seconds=self._timeout,
                )

            if timer.expired():
                return report(TestRunState.TIMEOUT)

        except asyncio.CancelledError:
            raise

        except TimeoutError:
            return report(TestRunState.TIMEOUT)

        except Exception:
            return report(TestRunState.ERROR)

        state = AutomaticTestingService._classify(outcome)

        return report(
            state,
            outcome if state != TestRunState.ERROR else None,
        )
