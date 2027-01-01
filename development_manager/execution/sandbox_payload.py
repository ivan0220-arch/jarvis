import base64
import hashlib
import json
import re

from development_manager.execution.automatic_testing import (
    SandboxTestRequest,
    SandboxTestFile,
)

from development_manager.execution.code_change_proposal import (
    ChangeOperation,
    validate_change_path,
)


class SandboxPayloadError(ValueError):
    pass


class SandboxPayloadBuilder:
    MAX_FILES = 1200
    MAX_FILE_BYTES = 512 * 1024
    MAX_SOURCE_BYTES = 5 * 1024 * 1024
    MAX_PAYLOAD_BYTES = 8 * 1024 * 1024

    @staticmethod
    def _digest(content):
        return hashlib.sha256(content).hexdigest()

    def _validate_file(self, path, content):
        validate_change_path(path)

        if type(content) is not bytes:
            raise SandboxPayloadError("Invalid file content")

        if len(content) > self.MAX_FILE_BYTES:
            raise SandboxPayloadError("File size limit exceeded")

    def build(self, request, *, baseline_revision, baseline):
        if type(request) is not SandboxTestRequest:
            raise SandboxPayloadError("Invalid request")

        if (
            not isinstance(baseline_revision, str)
            or not re.fullmatch(
                r"(?:[a-f0-9]{40}|[a-f0-9]{64})",
                baseline_revision,
            )
            or request.baseline_revision != baseline_revision
        ):
            raise SandboxPayloadError("Baseline revision mismatch")

        for digest in (
            request.proposal_digest,
            request.patch_digest,
        ):
            if not isinstance(digest, str) or not re.fullmatch(
                r"[a-f0-9]{64}", digest
            ):
                raise SandboxPayloadError("Invalid digest")

        if type(baseline) is not dict:
            raise SandboxPayloadError("Invalid baseline")

        if len(baseline) > self.MAX_FILES:
            raise SandboxPayloadError("Too many baseline files")

        files = dict(baseline)

        for path, content in files.items():
            self._validate_file(path, content)

        if sum(map(len, files.values())) > self.MAX_SOURCE_BYTES:
            raise SandboxPayloadError("Baseline size exceeded")

        if type(request.files) is not tuple or not request.files:
            raise SandboxPayloadError("Invalid changes")

        seen = set()

        for item in request.files:
            if type(item) is not SandboxTestFile:
                raise SandboxPayloadError("Invalid change")

            self._validate_file(item.path, item.content)

            normalized = item.path.casefold()

            if normalized in seen:
                raise SandboxPayloadError("Duplicate change")

            seen.add(normalized)

            if self._digest(item.content) != item.content_sha256:
                raise SandboxPayloadError("Content hash mismatch")

            if item.operation is ChangeOperation.CREATE:
                if item.path in files or item.base_sha256 is not None:
                    raise SandboxPayloadError("Invalid creation")

            elif item.operation is ChangeOperation.MODIFY:
                original = files.get(item.path)

                if original is None:
                    raise SandboxPayloadError("Missing original")

                if self._digest(original) != item.base_sha256:
                    raise SandboxPayloadError("Original hash mismatch")

            else:
                raise SandboxPayloadError("Unsupported operation")

            files[item.path] = item.content

        paths = {path.casefold() for path in files}

        if len(paths) != len(files):
            raise SandboxPayloadError("Case-insensitive path collision")

        for path in paths:
            parts = path.split("/")

            for i in range(1, len(parts)):
                if "/".join(parts[:i]) in paths:
                    raise SandboxPayloadError("Path collision")

        if len(files) > self.MAX_FILES:
            raise SandboxPayloadError("File count exceeded")

        if sum(map(len, files.values())) > self.MAX_SOURCE_BYTES:
            raise SandboxPayloadError("Source size exceeded")

        payload = {
            "baseline_revision": baseline_revision,
            "proposal_digest": request.proposal_digest,
            "patch_digest": request.patch_digest,
            "files": [
                {
                    "path": path,
                    "sha256": self._digest(content),
                    "content": base64.b64encode(content).decode("ascii"),
                }
                for path, content in sorted(files.items())
            ],
        }

        encoded = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")

        if len(encoded) > self.MAX_PAYLOAD_BYTES:
            raise SandboxPayloadError("Payload size exceeded")

        return encoded
