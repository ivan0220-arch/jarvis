import base64
import hashlib
import json

from development_manager.execution.automatic_testing import (
    SandboxTestRequest,
    SandboxTestFile,
)
from development_manager.execution.code_change_proposal import (
    ChangeOperation,
    validate_change_path,
)
from development_manager.execution.linux_worker_protocol import (
    canonical,
    unique_pairs,
)
from development_manager.execution.podman_sandbox_backend import (
    PodmanSandboxBackend,
)
from development_manager.execution.sandbox_payload import (
    SandboxPayloadBuilder,
)
from development_manager.execution.sandbox_process_runner import (
    SandboxProcessRunner,
)
from development_manager.execution.sandbox_pytest_program import (
    PYTEST_IMAGE,
    SANDBOX_PYTEST_PROGRAM,
)


MAX_PYTEST_REQUEST = 8 * 1024 * 1024


class LinuxPytestSuiteError(ValueError):
    pass


class LinuxPytestSuite:
    def __init__(self, revision, baseline, test_paths):
        if (
            type(baseline) is not dict
            or not 1 <= len(baseline) <= SandboxPayloadBuilder.MAX_FILES
        ):
            raise LinuxPytestSuiteError("Invalid baseline")

        for path, content in baseline.items():
            validate_change_path(path)

            if (
                type(content) is not bytes
                or len(content) > SandboxPayloadBuilder.MAX_FILE_BYTES
            ):
                raise LinuxPytestSuiteError("Invalid baseline file")

        if sum(map(len, baseline.values())) > SandboxPayloadBuilder.MAX_SOURCE_BYTES:
            raise LinuxPytestSuiteError("Baseline size exceeded")

        self._revision = revision
        self._baseline = dict(baseline)
        self._test_paths = test_paths

        self._validator = PodmanSandboxBackend(
            revision, self._baseline, test_paths
        )

        manifest = {
            "version": 1,
            "revision": revision,
            "image": PYTEST_IMAGE,
            "program_sha256": hashlib.sha256(
                SANDBOX_PYTEST_PROGRAM.encode("utf-8")
            ).hexdigest(),
            "files": [
                {
                    "path": path,
                    "sha256": hashlib.sha256(content).hexdigest(),
                }
                for path, content in sorted(self._baseline.items())
            ],
            "test_paths": list(test_paths),
        }

        self._digest = hashlib.sha256(
            canonical(manifest)
        ).hexdigest()

    @property
    def revision(self):
        return self._revision

    @property
    def digest(self):
        return self._digest

    def learning_context(self):
        from development_manager.execution.testing_source_snapshot import (
            TestSourceSnapshot,
        )

        return (
            TestSourceSnapshot(dict(self._baseline)),
            tuple(self._test_paths),
        )

    def backend(self, runner):
        if (
            type(runner) is not SandboxProcessRunner
            or runner.command_builder.image != PYTEST_IMAGE
        ):
            raise LinuxPytestSuiteError("Untrusted test runner")

        return PodmanSandboxBackend(
            self._revision,
            self._baseline,
            self._test_paths,
            runner=runner,
        )

    def parse_report(self, raw):
        from development_manager.execution.sandbox_process_runner import SandboxProcessResult

        if type(raw) is not bytes or not 1 <= len(raw) <= 32768:
            raise LinuxPytestSuiteError("Invalid report size")

        return self._validator._parse_result(
            SandboxProcessResult(0, raw),
            self._validator._trusted_ids,
        )

    def encode(self, request):
        self._validator.prepare_payload(request)

        data = {
            "version": 1,
            "suite_digest": self._digest,
            "baseline_revision": request.baseline_revision,
            "proposal_digest": request.proposal_digest,
            "patch_digest": request.patch_digest,
            "files": [
                {
                    "path": item.path,
                    "operation": item.operation.value,
                    "base_sha256": item.base_sha256,
                    "content_sha256": item.content_sha256,
                    "content": base64.b64encode(
                        item.content
                    ).decode("ascii"),
                }
                for item in request.files
            ],
        }

        raw = canonical(data)

        if len(raw) > MAX_PYTEST_REQUEST:
            raise LinuxPytestSuiteError("Request size exceeded")

        return raw

    def decode(self, raw):
        if (
            type(raw) is not bytes
            or len(raw) > MAX_PYTEST_REQUEST
        ):
            raise LinuxPytestSuiteError("Invalid request payload")

        try:
            data = json.loads(
                raw, object_pairs_hook=unique_pairs
            )

            if (
                type(data) is not dict
                or set(data) != {
                    "version", "suite_digest",
                    "baseline_revision", "proposal_digest",
                    "patch_digest", "files",
                }
                or type(data["version"]) is not int
                or data["version"] != 1
                or data["suite_digest"] != self._digest
                or type(data["files"]) is not list
                or not 1 <= len(data["files"]) <= SandboxPayloadBuilder.MAX_FILES
            ):
                raise LinuxPytestSuiteError("Suite identity mismatch")

            files = []

            for item in data["files"]:
                if type(item) is not dict or set(item) != {
                    "path", "operation", "base_sha256",
                    "content_sha256", "content",
                }:
                    raise LinuxPytestSuiteError("Invalid change")

                files.append(
                    SandboxTestFile(
                        path=item["path"],
                        operation=ChangeOperation(item["operation"]),
                        base_sha256=item["base_sha256"],
                        content_sha256=item["content_sha256"],
                        content=base64.b64decode(
                            item["content"], validate=True
                        ),
                    )
                )

            request = SandboxTestRequest(
                baseline_revision=data["baseline_revision"],
                proposal_digest=data["proposal_digest"],
                patch_digest=data["patch_digest"],
                files=tuple(files),
            )

            if self.encode(request) != raw:
                raise LinuxPytestSuiteError("Noncanonical request")

            return request

        except (ValueError, TypeError, KeyError, RecursionError):
            raise LinuxPytestSuiteError(
                "Test request rejected"
            ) from None

    def matches_snapshot(self, snapshot):
        from development_manager.execution.testing_source_snapshot import (
            TestSourceSnapshot,
        )

        return (
            type(snapshot) is TestSourceSnapshot
            and dict(snapshot.files) == self._baseline
        )

    def encode_baseline(self, path, node_ids):
        if (
            type(path) is not str
            or path not in self._test_paths
            or type(node_ids) is not tuple
            or not 1 <= len(node_ids) <= 20000
        ):
            raise LinuxPytestSuiteError("Invalid baseline selection")

        for node in node_ids:
            if (
                type(node) is not str
                or not node.startswith(path + "::")
                or len(node) <= len(path) + 2
                or len(node) > 4096
                or any(ord(char) < 32 or ord(char) == 127 for char in node)
            ):
                raise LinuxPytestSuiteError("Invalid test case")

        if len(set(node_ids)) != len(node_ids):
            raise LinuxPytestSuiteError("Duplicate test cases")

        raw = canonical({
            "version": 2,
            "kind": "baseline",
            "suite_digest": self.baseline_digest,
            "path": path,
            "node_ids": list(node_ids),
        })

        if len(raw) > MAX_PYTEST_REQUEST:
            raise LinuxPytestSuiteError("Request size exceeded")

        return raw

    def decode_baseline(self, raw):
        if (
            type(raw) is not bytes
            or not 1 <= len(raw) <= MAX_PYTEST_REQUEST
        ):
            raise LinuxPytestSuiteError("Invalid baseline request")

        try:
            data = json.loads(
                raw, object_pairs_hook=unique_pairs
            )

            if (
                type(data) is not dict
                or set(data) != {
                    "version", "kind", "suite_digest",
                    "path", "node_ids",
                }
                or type(data["version"]) is not int
                or data["version"] != 2
                or data["kind"] != "baseline"
                or data["suite_digest"] != self.baseline_digest
                or type(data["node_ids"]) is not list
            ):
                raise LinuxPytestSuiteError("Invalid baseline identity")

            path = data["path"]
            nodes = tuple(data["node_ids"])

            if self.encode_baseline(path, nodes) != raw:
                raise LinuxPytestSuiteError("Noncanonical baseline request")

            return path, nodes

        except (ValueError, TypeError, KeyError, RecursionError):
            raise LinuxPytestSuiteError(
                "Baseline request rejected"
            ) from None

    @property
    def baseline_digest(self):
        from development_manager.execution.sandbox_pytest_program import (
            SANDBOX_BASELINE_PYTEST_PROGRAM,
        )

        return hashlib.sha256(canonical({
            "suite_digest": self._digest,
            "program_sha256": hashlib.sha256(
                SANDBOX_BASELINE_PYTEST_PROGRAM.encode()
            ).hexdigest(),
        })).hexdigest()

    def prepare_baseline_payload(self, path, node_ids):
        from development_manager.execution.testing_source_snapshot import (
            TestSourceSnapshot,
        )

        self.encode_baseline(path, node_ids)

        snapshot = TestSourceSnapshot(self._baseline)

        payload = canonical({
            "files": [
                {
                    "path": name,
                    "sha256": hashlib.sha256(content).hexdigest(),
                    "content": base64.b64encode(content).decode("ascii"),
                }
                for name, content in snapshot.files
            ],
            "test_paths": [path],
            "node_ids": list(node_ids),
        })

        if len(payload) > SandboxPayloadBuilder.MAX_PAYLOAD_BYTES:
            raise LinuxPytestSuiteError("Baseline payload too large")

        return payload

    async def run_baseline(self, runner, path, node_ids, *, timeout_seconds):
        from development_manager.execution.sandbox_pytest_program import (
            SANDBOX_BASELINE_PYTEST_PROGRAM,
        )

        backend = self.backend(runner)
        payload = self.prepare_baseline_payload(path, node_ids)

        result = await runner.run(
            SANDBOX_BASELINE_PYTEST_PROGRAM,
            payload,
            timeout_seconds=timeout_seconds,
        )

        return backend._parse_result(result, backend._trusted_ids)
