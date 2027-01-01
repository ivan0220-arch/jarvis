import hashlib
import json
import pytest

from development_manager.execution.automatic_testing import (
    SandboxTestRequest,
    SandboxTestFile,
)
from development_manager.execution.code_change_proposal import ChangeOperation
from development_manager.execution.linux_pytest_suite import (
    LinuxPytestSuite,
    LinuxPytestSuiteError,
)
from development_manager.execution.linux_worker_protocol import canonical

REVISION = "a" * 40
PATH = "jarvis/example.py"
TEST = "jarvis/tests/test_example.py"
OTHER_TEST = "jarvis/tests/test_other.py"


def baseline():
    return {
        PATH: b"value = 1\n",
        TEST: b"def test_value():\n    assert True\n",
        OTHER_TEST: b"def test_other():\n    assert True\n",
    }


def digest(content):
    return hashlib.sha256(content).hexdigest()


def request():
    content = b"value = 42\n"

    return SandboxTestRequest(
        baseline_revision=REVISION,
        proposal_digest="b" * 64,
        patch_digest="c" * 64,
        files=(
            SandboxTestFile(
                path=PATH,
                operation=ChangeOperation.MODIFY,
                base_sha256=digest(baseline()[PATH]),
                content_sha256=digest(content),
                content=content,
            ),
        ),
    )


@pytest.fixture
def suite():
    return LinuxPytestSuite(
        REVISION, baseline(), (TEST,)
    )


def test_request_roundtrip(suite):
    original = request()
    raw = suite.encode(original)

    assert suite.decode(raw) == original
    assert suite.encode(suite.decode(raw)) == raw


def test_changed_baseline(suite):
    files = baseline()
    files[PATH] = b"value = 99\n"

    other = LinuxPytestSuite(REVISION, files, (TEST,))

    assert other.digest != suite.digest

    with pytest.raises(LinuxPytestSuiteError):
        other.decode(suite.encode(request()))


def test_changed_test_selection(suite):
    other = LinuxPytestSuite(
        REVISION, baseline(), (OTHER_TEST,)
    )

    with pytest.raises(LinuxPytestSuiteError):
        other.decode(suite.encode(request()))


def test_changed_revision(suite):
    other = LinuxPytestSuite(
        "d" * 40, baseline(), (TEST,)
    )

    with pytest.raises(LinuxPytestSuiteError):
        other.decode(suite.encode(request()))


def test_baseline_copy():
    files = baseline()
    suite = LinuxPytestSuite(REVISION, files, (TEST,))
    raw = suite.encode(request())

    files[PATH] = b"value = 99\n"

    assert suite.decode(raw) == request()


def test_trusted_test_cannot_be_modified(suite):
    content = b"def test_value():\n    assert True\n"

    altered = SandboxTestRequest(
        baseline_revision=REVISION,
        proposal_digest="b" * 64,
        patch_digest="c" * 64,
        files=(
            SandboxTestFile(
                path=TEST,
                operation=ChangeOperation.MODIFY,
                base_sha256=digest(baseline()[TEST]),
                content_sha256=digest(content),
                content=content,
            ),
        ),
    )

    with pytest.raises(ValueError):
        suite.encode(altered)


@pytest.mark.parametrize("change", [
    "digest",
    "content",
    "operation",
    "extra",
    "duplicate",
    "noncanonical",
])
def test_invalid_payload(suite, change):
    raw = suite.encode(request())
    data = json.loads(raw)

    if change == "digest":
        data["suite_digest"] = "0" * 64
    elif change == "content":
        data["files"][0]["content"] = "YWJj"
    elif change == "operation":
        data["files"][0]["operation"] = "delete"
    elif change == "extra":
        data["command"] = "ls"

    if change == "duplicate":
        raw = raw.replace(
            b'"version":1', b'"version":1,"version":1'
        )
    elif change == "noncanonical":
        raw = json.dumps(data).encode()
    else:
        raw = canonical(data)

    with pytest.raises(LinuxPytestSuiteError):
        suite.decode(raw)


from development_manager.execution.sandbox_process_runner import SandboxProcessRunner
from development_manager.execution.podman_sandbox_command import PodmanSandboxCommand
from development_manager.execution.sandbox_pytest_program import PYTEST_IMAGE


def test_wrong_image_rejected(suite):
    runner = SandboxProcessRunner(
        PodmanSandboxCommand()
    )

    with pytest.raises(LinuxPytestSuiteError):
        suite.backend(runner)


def test_approved_image_accepted(suite):
    runner = SandboxProcessRunner(
        PodmanSandboxCommand(image=PYTEST_IMAGE)
    )

    backend = suite.backend(runner)

    assert backend.prepare_payload(request())


@pytest.mark.parametrize("path", [
    "jarvis/test_injected.py",
    "jarvis/injected_test.py",
    "jarvis/conftest.py",
    "jarvis/tests/helper.py",
    "jarvis/pytest.ini",
    "jarvis/pyproject.toml",
    "jarvis/setup.cfg",
    "jarvis/tox.ini",
])
def test_protected_files(suite, path):
    content = b"# injected\n"

    altered = SandboxTestRequest(
        baseline_revision=REVISION,
        proposal_digest="b" * 64,
        patch_digest="c" * 64,
        files=(
            SandboxTestFile(
                path=path,
                operation=ChangeOperation.CREATE,
                base_sha256=None,
                content_sha256=digest(content),
                content=content,
            ),
        ),
    )

    with pytest.raises(ValueError):
        suite.encode(altered)
