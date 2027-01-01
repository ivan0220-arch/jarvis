import asyncio

from dataclasses import dataclass, field

from development_manager.execution.podman_sandbox_command import (
    PodmanSandboxCommand,
)
from development_manager.execution.linux_worker_fence import (
    LinuxWorkerFenceCommand,
)


class SandboxExecutionError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class SandboxProcessResult:
    exit_code: int
    output: bytes = field(repr=False)


class SandboxProcessRunner:
    MAX_INPUT = 8 * 1024 * 1024
    MAX_OUTPUT = 256 * 1024

    def __init__(
        self, builder=None, *,
        on_reserve=None, on_cleanup=None,
    ):
        self._builder = (
            PodmanSandboxCommand()
            if builder is None else builder
        )

        if type(self._builder) is not PodmanSandboxCommand:
            raise TypeError("Invalid command builder")

        if (
            (on_reserve is None) != (on_cleanup is None)
            or (
                on_reserve is not None
                and (
                    not callable(on_reserve)
                    or not callable(on_cleanup)
                )
            )
        ):
            raise TypeError("Invalid container lifecycle hooks")

        self._on_reserve = on_reserve
        self._on_cleanup = on_cleanup

        self._fence = (
            LinuxWorkerFenceCommand(self._builder)
            if on_reserve is not None
            else None
        )

        self._lock = asyncio.Lock()
        self._blocked = False

    @property
    def command_builder(self):
        return self._builder

    async def _read_output(self, stream):
        output = bytearray()

        while chunk := await stream.read(16384):
            if len(output) + len(chunk) > self.MAX_OUTPUT:
                raise SandboxExecutionError("Output limit exceeded")

            output.extend(chunk)

        return bytes(output)

    async def _send_input(self, process, payload):
        try:
            process.stdin.write(payload)
            await process.stdin.drain()

        except (BrokenPipeError, ConnectionResetError):
            pass

        finally:
            process.stdin.close()

    async def _remove(self, name):
        process = None

        try:
            async with asyncio.timeout(10):
                process = await asyncio.create_subprocess_exec(
                    *(self._fence or self._builder).cleanup_command(name),
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )

                return await process.wait() == 0

        except (OSError, TimeoutError):
            return False

        finally:
            if process is not None and process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass

    async def run(self, program, payload=b"", *, timeout_seconds=60):
        if type(payload) is not bytes:
            raise TypeError("Payload must be bytes")

        if len(payload) > self.MAX_INPUT:
            raise SandboxExecutionError("Input limit exceeded")

        timeout = self._builder.policy.timeout(timeout_seconds)

        async with self._lock:
            if self._blocked:
                raise SandboxExecutionError("Sandbox cleanup failed")

            name = self._builder.new_name()

            command = (self._fence or self._builder).run_command(
                name, program, timeout
            )

            process = None
            tasks = []

            if self._on_reserve is not None:
                self._blocked = True
                self._on_reserve(name)

            try:
                async with asyncio.timeout(timeout):
                    process = await asyncio.create_subprocess_exec(
                        *command,
                        stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.STDOUT,
                    )

                    writer = asyncio.create_task(
                        self._send_input(process, payload)
                    )

                    reader = asyncio.create_task(
                        self._read_output(process.stdout)
                    )

                    tasks = [writer, reader]

                    _, output = await asyncio.gather(*tasks)
                    exit_code = await process.wait()

            finally:
                self._blocked = True

                if process is not None and process.returncode is None:
                    try:
                        process.kill()
                    except ProcessLookupError:
                        pass

                for task in tasks:
                    if not task.done():
                        task.cancel()

                if tasks:
                    await asyncio.gather(
                        *tasks, return_exceptions=True
                    )

                removed = await self._remove(name)

                if self._on_cleanup is None:
                    self._blocked = not removed

                elif removed:
                    self._on_cleanup(name)
                    self._blocked = False

            if self._blocked:
                raise SandboxExecutionError("Sandbox cleanup failed")

            return SandboxProcessResult(exit_code, output)
