import hashlib
import json

from dataclasses import replace

import pytest

from development_manager.execution.automatic_testing import (
    SandboxTestRequest,
    SandboxTestFile,
)
from development_manager.execution.code_change_proposal import (
    ChangeOperation,
)
from development_manager.execution.podman_sandbox_backend import (
    PodmanSandboxBackend,
)
from development_manager.execution.sandbox_payload import (
    SandboxPayloadError,
)
from development_manager.execution.sandbox_process_runner import (
    SandboxProcessRunner,
    SandboxProcessResult,
    SandboxExecutionError,
)


REV = "a" * 40
PATH = "jarvis/example.py"
TEST = "development_manager/tests/test_probe.py"

BASELINE = {
    PATH: b"x = 1\n",
    TEST: b"def test_probe():\n    assert True\n",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def request(path=PATH):
    content = b"x = 2\n"

    return SandboxTestRequest(
        REV, "b" * 64, "c" * 64,
        (
            SandboxTestFile(
                path=path,
                operation=ChangeOperation.MODIFY,
                base_sha256=digest(BASELINE[path]),
                content_sha256=digest(content),
                content=content,
            ),
        ),
    )


def report(**updates):
    data = {
        "status": "tested",
        "exit_code": 0,
        "passed": 1,
        "failed": 0,
        "errors": 0,
        "skipped": 0,
    }
    data.update(updates)

    return SandboxProcessResult(
        0, json.dumps(data).encode()
    )


def make_backend(monkeypatch, result=None, baseline=None):
    runner = SandboxProcessRunner()
    calls = []

    async def execute(program, payload, *, timeout_seconds):
        calls.append(json.loads(payload))
        return report() if result is None else result

    monkeypatch.setattr(runner, "run", execute)

    backend = PodmanSandboxBackend(
        REV,
        BASELINE if baseline is None else baseline,
        (TEST,),
        runner=runner,
    )

    return backend, calls


async def test_passed(monkeypatch):
    backend, calls = make_backend(monkeypatch)

    result = await backend.run_tests(
        request(), timeout_seconds=30
    )

    assert result.passed == 1
    assert result.exit_code == 0
    assert calls[0]["test_paths"] == [TEST]


async def test_failed(monkeypatch):
    backend, _ = make_backend(
        monkeypatch,
        report(exit_code=1, passed=0, failed=1),
    )

    result = await backend.run_tests(
        request(), timeout_seconds=30
    )

    assert result.failed == 1
    assert result.exit_code == 1


async def test_trusted_test_change_blocked(monkeypatch):
    backend, calls = make_backend(monkeypatch)

    with pytest.raises(SandboxPayloadError):
        await backend.run_tests(
            request(TEST), timeout_seconds=30
        )

    assert not calls


async def test_wrong_revision(monkeypatch):
    backend, calls = make_backend(monkeypatch)

    req = replace(request(), baseline_revision="d" * 40)

    with pytest.raises(SandboxPayloadError):
        await backend.run_tests(req, timeout_seconds=30)

    assert not calls


async def test_baseline_copy(monkeypatch):
    baseline = dict(BASELINE)
    backend, _ = make_backend(monkeypatch, baseline=baseline)
    baseline.clear()

    result = await backend.run_tests(
        request(), timeout_seconds=30
    )

    assert result.passed == 1


@pytest.mark.parametrize("paths", [
    (),
    [TEST],
    (PATH,),
    (TEST, TEST),
    ("jarvis/test_missing.py",),
])
def test_invalid_test_selection(paths):
    with pytest.raises(ValueError):
        PodmanSandboxBackend(REV, BASELINE, paths)


@pytest.mark.parametrize("result", [
    SandboxProcessResult(1, b""),
    SandboxProcessResult(0, b"invalid JSON"),
    report(status="error"),
    report(passed=True),
    report(passed=-1),
    report(exit_code=6),
    report(extra="invalid"),
    SandboxProcessResult(0, b'{"status":"tested"}'),
])
def test_invalid_report(result):
    with pytest.raises(SandboxExecutionError):
        PodmanSandboxBackend._parse_result(result)


async def test_timeout_propagates(monkeypatch):
    runner = SandboxProcessRunner()

    async def execute(*args, **kwargs):
        raise TimeoutError

    monkeypatch.setattr(runner, "run", execute)

    backend = PodmanSandboxBackend(
        REV, BASELINE, (TEST,), runner=runner
    )

    with pytest.raises(TimeoutError):
        await backend.run_tests(
            request(), timeout_seconds=30
        )


@pytest.mark.parametrize("result", [
    report(exit_code=0, failed=1),
    report(exit_code=0, errors=1),
    SandboxProcessResult(
        0,
        report().output.replace(
            b'"passed": 1',
            b'"passed": 1, "passed": 999',
        ),
    ),
    SandboxProcessResult(
        0,
        report().output.replace(
            b'"exit_code": 0',
            b'"exit_code": 1, "exit_code": 0',
        ),
    ),
])
def test_inconsistent_report_rejected(result):
    with pytest.raises(SandboxExecutionError):
        PodmanSandboxBackend._parse_result(result)
