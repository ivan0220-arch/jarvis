import asyncio
import json
import secrets

from dataclasses import dataclass
from enum import StrEnum

from development_manager.execution.podman_sandbox_command import (
    PodmanSandboxCommand,
)
from development_manager.execution.sandbox_process_runner import (
    SandboxProcessRunner,
    SandboxProcessResult,
)


class LinuxWorkerState(StrEnum):
    READY = "ready"
    UNAVAILABLE = "unavailable"
    TIMEOUT = "timeout"
    UNSAFE = "unsafe"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class LinuxWorkerReport:
    state: LinuxWorkerState
    python_version: str | None = None
    memory_bytes: int | None = None
    pids_limit: int | None = None
    cpu_limit: float | None = None

    @property
    def ready(self):
        return self.state == LinuxWorkerState.READY


PROBE_PROGRAM = r"""
import json
import os
import socket
import sys
import tempfile

from pathlib import Path

nonce = sys.stdin.buffer.read(65).decode("ascii")

status = {}

for line in Path("/proc/self/status").read_text().splitlines():
    key, _, value = line.partition(":")
    status[key] = value.strip()

def limit(name):
    value = Path("/sys/fs/cgroup", name).read_text().strip()
    return None if value == "max" else int(value)

quota, period = Path(
    "/sys/fs/cgroup/cpu.max"
).read_text().split()

with tempfile.TemporaryFile(dir="/tmp") as file:
    file.write(b"OK")
    file.seek(0)
    temporary_writable = file.read() == b"OK"

print(json.dumps({
    "nonce": nonce,
    "python": list(sys.version_info[:3]),
    "uid": os.geteuid(),
    "gid": os.getegid(),
    "capabilities": int(status["CapEff"], 16),
    "no_new_privileges": int(status["NoNewPrivs"]),
    "seccomp": int(status["Seccomp"]),
    "interfaces": sorted(
        name for _, name in socket.if_nameindex()
    ),
    "root_readonly": bool(
        os.statvfs("/").f_flag & os.ST_RDONLY
    ),
    "temporary_writable": temporary_writable,
    "host_paths_absent": not any(
        os.path.lexists(path)
        for path in (
            "/mnt/c",
            "/run/podman/podman.sock",
            "/run/docker.sock",
            "/var/run/docker.sock",
        )
    ),
    "memory": limit("memory.max"),
    "pids": limit("pids.max"),
    "cpu_quota": None if quota == "max" else int(quota),
    "cpu_period": int(period),
}))
"""


class LinuxWorkerProbe:
    def __init__(self, policy=None, *, runner=None):
        if runner is None:
            self._builder = PodmanSandboxCommand(policy=policy)
            self._runner = SandboxProcessRunner(self._builder)
        else:
            if type(runner) is not SandboxProcessRunner:
                raise TypeError("Invalid worker runner")

            self._builder = runner.command_builder

            if (
                policy is not None
                and self._builder.policy != policy
            ):
                raise ValueError("Worker policy mismatch")

            self._runner = runner

    async def _rootless(self):
        process = None

        try:
            async with asyncio.timeout(30):
                process = await asyncio.create_subprocess_exec(
                    *self._builder.prefix,
                    "info",
                    "--format",
                    "{{.Host.Security.Rootless}}",
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                )

                try:
                    await process.stdout.readexactly(65)
                except asyncio.IncompleteReadError as exc:
                    output = exc.partial.strip()
                else:
                    raise ValueError("Invalid rootless response")

                if await process.wait() != 0:
                    raise OSError("Podman unavailable")

                if output not in (b"true", b"false"):
                    raise ValueError("Invalid rootless response")

                return output == b"true"

        finally:
            if process is not None and process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass

                await asyncio.wait_for(
                    process.wait(), timeout=3
                )

    async def check(self):
        try:
            if not await self._rootless():
                return LinuxWorkerReport(LinuxWorkerState.UNSAFE)

            nonce = secrets.token_hex(16)

            result = await self._runner.run(
                PROBE_PROGRAM,
                nonce.encode("ascii"),
                timeout_seconds=30,
            )

            if (
                type(result) is not SandboxProcessResult
                or result.exit_code != 0
                or type(result.output) is not bytes
                or len(result.output) > 4096
            ):
                return LinuxWorkerReport(LinuxWorkerState.ERROR)

            data = json.loads(result.output)

            required = {
                "nonce", "python", "uid", "gid",
                "capabilities", "no_new_privileges", "seccomp",
                "interfaces", "root_readonly",
                "temporary_writable", "host_paths_absent",
                "memory", "pids", "cpu_quota", "cpu_period",
            }

            if (
                type(data) is not dict
                or set(data) != required
                or data["nonce"] != nonce
                or type(data["python"]) is not list
                or len(data["python"]) != 3
                or any(type(n) is not int for n in data["python"])
            ):
                return LinuxWorkerReport(LinuxWorkerState.ERROR)

            policy = self._builder.policy

            expected = {
                "uid": policy.CONTAINER_UID,
                "gid": policy.CONTAINER_GID,
                "capabilities": 0,
                "no_new_privileges": 1,
                "seccomp": 2,
                "interfaces": ["lo"],
                "root_readonly": True,
                "temporary_writable": True,
                "host_paths_absent": True,
            }

            if (
                data["python"][:2] != [3, 12]
                or any(
                    type(data[key]) is not type(value)
                    or data[key] != value
                    for key, value in expected.items()
                )
                or any(
                    type(data[key]) is not int or data[key] <= 0
                    for key in (
                        "memory", "pids", "cpu_quota", "cpu_period"
                    )
                )
            ):
                return LinuxWorkerReport(LinuxWorkerState.UNSAFE)

            if (
                data["memory"] != policy.memory_mb * 1024 * 1024
                or data["pids"] != policy.pids
                or data["cpu_quota"] != policy.cpus * data["cpu_period"]
            ):
                return LinuxWorkerReport(LinuxWorkerState.UNSAFE)

            return LinuxWorkerReport(
                state=LinuxWorkerState.READY,
                python_version=".".join(map(str, data["python"])),
                memory_bytes=data["memory"],
                pids_limit=data["pids"],
                cpu_limit=data["cpu_quota"] / data["cpu_period"],
            )

        except TimeoutError:
            return LinuxWorkerReport(LinuxWorkerState.TIMEOUT)

        except OSError:
            return LinuxWorkerReport(LinuxWorkerState.UNAVAILABLE)

        except Exception:
            return LinuxWorkerReport(LinuxWorkerState.ERROR)
