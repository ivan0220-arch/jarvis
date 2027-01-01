from __future__ import annotations

import asyncio
import math
import os
import secrets
import sys
import time

from dataclasses import dataclass
from pathlib import Path

from development_manager.execution.runtime_windows_job import (
    WindowsRuntimeJob,
    WINDOWS_JOB_BOOTSTRAP,
    GUARDED_WINDOWS_JOB_BOOTSTRAP,
)


from development_manager.execution.runtime_guardian import (
    RuntimeGuardian,
)


@dataclass(frozen=True, slots=True)
class ProcessExit:
    exit_code: int
    uptime: float
    requested_stop: bool
    forced: bool


class ProcessCleanupUncertain(RuntimeError):
    pass


class ManagedChildProcess:
    def __init__(
        self, process, *, instance_id=None, job=None,
        health_token=None, guardian=None
    ):
        self._process = process
        self._job = job
        self._guardian = guardian
        self._health_token = health_token
        self._instance_id = instance_id
        self._started = time.monotonic()
        self._requested_stop = False
        self._forced = False
        self._result = None
        self._lock = asyncio.Lock()
        self._job_lock = asyncio.Lock()

    @property
    def health_token(self):
        return self._health_token

    @property
    def instance_id(self):
        return self._instance_id

    @property
    def pid(self):
        return self._process.pid

    @property
    def running(self):
        return self._process.returncode is None

    @property
    def job_name(self):
        return self._job.name if self._job is not None else None

    @property
    def cleanup_pending(self):
        return self._job is not None and not self._job.closed

    async def discard_output(self):
        stream = self._process.stdout

        if stream is None:
            return

        while await stream.read(16384):
            pass

    async def _finish_job(self):
        if self._job is None:
            return

        async with self._job_lock:
            if not self._job.closed:
                await self._job.terminate_and_wait(timeout=10)
                if self._guardian is not None:
                    await self._guardian.finish()

                self._job.close()

    async def wait(self):
        code = await self._process.wait()

        await self._finish_job()

        if self._result is None:
            self._result = ProcessExit(
                exit_code=code,
                uptime=time.monotonic() - self._started,
                requested_stop=self._requested_stop,
                forced=self._forced,
            )

        self._process.stdin.close()
        return self._result

    async def stop(self, *, grace_seconds=5.0):
        if (
            isinstance(grace_seconds, bool)
            or not isinstance(grace_seconds, (int, float))
            or not math.isfinite(grace_seconds)
            or not 0.01 <= grace_seconds <= 60
        ):
            raise ValueError("Invalid stop timeout")

        async with self._lock:
            if not self.running:
                return await self.wait()

            self._requested_stop = True

            try:
                async with asyncio.timeout(grace_seconds):
                    self._process.stdin.write(b"STOP\n")
                    await self._process.stdin.drain()

                    return await self.wait()

            except (TimeoutError, BrokenPipeError, ConnectionResetError):
                self._forced = True

            if self._job is not None:
                try:
                    await self._finish_job()
                    return await asyncio.wait_for(
                        self.wait(), timeout=6
                    )
                finally:
                    self._process.stdin.close()

            try:
                self._process.terminate()
            except ProcessLookupError:
                pass

            try:
                return await asyncio.wait_for(
                    self.wait(), timeout=3
                )

            except TimeoutError:
                try:
                    self._process.kill()
                except ProcessLookupError:
                    pass

                return await asyncio.wait_for(
                    self.wait(), timeout=3
                )

            finally:
                self._process.stdin.close()


class PythonProcessBackend:
    """Launch a trusted, explicitly configured Python child."""

    def __init__(
        self, arguments, cwd, *,
        windows_job=False, health_auth=False,
    ):
        if type(health_auth) is not bool:
            raise ValueError("Invalid health authentication policy")

        self._health_auth = health_auth

        if type(windows_job) is not bool:
            raise ValueError("Invalid process job policy")

        if windows_job and os.name != "nt":
            raise ValueError("Windows Job Object unavailable")

        self._windows_job = windows_job

        if (
            type(arguments) is not tuple
            or not 1 <= len(arguments) <= 64
            or any(
                not isinstance(item, str) or "\0" in item
                for item in arguments
            )
            or sum(map(len, arguments)) > 24000
        ):
            raise ValueError("Invalid process arguments")

        self._arguments = arguments
        self._cwd = Path(cwd).resolve(strict=True)

        if not self._cwd.is_dir():
            raise ValueError("Invalid working directory")

    @property
    def windows_job_enabled(self):
        return self._windows_job

    async def start(self, *, attempt_id=None, restart_store=None):
        if restart_store is not None and (
            attempt_id is None or not self._windows_job
        ):
            raise ValueError("Guardian requires a persistent Windows job")

        if attempt_id is not None and not self._windows_job:
            raise ValueError("Attempt identity requires Windows Job Object")

        allowed_environment = {
            "PATH",
            "SYSTEMROOT",
            "WINDIR",
            "TEMP",
            "TMP",
        }

        environment = {
            key: value
            for key, value in os.environ.items()
            if key.upper() in allowed_environment
        }

        instance_id = secrets.token_hex(16)
        environment["JARVIS_RUNTIME_INSTANCE_ID"] = instance_id

        health_token = None

        if self._health_auth:
            health_token = secrets.token_hex(32)
            environment["JARVIS_RUNTIME_HEALTH_TOKEN"] = health_token

        job = None
        process = None
        guardian = None

        try:
            arguments = self._arguments

            if self._windows_job:
                job = WindowsRuntimeJob(attempt_id=attempt_id)

                if restart_store is not None:
                    guardian = await RuntimeGuardian.start(
                        restart_store, attempt_id
                    )

                module = Path(__file__).with_name(
                    "runtime_windows_job.py"
                ).resolve(strict=True)

                arguments = (
                    "-c",
                    GUARDED_WINDOWS_JOB_BOOTSTRAP
                    if guardian is not None
                    else WINDOWS_JOB_BOOTSTRAP,
                    str(module),
                    job.name,
                    *arguments,
                )

            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-I",
                "-B",
                *arguments,
                cwd=self._cwd,
                env=environment,
                stdin=asyncio.subprocess.PIPE,
                stdout=(
                    asyncio.subprocess.PIPE
                    if job is not None
                    else asyncio.subprocess.DEVNULL
                ),
                stderr=asyncio.subprocess.DEVNULL,
            )

            if job is not None:
                ready = await asyncio.wait_for(
                    process.stdout.readline(),
                    timeout=10,
                )

                if ready.strip() != b"JARVIS_JOB_READY":
                    raise RuntimeError("Runtime job setup failed")

            if guardian is not None:
                if not guardian.running:
                    raise RuntimeError("Guardian stopped before launch")

                process.stdin.write(b"GO\n")
                await process.stdin.drain()

            return ManagedChildProcess(
                process,
                instance_id=instance_id,
                job=job,
                health_token=health_token,
                guardian=guardian,
            )

        except BaseException:
            try:
                if process is not None:
                    if process.stdin is not None:
                        process.stdin.close()

                    if process.returncode is None:
                        try:
                            process.kill()
                        except ProcessLookupError:
                            pass

                    await asyncio.wait_for(
                        process.wait(), timeout=10
                    )

                if job is not None:
                    await job.terminate_and_wait(timeout=10)

                    if guardian is not None:
                        await guardian.finish()

                    job.close()

            except BaseException as cleanup_error:
                if job is not None and not job.closed:
                    try:
                        job.close()
                    except Exception:
                        pass

                raise ProcessCleanupUncertain(
                    "Process cleanup could not be verified"
                ) from cleanup_error

            raise
