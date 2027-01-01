import asyncio
import os
import sys

from pathlib import Path

import pytest

from development_manager.execution.runtime_restart_store import (
    RuntimeRestartStore,
)
from development_manager.execution.runtime_windows_job import (
    WindowsRuntimeJob,
)
from development_manager.execution.runtime_guardian import (
    RuntimeGuardian,
    RuntimeGuardianError,
)


pytestmark = pytest.mark.skipif(
    os.name != "nt",
    reason="Windows Guardian required",
)


def make_store(tmp_path):
    return RuntimeRestartStore(
        tmp_path / "restart.sqlite3",
        create=True,
    )


async def test_guardian_wrong_identity(tmp_path):
    store = make_store(tmp_path)
    store.reserve()

    with pytest.raises(RuntimeGuardianError):
        await RuntimeGuardian.start(store, "wrong-token")


async def test_guardian_missing_job(tmp_path):
    store = make_store(tmp_path)
    token = store.reserve()

    with pytest.raises(RuntimeGuardianError):
        await RuntimeGuardian.start(store, token)

    assert not store.recover_verified()


async def test_guardian_empty_group(tmp_path):
    store = make_store(tmp_path)
    token = store.reserve()

    with WindowsRuntimeJob(attempt_id=token):
        guardian = await RuntimeGuardian.start(store, token)

        assert guardian.running

        await guardian.finish()

        assert not guardian.running

    assert store.recover_verified()


async def test_guardian_real_process_group(tmp_path):
    store = make_store(tmp_path)
    token = store.reserve()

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

    with WindowsRuntimeJob(attempt_id=token) as job:
        guardian = await RuntimeGuardian.start(store, token)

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
                process.stdout.readline(), timeout=15
            )

            assert ready.strip() == b"READY"
            assert job.active_processes == 1
            assert not store.recover_verified()

            print("GUARDIAN MONITORING ACTIVE")

            await guardian.finish()

            assert job.active_processes == 0

            await asyncio.wait_for(
                process.wait(), timeout=10
            )

        finally:
            if guardian.running:
                await guardian.finish()

            if process.returncode is None:
                job.close()
                await process.wait()

    assert store.recover_verified()
    assert not store.snapshot().pending
    assert store.snapshot().consecutive_attempts == 1

    print("GUARDIAN CLEANUP VERIFIED")
    print("DURABLE CONFIRMATION OK")


async def test_guarded_managed_process(tmp_path):
    from development_manager.execution.managed_process import (
        PythonProcessBackend,
    )

    store = make_store(tmp_path)
    token = store.reserve()

    program = """
import sys
from pathlib import Path

Path("started.ok").write_text("OK")

assert sys.stdin.buffer.readline() == b"STOP\\n"
"""

    backend = PythonProcessBackend(
        ("-c", program),
        tmp_path,
        windows_job=True,
    )

    child = await backend.start(
        attempt_id=token,
        restart_store=store,
    )

    try:
        async with asyncio.timeout(15):
            while not (tmp_path / "started.ok").exists():
                assert child.running
                await asyncio.sleep(0.05)

        print("GUARDED PROCESS STARTED")

        assert not store.recover_verified()

        result = await child.stop(grace_seconds=10)

        assert result.exit_code == 0
        assert result.requested_stop
        assert not result.forced
        assert not child.cleanup_pending

    finally:
        if child.running or child.cleanup_pending:
            await child.stop()

    assert store.recover_verified()

    print("GUARDED CLEANUP CONFIRMED")


async def test_guardian_failure_blocks_target(
    tmp_path, monkeypatch
):
    from development_manager.execution.managed_process import (
        PythonProcessBackend,
    )

    store = make_store(tmp_path)
    token = store.reserve()

    async def fail(*args, **kwargs):
        raise RuntimeGuardianError("Guardian unavailable")

    monkeypatch.setattr(RuntimeGuardian, "start", fail)

    backend = PythonProcessBackend(
        (
            "-c",
            "from pathlib import Path; Path('started.ok').touch()",
        ),
        tmp_path,
        windows_job=True,
    )

    with pytest.raises(RuntimeGuardianError):
        await backend.start(
            attempt_id=token,
            restart_store=store,
        )

    assert not (tmp_path / "started.ok").exists()

    print("UNGUARDED START BLOCKED")


async def test_guarded_supervisor_normal_exit(tmp_path):
    from development_manager.execution.managed_process import (
        PythonProcessBackend,
    )
    from development_manager.execution.runtime_supervisor import (
        RuntimeSupervisor,
        RuntimeState,
    )
    from development_manager.execution.runtime_instance_lock import (
        RuntimeInstanceLock,
    )

    store = make_store(tmp_path)

    supervisor = RuntimeSupervisor(
        PythonProcessBackend(
            ("-c", "pass"),
            tmp_path,
            windows_job=True,
        ),
        restart_store=store,
        instance_lock=RuntimeInstanceLock(
            tmp_path / "runtime.lock"
        ),
    )

    result = await supervisor.run()

    assert result.state == RuntimeState.STOPPED
    assert result.starts == 1
    assert result.last_exit.exit_code == 0
    assert not store.snapshot().pending
    assert store.snapshot().consecutive_attempts == 0
