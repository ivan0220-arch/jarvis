import asyncio
import json
import subprocess
import sys

import pytest

from development_manager.execution.linux_worker_probe import (
    LinuxWorkerProbe,
    LinuxWorkerReport,
    LinuxWorkerState,
)

from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerJob,
    LinuxWorkerOperation,
    LinuxWorkerJobState,
)

from development_manager.execution.linux_worker_service import (
    LinuxWorkerService,
    SYNTAX_PROGRAM,
)

from development_manager.execution.sandbox_process_runner import (
    SandboxProcessRunner,
    SandboxProcessResult,
    SandboxExecutionError,
)


def job(source=b"value = 42"):
    return LinuxWorkerJob(
        LinuxWorkerOperation.SYNTAX_CHECK,
        source,
    )


@pytest.fixture
def configure(monkeypatch):
    def setup(
        *, health=LinuxWorkerState.READY,
        changes=None, error=None, exit_code=0,
    ):
        worker = LinuxWorkerService()
        calls = []

        async def check(self):
            assert self._runner is worker._runner
            calls.append("health")
            return LinuxWorkerReport(health)

        async def run(self, program, payload, *, timeout_seconds):
            assert program == SYNTAX_PROGRAM

            calls.append("execute")

            await asyncio.sleep(0.01)

            if error is not None:
                raise error

            request = json.loads(payload)

            data = {
                "version": 1,
                "job_id": request["job_id"],
                "job_digest": request["job_digest"],
                "state": "passed",
                "line": None,
                "column": None,
            }

            data.update(changes or {})

            return SandboxProcessResult(
                exit_code,
                json.dumps(data).encode(),
            )

        monkeypatch.setattr(LinuxWorkerProbe, "check", check)
        monkeypatch.setattr(SandboxProcessRunner, "run", run)

        return worker, calls

    return setup


async def test_success(configure):
    worker, calls = configure()

    request = job()
    result = await worker.execute(request)

    assert result.successful
    assert result.job_id == request.job_id
    assert calls == ["health", "execute"]


async def test_syntax_failure(configure):
    worker, _ = configure(
        changes={"state": "failed", "line": 1, "column": 8}
    )

    result = await worker.execute(job(b"value ="))

    assert result.state == LinuxWorkerJobState.FAILED
    assert result.line == 1


@pytest.mark.parametrize("health,expected", [
    (LinuxWorkerState.UNSAFE, LinuxWorkerJobState.BLOCKED),
    (LinuxWorkerState.UNAVAILABLE, LinuxWorkerJobState.UNAVAILABLE),
    (LinuxWorkerState.TIMEOUT, LinuxWorkerJobState.TIMEOUT),
    (LinuxWorkerState.ERROR, LinuxWorkerJobState.ERROR),
])
async def test_health_gate(configure, health, expected):
    worker, calls = configure(health=health)

    assert (await worker.execute(job())).state == expected
    assert calls == ["health"]


@pytest.mark.parametrize("error,expected", [
    (TimeoutError(), LinuxWorkerJobState.TIMEOUT),
    (OSError("Unavailable"), LinuxWorkerJobState.UNAVAILABLE),
    (SandboxExecutionError("Cleanup failed"), LinuxWorkerJobState.ERROR),
])
async def test_execution_failure(configure, error, expected):
    worker, _ = configure(error=error)

    assert (await worker.execute(job())).state == expected


async def test_wrong_response_digest(configure):
    worker, _ = configure(
        changes={"job_digest": "0" * 64}
    )

    assert (await worker.execute(job())).state == LinuxWorkerJobState.ERROR


async def test_nonzero_exit(configure):
    worker, _ = configure(exit_code=2)

    assert (await worker.execute(job())).state == LinuxWorkerJobState.ERROR


async def test_cancellation(configure):
    worker, _ = configure(error=asyncio.CancelledError())

    with pytest.raises(asyncio.CancelledError):
        await worker.execute(job())


async def test_serial_execution(configure):
    worker, calls = configure()

    results = await asyncio.gather(
        worker.execute(job(b"a = 1")),
        worker.execute(job(b"b = 2")),
    )

    assert all(result.successful for result in results)
    assert calls == [
        "health", "execute",
        "health", "execute",
    ]


def test_fixed_program_rejects_tampering():
    request = job()

    data = json.loads(request.serialize())
    data["payload_sha256"] = "0" * 64

    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", SYNTAX_PROGRAM],
        input=json.dumps(data).encode(),
        capture_output=True,
        timeout=10,
    )

    assert result.returncode == 2


def test_source_not_executed():
    request = job(
        b"raise RuntimeError('SOURCE WAS EXECUTED')"
    )

    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", SYNTAX_PROGRAM],
        input=request.serialize(),
        capture_output=True,
        timeout=10,
    )

    assert result.returncode == 0
    assert json.loads(result.stdout)["state"] == "passed"


def make_pytest_suite():
    from development_manager.execution.linux_pytest_suite import (
        LinuxPytestSuite,
    )

    return LinuxPytestSuite(
        "a" * 40,
        {
            "jarvis/example.py": b"value = 42\n",
            "jarvis/tests/test_example.py": (
                b"def test_example():\n"
                b"    assert True\n"
            ),
        },
        ("jarvis/tests/test_example.py",),
    )


async def test_pytest_without_trusted_suite(monkeypatch):
    worker = LinuxWorkerService()

    async def forbidden(*args, **kwargs):
        pytest.fail("Unexpected container execution")

    monkeypatch.setattr(SandboxProcessRunner, "run", forbidden)
    monkeypatch.setattr(LinuxWorkerProbe, "check", forbidden)

    request = LinuxWorkerJob(
        LinuxWorkerOperation.PYTEST,
        b"{}",
    )

    result = await worker.execute(request)

    assert result.state == LinuxWorkerJobState.BLOCKED
    assert result.pytest_report is None


async def test_pytest_invalid_payload(monkeypatch):
    worker = LinuxWorkerService(
        pytest_suite=make_pytest_suite()
    )

    async def forbidden(*args, **kwargs):
        pytest.fail("Unexpected container execution")

    monkeypatch.setattr(SandboxProcessRunner, "run", forbidden)
    monkeypatch.setattr(LinuxWorkerProbe, "check", forbidden)

    request = LinuxWorkerJob(
        LinuxWorkerOperation.PYTEST,
        b'{"version":1}',
    )

    result = await worker.execute(request)

    assert result.state == LinuxWorkerJobState.BLOCKED
    assert result.pytest_report is None


def test_pytest_pinned_environment():
    from development_manager.execution.sandbox_pytest_program import (
        PYTEST_IMAGE,
    )

    worker = LinuxWorkerService(
        pytest_suite=make_pytest_suite()
    )

    assert worker._pytest_runner is not worker._runner

    assert (
        worker._pytest_runner.command_builder.image
        == PYTEST_IMAGE
    )

    assert worker._pytest_probe._runner is worker._pytest_runner


def test_pytest_invalid_suite_type():
    with pytest.raises(TypeError):
        LinuxWorkerService(pytest_suite={})


def make_pytest_job(suite):
    import hashlib

    from development_manager.execution.automatic_testing import (
        SandboxTestRequest,
        SandboxTestFile,
    )
    from development_manager.execution.code_change_proposal import (
        ChangeOperation,
    )

    content = b"value = 43\n"

    request = SandboxTestRequest(
        baseline_revision="a" * 40,
        proposal_digest="b" * 64,
        patch_digest="c" * 64,
        files=(
            SandboxTestFile(
                path="jarvis/example.py",
                operation=ChangeOperation.MODIFY,
                base_sha256=hashlib.sha256(
                    b"value = 42\n"
                ).hexdigest(),
                content_sha256=hashlib.sha256(
                    content
                ).hexdigest(),
                content=content,
            ),
        ),
    )

    return LinuxWorkerJob(
        LinuxWorkerOperation.PYTEST,
        suite.encode(request),
        timeout_seconds=120,
    )


@pytest.mark.parametrize("exit_code,expected", [
    (0, LinuxWorkerJobState.PASSED),
    (1, LinuxWorkerJobState.FAILED),
    (2, LinuxWorkerJobState.ERROR),
])
async def test_pytest_execution(
    monkeypatch, exit_code, expected
):
    from development_manager.execution.sandbox_pytest_program import (
        SANDBOX_PYTEST_PROGRAM,
    )

    suite = make_pytest_suite()
    worker = LinuxWorkerService(pytest_suite=suite)
    calls = []

    async def check(self):
        assert self._runner is worker._pytest_runner
        calls.append("health")
        return LinuxWorkerReport(LinuxWorkerState.READY)

    async def run(self, program, payload, *, timeout_seconds):
        assert self is worker._pytest_runner
        assert program == SANDBOX_PYTEST_PROGRAM
        assert timeout_seconds == 120

        data = json.loads(payload)

        assert data["test_paths"] == [
            "jarvis/tests/test_example.py"
        ]

        calls.append("execute")

        return SandboxProcessResult(
            0,
            json.dumps({
                "status": "tested",
                "exit_code": exit_code,
                "passed": int(exit_code == 0),
                "failed": int(exit_code == 1),
                "errors": int(exit_code == 2),
                "skipped": 0,
            }).encode(),
        )

    monkeypatch.setattr(LinuxWorkerProbe, "check", check)
    monkeypatch.setattr(SandboxProcessRunner, "run", run)

    request = make_pytest_job(suite)
    outcome = await worker.execute(request)

    assert outcome.state == expected
    assert outcome.job_id == request.job_id
    assert outcome.job_digest == request.digest
    assert calls == ["health", "execute"]

    if expected == LinuxWorkerJobState.ERROR:
        assert outcome.pytest_report is None
    else:
        assert json.loads(
            outcome.pytest_report
        )["exit_code"] == exit_code


@pytest.mark.parametrize("health,expected", [
    (LinuxWorkerState.UNSAFE, LinuxWorkerJobState.BLOCKED),
    (LinuxWorkerState.UNAVAILABLE, LinuxWorkerJobState.UNAVAILABLE),
    (LinuxWorkerState.TIMEOUT, LinuxWorkerJobState.TIMEOUT),
    (LinuxWorkerState.ERROR, LinuxWorkerJobState.ERROR),
])
async def test_pytest_health_gate(
    monkeypatch, health, expected
):
    suite = make_pytest_suite()
    worker = LinuxWorkerService(pytest_suite=suite)

    async def check(self):
        assert self._runner is worker._pytest_runner
        return LinuxWorkerReport(health)

    async def forbidden(*args, **kwargs):
        pytest.fail("Unsafe execution attempted")

    monkeypatch.setattr(LinuxWorkerProbe, "check", check)
    monkeypatch.setattr(SandboxProcessRunner, "run", forbidden)

    outcome = await worker.execute(make_pytest_job(suite))

    assert outcome.state == expected
    assert outcome.pytest_report is None


@pytest.mark.parametrize("error,expected", [
    (TimeoutError(), LinuxWorkerJobState.TIMEOUT),
    (OSError("Unavailable"), LinuxWorkerJobState.UNAVAILABLE),
    (SandboxExecutionError("Cleanup failed"), LinuxWorkerJobState.ERROR),
    (RuntimeError("Unexpected failure"), LinuxWorkerJobState.ERROR),
])
async def test_pytest_execution_error(
    monkeypatch, error, expected
):
    suite = make_pytest_suite()
    worker = LinuxWorkerService(pytest_suite=suite)

    async def check(self):
        return LinuxWorkerReport(LinuxWorkerState.READY)

    async def run(*args, **kwargs):
        raise error

    monkeypatch.setattr(LinuxWorkerProbe, "check", check)
    monkeypatch.setattr(SandboxProcessRunner, "run", run)

    outcome = await worker.execute(make_pytest_job(suite))

    assert outcome.state == expected
    assert outcome.pytest_report is None


async def test_pytest_cancellation(monkeypatch):
    suite = make_pytest_suite()
    worker = LinuxWorkerService(pytest_suite=suite)

    async def check(self):
        return LinuxWorkerReport(LinuxWorkerState.READY)

    async def run(*args, **kwargs):
        raise asyncio.CancelledError()

    monkeypatch.setattr(LinuxWorkerProbe, "check", check)
    monkeypatch.setattr(SandboxProcessRunner, "run", run)

    with pytest.raises(asyncio.CancelledError):
        await worker.execute(make_pytest_job(suite))
