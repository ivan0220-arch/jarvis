import base64
import hashlib
import json

from dataclasses import replace

import pytest

from development_manager.execution.automatic_testing import (
    SandboxTestFile,
    SandboxTestRequest,
)

from development_manager.execution.code_change_proposal import (
    ChangeOperation,
    CodeProposalError,
)

from development_manager.execution.sandbox_payload import (
    SandboxPayloadBuilder,
    SandboxPayloadError,
)


REVISION = "a" * 40


def digest(content):
    return hashlib.sha256(content).hexdigest()


def change(path="jarvis/example.py", content=b"x = 2\n",
           original=b"x = 1\n"):

    operation = (
        ChangeOperation.CREATE
        if original is None else ChangeOperation.MODIFY
    )

    return SandboxTestFile(
        path=path,
        operation=operation,
        base_sha256=None if original is None else digest(original),
        content_sha256=digest(content),
        content=content,
    )


def request(*files):
    return SandboxTestRequest(
        baseline_revision=REVISION,
        proposal_digest="b" * 64,
        patch_digest="c" * 64,
        files=files,
    )


def build(req, baseline):
    return SandboxPayloadBuilder().build(
        req,
        baseline_revision=REVISION,
        baseline=baseline,
    )


def test_modify_and_preserve_original():
    baseline = {"jarvis/example.py": b"x = 1\n"}

    payload = json.loads(build(request(change()), baseline))

    assert baseline["jarvis/example.py"] == b"x = 1\n"
    assert base64.b64decode(
        payload["files"][0]["content"]
    ) == b"x = 2\n"

    assert payload["baseline_revision"] == REVISION


def test_create_file():
    item = change(original=None)
    payload = json.loads(build(request(item), {}))

    assert payload["files"][0]["path"] == item.path


def test_preserves_other_files():
    baseline = {
        "jarvis/example.py": b"x = 1\n",
        "jarvis/other.py": b"pass\n",
    }

    payload = json.loads(build(request(change()), baseline))

    assert len(payload["files"]) == 2


def test_deterministic_payload():
    baseline = {"jarvis/example.py": b"x = 1\n"}
    req = request(change())

    assert build(req, baseline) == build(req, baseline)


def test_missing_original():
    with pytest.raises(SandboxPayloadError):
        build(request(change()), {})


def test_original_hash_mismatch():
    with pytest.raises(SandboxPayloadError):
        build(
            request(change()),
            {"jarvis/example.py": b"wrong"},
        )


def test_content_hash_mismatch():
    item = replace(change(), content_sha256="0" * 64)

    with pytest.raises(SandboxPayloadError):
        build(
            request(item),
            {"jarvis/example.py": b"x = 1\n"},
        )


def test_create_existing_file():
    with pytest.raises(SandboxPayloadError):
        build(
            request(change(original=None)),
            {"jarvis/example.py": b"x = 1\n"},
        )


def test_duplicate_changes():
    with pytest.raises(SandboxPayloadError):
        build(
            request(change(), change()),
            {"jarvis/example.py": b"x = 1\n"},
        )


def test_revision_mismatch():
    req = replace(
        request(change()),
        baseline_revision="d" * 40,
    )

    with pytest.raises(SandboxPayloadError):
        build(req, {})


@pytest.mark.parametrize("path", [
    "../evil.py",
    "jarvis/../evil.py",
    "jarvis/.env",
    "C:/Windows/evil.py",
])
def test_invalid_paths(path):
    with pytest.raises((SandboxPayloadError, CodeProposalError)):
        build(request(change(path=path)), {})


def test_file_size_limit():
    builder = SandboxPayloadBuilder()
    builder.MAX_FILE_BYTES = 4

    with pytest.raises(SandboxPayloadError):
        builder.build(
            request(change(original=None)),
            baseline_revision=REVISION,
            baseline={},
        )
