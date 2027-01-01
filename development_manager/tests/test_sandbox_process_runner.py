import asyncio

import pytest

from development_manager.execution.sandbox_process_runner import (
    SandboxProcessRunner,
    SandboxExecutionError,
)


class FakeStdin:
    def __init__(self):
        self.data = b""

    def write(self, data):
        self.data += data

    async def drain(self):
        pass

    def close(self):
        pass


class FakeProcess:
    def __init__(self, output=None, code=0):
        self.stdout = asyncio.StreamReader()
        self.stdin = FakeStdin()
        self.done = asyncio.Event()
        self.returncode = None
        self.killed = False

        if output is not None:
            self.finish(output, code)

    def finish(self, output=b"", code=0):
        self.stdout.feed_data(output)
        self.stdout.feed_eof()
        self.returncode = code
        self.done.set()

    async def wait(self):
        await self.done.wait()
        return self.returncode

    def kill(self):
        self.killed = True
        self.finish(code=-9)


def mock_engine(monkeypatch, process, cleanup_code=0):
    calls = []

    async def execute(*command, **kwargs):
        calls.append(command)

        if "rm" in command:
            return FakeProcess(b"", cleanup_code)

        return process

    monkeypatch.setattr(
        asyncio, "create_subprocess_exec", execute
    )

    return calls


async def test_success(monkeypatch):
    process = FakeProcess(b"OK")
    calls = mock_engine(monkeypatch, process)

    result = await SandboxProcessRunner().run(
        "print('OK')", b"input"
    )

    assert result.exit_code == 0
    assert result.output == b"OK"
    assert process.stdin.data == b"input"
    assert "rm" in calls[-1]


async def test_nonzero_exit(monkeypatch):
    mock_engine(monkeypatch, FakeProcess(b"FAILED", 1))

    result = await SandboxProcessRunner().run("pass")

    assert result.exit_code == 1


async def test_output_limit(monkeypatch):
    calls = mock_engine(
        monkeypatch, FakeProcess(b"123456789")
    )

    runner = SandboxProcessRunner()
    runner.MAX_OUTPUT = 4

    with pytest.raises(SandboxExecutionError):
        await runner.run("pass")

    assert "rm" in calls[-1]


async def test_timeout(monkeypatch):
    process = FakeProcess()
    calls = mock_engine(monkeypatch, process)

    with pytest.raises(TimeoutError):
        await SandboxProcessRunner().run(
            "pass", timeout_seconds=0.05
        )

    assert process.killed
    assert "rm" in calls[-1]


async def test_cancellation(monkeypatch):
    process = FakeProcess()
    calls = mock_engine(monkeypatch, process)

    task = asyncio.create_task(
        SandboxProcessRunner().run("pass")
    )

    await asyncio.sleep(0.01)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert process.killed
    assert "rm" in calls[-1]


async def test_cleanup_failure_blocks_runner(monkeypatch):
    calls = mock_engine(
        monkeypatch,
        FakeProcess(b"OK"),
        cleanup_code=1,
    )

    runner = SandboxProcessRunner()

    with pytest.raises(SandboxExecutionError):
        await runner.run("pass")

    count = len(calls)

    with pytest.raises(SandboxExecutionError):
        await runner.run("pass")

    assert len(calls) == count


async def test_invalid_payload():
    with pytest.raises(TypeError):
        await SandboxProcessRunner().run("pass", "text")


async def test_input_limit():
    runner = SandboxProcessRunner()
    runner.MAX_INPUT = 4

    with pytest.raises(SandboxExecutionError):
        await runner.run("pass", b"12345")
