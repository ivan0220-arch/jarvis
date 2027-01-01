import asyncio
import sys

from pathlib import Path

import pytest

from development_manager.execution.linux_worker_protocol import (
    LinuxWorkerJob,
    LinuxWorkerOperation,
    LinuxWorkerJobState,
)
from development_manager.execution.linux_worker_queue import (
    LinuxWorkerQueueStore,
    LinuxWorkerQueueState as State,
)
from development_manager.execution.linux_worker_queue_runner import (
    LinuxWorkerQueueRunner,
)
from development_manager.execution.linux_worker_fence import (
    LinuxWorkerFenceCommand,
)
from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
)
from development_manager.execution.podman_sandbox_command import (
    PodmanSandboxCommand,
)


PROGRAM = r"""
import subprocess
import sys
import time

sys.path.insert(0, sys.argv[1])

from development_manager.execution.linux_worker_queue import LinuxWorkerQueueStore
from development_manager.execution.runtime_instance_lock import RuntimeInstanceLock
from development_manager.execution.linux_worker_fence import LinuxWorkerFenceCommand
from development_manager.execution.podman_sandbox_command import PodmanSandboxCommand

store = LinuxWorkerQueueStore(sys.argv[2])
lock = RuntimeInstanceLock(sys.argv[3])
lock.acquire()

record = store.claim_next()
builder = PodmanSandboxCommand()
fence = LinuxWorkerFenceCommand(builder)
name = builder.new_name()

store.reserve_container(
    record.job.job_id,
    record.attempt_id,
    name,
    fenced=True,
)

process = subprocess.Popen(
    fence.run_command(
        name,
        "import time; print('CONTAINER_RUNNING', flush=True); time.sleep(12)",
        25,
    ),
    stdin=subprocess.DEVNULL,
    stdout=subprocess.PIPE,
    stderr=subprocess.DEVNULL,
)

assert process.stdout.readline().strip() == b"CONTAINER_RUNNING"

print("OWNER_READY", flush=True)

process.wait()
time.sleep(60)
"""


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows and WSL required",
)
async def test_real_linux_worker_crash_recovery(tmp_path):
    root = Path(__file__).resolve().parents[2]
    db = tmp_path / "queue.sqlite3"
    lock_path = tmp_path / "worker.lock"

    store = LinuxWorkerQueueStore(db, create=True)

    job = LinuxWorkerJob(
        LinuxWorkerOperation.SYNTAX_CHECK,
        b"value = 42",
    )

    store.enqueue(job)

    child = await asyncio.create_subprocess_exec(
        sys.executable, "-I", "-B", "-c", PROGRAM,
        str(root), str(db), str(lock_path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    name = None
    fence = LinuxWorkerFenceCommand(PodmanSandboxCommand())

    try:
        ready = await asyncio.wait_for(
            child.stdout.readline(), 30
        )

        assert ready.strip() == b"OWNER_READY", repr(ready)

        pending = store.current()

        assert pending.container_fenced
        assert pending.attempts == 1

        name = pending.container_name

        print("REAL LINUX CONTAINER RUNNING")

        child.kill()
        await asyncio.wait_for(child.wait(), 10)

        assert child.returncode != 0

        print("WINDOWS OWNER CRASH CONFIRMED")

        reopened = LinuxWorkerQueueStore(db)

        runner = LinuxWorkerQueueRunner(
            reopened,
            RuntimeInstanceLock(lock_path),
        )

        recovered = await runner.recover_pending()

        assert recovered.state == State.QUEUED
        assert recovered.attempts == 1
        assert recovered.container_name is None

        print("ORPHAN CONTAINER CLEANUP VERIFIED")

        delayed = await asyncio.create_subprocess_exec(
            *fence.run_command(name, "print('FORBIDDEN')", 10),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        output, _ = await asyncio.wait_for(
            delayed.communicate(), 30
        )

        assert delayed.returncode == 75
        assert b"FORBIDDEN" not in output

        print("OLD CONTAINER EXECUTION BLOCKED")

        result = await runner.run_next()

        assert result.state == State.FINISHED
        assert result.attempts == 2
        assert result.result.state == LinuxWorkerJobState.PASSED
        assert reopened.current() is None

        print("PERSISTENT JOB RECOVERED")
        print("REAL LINUX WORKER RECOVERY OK")

    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()

        if name is None:
            pending = store.current()
            if pending is not None:
                name = pending.container_name

        if name is not None:
            await fence.seal(name)
