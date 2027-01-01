import asyncio
import os
import sys

from pathlib import Path
from uuid import uuid4

import pytest

from development_manager.execution.runtime_windows_job import (
    WindowsRuntimeJob,
)


pytestmark = pytest.mark.skipif(
    os.name != "nt",
    reason="Windows Job Objects required",
)


def test_default_job_name():
    with WindowsRuntimeJob() as job:
        assert job.name.startswith("Local\\JARVIS-")
        assert job.active_processes == 0


def test_persistent_job_identity():
    token = uuid4().hex

    with WindowsRuntimeJob(attempt_id=token) as job:
        assert job.name == "Global\\JARVIS-" + token
        assert job.active_processes == 0


def test_duplicate_job_rejected():
    token = uuid4().hex

    with WindowsRuntimeJob(attempt_id=token):
        with pytest.raises(RuntimeError):
            WindowsRuntimeJob(attempt_id=token)


def test_invalid_attempt_identity():
    with pytest.raises(ValueError):
        WindowsRuntimeJob(attempt_id="invalid")


async def test_confirmed_process_termination(tmp_path):
    module = (
        Path(__file__).resolve().parents[1]
        / "execution"
        / "runtime_windows_job.py"
    )

    program = """
import runpy
import sys
import time

module = runpy.run_path(sys.argv[1])
module["attach_current_process"](sys.argv[2])

print("READY", flush=True)

while True:
    time.sleep(0.1)
"""

    with WindowsRuntimeJob(attempt_id=uuid4().hex) as job:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            "-B",
            "-c",
            program,
            str(module),
            job.name,
            cwd=tmp_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )

        try:
            ready = await asyncio.wait_for(
                process.stdout.readline(),
                timeout=15,
            )

            assert ready.strip() == b"READY"
            assert job.active_processes == 1

            print("ACTIVE PROCESS CONFIRMED")

            await job.terminate_and_wait(timeout=15)

            assert job.active_processes == 0

            await asyncio.wait_for(
                process.wait(), timeout=10
            )

            assert process.returncode != 0

            print("PROCESS GROUP EMPTY")
            print("TERMINATION VERIFIED")

        finally:
            if process.returncode is None:
                job.close()
                await asyncio.wait_for(
                    process.wait(), timeout=10
                )


async def test_managed_job_identity(tmp_path):
    from development_manager.execution.managed_process import (
        PythonProcessBackend,
    )

    token = uuid4().hex

    backend = PythonProcessBackend(
        ("-c", "import time; time.sleep(0.5)"),
        tmp_path,
        windows_job=True,
    )

    child = await backend.start(attempt_id=token)

    try:
        assert child.job_name == "Global\\JARVIS-" + token
        assert child.cleanup_pending

        result = await child.wait()

        assert result.exit_code == 0
        assert not child.cleanup_pending

    finally:
        if child.running or child.cleanup_pending:
            await child.stop()


async def test_verified_forced_stop(tmp_path):
    from development_manager.execution.managed_process import (
        PythonProcessBackend,
    )

    backend = PythonProcessBackend(
        ("-c", "import time; time.sleep(60)"),
        tmp_path,
        windows_job=True,
    )

    child = await backend.start(
        attempt_id=uuid4().hex
    )

    try:
        result = await child.stop(grace_seconds=0.1)

        assert result.forced
        assert not child.running
        assert not child.cleanup_pending

    finally:
        if child.running or child.cleanup_pending:
            await child.stop()
