import json
import re

from development_manager.execution.sandbox_diagnostics import (
    parse_diagnostics,
    trusted_test_ids,
)

from development_manager.execution.automatic_testing import (
    SandboxTestBackend,
    SandboxTestOutcome,
)

from development_manager.execution.sandbox_payload import (
    SandboxPayloadBuilder,
    SandboxPayloadError,
)

from development_manager.execution.sandbox_process_runner import (
    SandboxProcessRunner,
    SandboxExecutionError,
    SandboxProcessResult,
)

from development_manager.execution.podman_sandbox_command import (
    PodmanSandboxCommand,
)

from development_manager.execution.sandbox_pytest_program import (
    PYTEST_IMAGE,
    SANDBOX_PYTEST_PROGRAM,
)


class PodmanSandboxBackend(SandboxTestBackend):
    def __init__(
        self, baseline_revision, baseline, test_paths, *, runner=None
    ):
        if not isinstance(baseline_revision, str) or not re.fullmatch(
            r"(?:[a-f0-9]{40}|[a-f0-9]{64})", baseline_revision
        ):
            raise ValueError("Invalid baseline revision")

        if type(baseline) is not dict:
            raise TypeError("Invalid baseline")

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
            or len({path.casefold() for path in test_paths})
            != len(test_paths)
        ):
            raise ValueError("Invalid trusted tests")

        self._revision = baseline_revision
        self._baseline = dict(baseline)
        self._test_paths = test_paths
        self._trusted_ids = trusted_test_ids(
            self._baseline, self._test_paths
        )
        self._payload = SandboxPayloadBuilder()

        self._runner = (
            SandboxProcessRunner(
                PodmanSandboxCommand(image=PYTEST_IMAGE)
            )
            if runner is None else runner
        )

        if type(self._runner) is not SandboxProcessRunner:
            raise TypeError("Invalid sandbox runner")

    @staticmethod
    def _parse_result(result, trusted_ids=frozenset()):
        if (
            type(result) is not SandboxProcessResult
            or result.exit_code != 0
            or type(result.output) is not bytes
        ):
            raise SandboxExecutionError("Sandbox execution failed")

        try:
            def unique_report_pairs(pairs):
                data = {}

                for key, value in pairs:
                    if key in data:
                        raise ValueError("Duplicate report key")
                    data[key] = value

                return data

            report = json.loads(
                result.output,
                object_pairs_hook=unique_report_pairs,
            )
        except (ValueError, UnicodeError):
            raise SandboxExecutionError("Invalid report") from None

        keys = (
            "exit_code", "passed", "failed", "errors", "skipped"
        )

        if (
            type(report) is not dict
            or report.get("status") != "tested"
            or set(report) not in (
                {"status", *keys},
                {"status", *keys, "diagnostics"},
            )
            or any(
                type(report.get(key)) is not int
                or not 0 <= report[key] <= 1_000_000
                for key in keys
            )
            or report["exit_code"] > 5
        ):
            raise SandboxExecutionError("Invalid test statistics")

        if (
            report["exit_code"] == 0
            and (report["failed"] or report["errors"])
        ):
            raise SandboxExecutionError(
                "Inconsistent test statistics"
            )

        try:
            diagnostics = parse_diagnostics(
                report.get("diagnostics", []),
                trusted_ids,
            )
        except ValueError:
            raise SandboxExecutionError(
                "Invalid test diagnostics"
            ) from None

        return SandboxTestOutcome(
            **{key: report[key] for key in keys},
            diagnostics=diagnostics,
        )

    def prepare_payload(self, request):
        payload = json.loads(
            self._payload.build(
                request,
                baseline_revision=self._revision,
                baseline=self._baseline,
            )
        )

        for item in request.files:
            path = item.path.casefold()
            parts = path.split("/")
            filename = parts[-1]

            if (
                "tests" in parts
                or filename == "conftest.py"
                or filename.startswith("test_")
                or filename.endswith("_test.py")
                or path in {
                    test.casefold() for test in self._test_paths
                }
                or filename in {
                    "pytest.ini",
                    ".pytest.ini",
                    "pyproject.toml",
                    "setup.cfg",
                    "tox.ini",
                    ".jarvis-pytest.ini",
                    ".jarvis-report.xml",
                }
            ):
                raise SandboxPayloadError(
                    "Trusted tests cannot be changed"
                )

        payload["test_paths"] = list(self._test_paths)

        return json.dumps(
            payload, separators=(",", ":")
        ).encode()

    async def run_tests(self, request, *, timeout_seconds):
        payload = self.prepare_payload(request)

        result = await self._runner.run(
            SANDBOX_PYTEST_PROGRAM,
            payload,
            timeout_seconds=timeout_seconds,
        )

        return self._parse_result(result, self._trusted_ids)
