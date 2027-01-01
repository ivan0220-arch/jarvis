from __future__ import annotations

import asyncio
import json
import os
import sys

from dataclasses import asdict
from pathlib import Path

from development_manager.execution.runtime_restart_store import (
    RuntimeRestartStore,
)


class RuntimeGuardianError(RuntimeError):
    pass


GUARDIAN_PROGRAM = r"""
import asyncio
import json
import sys

sys.path.insert(0, sys.argv[1])

from development_manager.execution.restart_policy import (
    RestartPolicy,
)
from development_manager.execution.runtime_restart_store import (
    RuntimeRestartStore,
)
from development_manager.execution.runtime_windows_job import (
    WindowsRuntimeJob,
)

store = RuntimeRestartStore(
    sys.argv[2],
    RestartPolicy(**json.loads(sys.argv[3])),
)

attempt_id = sys.argv[4]

assert store.pending_attempt() == attempt_id

with WindowsRuntimeJob.open_existing(attempt_id) as job:
    sys.stdout.buffer.write(b"JARVIS_GUARDIAN_READY\n")
    sys.stdout.buffer.flush()

    command = sys.stdin.buffer.read(1)

    if command != b"":
        raise RuntimeError("Invalid guardian command")

    asyncio.run(job.terminate_and_wait(timeout=15))

    if job.active_processes != 0:
        raise RuntimeError("Process group is not empty")

    store.confirm_cleanup(attempt_id)
"""


class RuntimeGuardian:
    def __init__(self, process):
        self._process = process

    @property
    def running(self):
        return self._process.returncode is None

    @classmethod
    async def start(cls, store, attempt_id):
        if os.name != "nt":
            raise RuntimeGuardianError("Windows guardian unavailable")

        if type(store) is not RuntimeRestartStore:
            raise TypeError("Invalid restart store")

        if (
            not isinstance(attempt_id, str)
            or store.pending_attempt() != attempt_id
        ):
            raise RuntimeGuardianError("Guardian identity mismatch")

        repo = Path(__file__).resolve().parents[2]

        environment = {
            key: value
            for key, value in os.environ.items()
            if key.upper() in {
                "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP",
            }
        }

        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            "-B",
            "-c",
            GUARDIAN_PROGRAM,
            str(repo),
            str(store.db_path),
            json.dumps(asdict(store.policy)),
            attempt_id,
            cwd=store.db_path.parent,
            env=environment,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )

        try:
            ready = await asyncio.wait_for(
                process.stdout.readline(),
                timeout=15,
            )

            if ready.strip() != b"JARVIS_GUARDIAN_READY":
                raise RuntimeGuardianError("Guardian startup failed")

            return cls(process)

        except BaseException:
            process.stdin.close()

            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass

            await process.wait()
            raise

    async def finish(self):
        self._process.stdin.close()

        try:
            code = await asyncio.wait_for(
                self._process.wait(), timeout=25
            )

        except TimeoutError:
            if self.running:
                try:
                    self._process.kill()
                except ProcessLookupError:
                    pass

            await self._process.wait()

            raise RuntimeGuardianError(
                "Guardian confirmation timeout"
            ) from None

        if code != 0:
            raise RuntimeGuardianError(
                "Guardian cleanup confirmation failed"
            )
