import asyncio
import json

import pytest

from development_manager.execution.linux_worker_probe import (
    LinuxWorkerProbe,
    LinuxWorkerState,
    PROBE_PROGRAM,
)

from development_manager.execution.sandbox_policy import SandboxPolicy

from development_manager.execution.sandbox_process_runner import (
    SandboxProcessRunner,
    SandboxProcessResult,
)


@pytest.fixture
def configure(monkeypatch):
    def setup(
        *, rootless=True, changes=None,
        error=None, raw=None, exit_code=0,
    ):
        calls = []

        async def check_rootless(self):
            if error is not None:
                raise error

            return rootless

        async def run(self, program, payload, *, timeout_seconds):
            assert program == PROBE_PROGRAM
            assert len(payload) == 32
            assert timeout_seconds == 30

            calls.append(payload)

            policy = self._builder.policy

            data = {
                "nonce": payload.decode("ascii"),
                "python": [3, 12, 16],
                "uid": 10001,
                "gid": 10001,
                "capabilities": 0,
                "no_new_privileges": 1,
                "seccomp": 2,
                "interfaces": ["lo"],
                "root_readonly": True,
                "temporary_writable": True,
                "host_paths_absent": True,
                "memory": policy.memory_mb * 1024 * 1024,
                "pids": policy.pids,
                "cpu_quota": policy.cpus * 100000,
                "cpu_period": 100000,
            }

            data.update(changes or {})

            return SandboxProcessResult(
                exit_code,
                json.dumps(data).encode() if raw is None else raw,
            )

        monkeypatch.setattr(
            LinuxWorkerProbe, "_rootless", check_rootless
        )

        monkeypatch.setattr(
            SandboxProcessRunner, "run", run
        )

        return calls

    return setup


async def test_ready(configure):
    calls = configure()

    result = await LinuxWorkerProbe().check()

    assert result.ready
    assert result.python_version == "3.12.16"
    assert result.memory_bytes == 3072 * 1024 * 1024
    assert result.pids_limit == 128
    assert result.cpu_limit == 2
    assert len(calls) == 1


async def test_custom_resource_policy(configure):
    configure()

    result = await LinuxWorkerProbe(
        SandboxPolicy(cpus=1, memory_mb=256, pids=16)
    ).check()

    assert result.ready
    assert result.memory_bytes == 256 * 1024 * 1024
    assert result.pids_limit == 16
    assert result.cpu_limit == 1


async def test_rootful_podman_blocked(configure):
    calls = configure(rootless=False)

    result = await LinuxWorkerProbe().check()

    assert result.state == LinuxWorkerState.UNSAFE
    assert calls == []


@pytest.mark.parametrize("error,expected", [
    (OSError("WSL unavailable"), LinuxWorkerState.UNAVAILABLE),
    (TimeoutError(), LinuxWorkerState.TIMEOUT),
])
async def test_unavailable(configure, error, expected):
    calls = configure(error=error)

    result = await LinuxWorkerProbe().check()

    assert result.state == expected
    assert calls == []


@pytest.mark.parametrize("changes", [
    {"uid": 0},
    {"gid": 0},
    {"capabilities": 1},
    {"no_new_privileges": 0},
    {"seccomp": 0},
    {"interfaces": ["lo", "eth0"]},
    {"root_readonly": False},
    {"temporary_writable": False},
    {"host_paths_absent": False},
    {"memory": None},
    {"memory": 4294967296},
    {"pids": 256},
    {"cpu_quota": 400000},
    {"python": [3, 11, 0]},
    {"uid": True},
])
async def test_unsafe_worker(configure, changes):
    configure(changes=changes)

    result = await LinuxWorkerProbe().check()

    assert result.state == LinuxWorkerState.UNSAFE
    assert not result.ready


@pytest.mark.parametrize("options", [
    {"raw": b"invalid json"},
    {"raw": b"x" * 4097},
    {"exit_code": 1},
    {"changes": {"nonce": "incorrect"}},
    {"changes": {"unexpected": True}},
])
async def test_invalid_report(configure, options):
    configure(**options)

    result = await LinuxWorkerProbe().check()

    assert result.state == LinuxWorkerState.ERROR


@pytest.mark.parametrize("raw,expected", [
    (b"true\n", True),
    (b"false\n", False),
])
async def test_rootless_command(monkeypatch, raw, expected):
    async def execute(*args, **kwargs):
        assert args[-3:] == (
            "info", "--format", "{{.Host.Security.Rootless}}"
        )
        assert "/usr/bin/podman" in args

        reader = asyncio.StreamReader()
        reader.feed_data(raw)
        reader.feed_eof()

        class Process:
            stdout = reader
            returncode = 0

            async def wait(self):
                return 0

        return Process()

    monkeypatch.setattr(
        asyncio, "create_subprocess_exec", execute
    )

    assert await LinuxWorkerProbe()._rootless() is expected
