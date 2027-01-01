from development_manager.execution.podman_sandbox_command import (
    PodmanSandboxCommand,
)


FENCE_PROGRAM = r"""
import fcntl
import os
import pwd
import re
import stat
import subprocess
import sys

from pathlib import Path

mode, name = sys.argv[1:3]

if (
    os.geteuid() == 0
    or mode not in ("run", "seal")
    or not re.fullmatch(r"jarvis-test-[a-f0-9]{32}", name)
):
    raise SystemExit(64)

home = Path(pwd.getpwuid(os.geteuid()).pw_dir)

root = home / ".local/state/jarvis-worker/fences"

root.mkdir(
    parents=True,
    exist_ok=True,
    mode=0o700,
)

if root.resolve(strict=True) != root:
    raise SystemExit(65)

root_fd = os.open(
    root,
    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
)

fd = None

try:
    directory = os.fstat(root_fd)

    if (
        directory.st_uid != os.geteuid()
        or directory.st_mode & 0o077
    ):
        raise SystemExit(65)

    fd = os.open(
        name + ".lock",
        os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
        0o600,
        dir_fd=root_fd,
    )

    info = os.fstat(fd)

    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_nlink != 1
        or info.st_mode & 0o077
    ):
        raise SystemExit(65)

    fcntl.flock(fd, fcntl.LOCK_EX)

    state = os.pread(fd, 2, 0)

    if state not in (b"", b"R", b"S"):
        raise SystemExit(65)

    def save(value):
        if os.pwrite(fd, value, 0) != len(value):
            raise OSError("Fence write failed")

        os.ftruncate(fd, len(value))
        os.fsync(fd)
        os.fsync(root_fd)

    if mode == "run":
        args = sys.argv[3:]

        if (
            not args
            or args[0] != "run"
            or args.count("--name=" + name) != 1
            or "--pull=never" not in args
            or "--network=none" not in args
            or "--read-only" not in args
            or any(
                a == "--replace" or a.startswith("--replace=")
                for a in args[:-1]
            )
        ):
            raise SystemExit(64)

        if state != b"":
            raise SystemExit(75)

        save(b"R")

        result = subprocess.run(
            ["/usr/bin/podman", *args],
            pass_fds=(fd,),
        )

        raise SystemExit(result.returncode)

    if len(sys.argv) != 3:
        raise SystemExit(64)

    save(b"S")

    removal = subprocess.run(
        [
            "/usr/bin/podman",
            "rm", "--force", "--ignore", "--time=0",
            name,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        pass_fds=(fd,),
    )

    if removal.returncode != 0:
        raise SystemExit(1)

    exists = subprocess.run(
        [
            "/usr/bin/podman",
            "container", "exists", name,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        pass_fds=(fd,),
    )

    if exists.returncode != 1:
        raise SystemExit(1)

    print("JARVIS_FENCE_SEALED")

finally:
    if fd is not None:
        os.close(fd)

    os.close(root_fd)
"""


class LinuxWorkerFenceCommand:
    def __init__(self, builder):
        if type(builder) is not PodmanSandboxCommand:
            raise TypeError("Invalid fence builder")

        self._builder = builder

    def _command(self, mode, name, *arguments):
        self._builder.validate_name(name)

        if self._builder.prefix[-1] != "/usr/bin/podman":
            raise ValueError("Invalid Podman transport")

        return (
            *self._builder.prefix[:-1],
            "/usr/bin/python3",
            "-I", "-B", "-c",
            FENCE_PROGRAM,
            mode,
            name,
            *arguments,
        )

    def run_command(self, name, program, timeout_seconds):
        command = self._builder.run_command(
            name, program, timeout_seconds
        )

        return self._command(
            "run",
            name,
            *command[len(self._builder.prefix):],
        )

    def cleanup_command(self, name):
        return self._command("seal", name)


    async def seal(self, name, *, timeout_seconds=30):
        import asyncio

        command = self.cleanup_command(name)

        if (
            type(timeout_seconds) not in (int, float)
            or not 0.1 <= timeout_seconds <= 120
        ):
            raise ValueError("Invalid fence timeout")

        process = None

        try:
            async with asyncio.timeout(timeout_seconds):
                process = await asyncio.create_subprocess_exec(
                    *command,
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                )

                try:
                    await process.stdout.readexactly(257)
                    return False
                except asyncio.IncompleteReadError as exc:
                    output = exc.partial

                code = await process.wait()
                lines = output.splitlines()

                return (
                    code == 0
                    and lines[-1:] == [b"JARVIS_FENCE_SEALED"]
                    and lines.count(b"JARVIS_FENCE_SEALED") == 1
                )

        except (OSError, TimeoutError):
            return False

        finally:
            if process is not None and process.returncode is None:
                try:
                    process.kill()
                    await asyncio.wait_for(process.wait(), 3)
                except (OSError, TimeoutError):
                    pass

