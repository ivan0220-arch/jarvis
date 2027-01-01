import asyncio

import pytest

from development_manager.execution.managed_process import (
    PythonProcessBackend,
)
from development_manager.execution.restart_policy import (
    RestartPolicy,
)
from development_manager.execution.runtime_supervisor import (
    RuntimeSupervisor,
    RuntimeState,
)
from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
)
from development_manager.execution.runtime_restart_store import (
    RuntimeRestartStore,
)


POLICY = RestartPolicy(
    max_consecutive_failures=2,
    initial_delay=5,
    max_delay=5,
)


def make_store(tmp_path, create=False):
    return RuntimeRestartStore(
        tmp_path / "restart.sqlite3",
        POLICY,
        create=create,
    )


def make_supervisor(tmp_path, store, exit_code=17):
    return RuntimeSupervisor(
        PythonProcessBackend(
            ("-c", f"raise SystemExit({exit_code})"),
            tmp_path,
        ),
        POLICY,
        restart_store=store,
        instance_lock=RuntimeInstanceLock(
            tmp_path / "runtime.lock"
        ),
    )


async def test_budget_across_supervisor_restarts(tmp_path):
    store = make_store(tmp_path, create=True)
    first = make_supervisor(tmp_path, store)

    task = asyncio.create_task(first.run())

    try:
        async with asyncio.timeout(15):
            while first.snapshot().state != RuntimeState.BACKOFF:
                assert not task.done()
                await asyncio.sleep(0.02)

    finally:
        first.request_stop()
        await asyncio.wait_for(task, timeout=10)

    assert first.snapshot().starts == 1
    assert store.snapshot().consecutive_attempts == 1

    print("FAILED ATTEMPT SAVED")

    reopened = make_store(tmp_path)
    second = make_supervisor(tmp_path, reopened)

    result = await second.run()

    assert result.state == RuntimeState.LOCKED_OUT
    assert result.starts == 1
    assert reopened.snapshot().locked_out

    print("PERSISTENT BUDGET EXHAUSTED")

    third = make_supervisor(tmp_path, make_store(tmp_path))

    result = await third.run()

    assert result.state == RuntimeState.LOCKED_OUT
    assert result.starts == 0

    print("RELAUNCH BLOCKED")


async def test_normal_exit_clears_budget(tmp_path):
    store = make_store(tmp_path, create=True)

    store.complete(store.reserve(), 1, 0.1)

    result = await make_supervisor(
        tmp_path, store, exit_code=0
    ).run()

    assert result.state == RuntimeState.STOPPED
    assert result.starts == 1
    assert store.snapshot().consecutive_attempts == 0
    assert not store.snapshot().pending


async def test_pending_launch_blocks_start(tmp_path):
    store = make_store(tmp_path, create=True)

    store.reserve()

    result = await make_supervisor(tmp_path, store).run()

    assert result.state == RuntimeState.ERROR
    assert result.starts == 0
    assert store.snapshot().pending


def test_instance_lock_required(tmp_path):
    store = make_store(tmp_path, create=True)

    backend = PythonProcessBackend(("-c", "pass"), tmp_path)

    with pytest.raises(ValueError):
        RuntimeSupervisor(
            backend,
            POLICY,
            restart_store=store,
        )


def test_different_policy_rejected(tmp_path):
    store = make_store(tmp_path, create=True)

    backend = PythonProcessBackend(("-c", "pass"), tmp_path)

    with pytest.raises(ValueError):
        RuntimeSupervisor(
            backend,
            RestartPolicy(),
            restart_store=store,
            instance_lock=RuntimeInstanceLock(
                tmp_path / "runtime.lock"
            ),
        )


async def test_launch_failure_accounted(tmp_path, monkeypatch):
    store = make_store(tmp_path, create=True)

    async def failed_start(self):
        raise OSError("Launch failed")

    monkeypatch.setattr(
        PythonProcessBackend, "start", failed_start
    )

    first = make_supervisor(tmp_path, store)

    task = asyncio.create_task(first.run())

    try:
        async with asyncio.timeout(15):
            while first.snapshot().state != RuntimeState.BACKOFF:
                assert not task.done()
                await asyncio.sleep(0.02)

    finally:
        first.request_stop()
        await asyncio.wait_for(task, timeout=10)

    assert store.snapshot().consecutive_attempts == 1
    assert not store.snapshot().pending
    assert first.snapshot().launch_failures == 1


def test_explicit_lockout_persisted(tmp_path):
    store = make_store(tmp_path, create=True)

    store.lock_out()

    assert make_store(tmp_path).snapshot().locked_out
    assert make_store(tmp_path).reserve() is None


import os
import sys
import json
import psutil

from pathlib import Path


OWNER_PROGRAM = r"""
import asyncio
import json
import os
import sys
import psutil

from pathlib import Path

sys.path.insert(0, sys.argv[1])

from development_manager.execution.managed_process import (
    PythonProcessBackend,
)
from development_manager.execution.runtime_supervisor import (
    RuntimeSupervisor,
    RuntimeState,
)
from development_manager.execution.restart_policy import (
    RestartPolicy,
)
from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
)
from development_manager.execution.runtime_restart_store import (
    RuntimeRestartStore,
)

root = Path.cwd()

policy = RestartPolicy(
    max_consecutive_failures=2,
    initial_delay=5,
    max_delay=5,
)

child_program = '''
import json
import os
import psutil
import time
from pathlib import Path

path = Path("child.json")
temporary = Path("child.tmp")

temporary.write_text(json.dumps({
    "pid": os.getpid(),
    "created": psutil.Process().create_time(),
}))

temporary.replace(path)

while True:
    time.sleep(0.1)
'''

async def main():
    store = RuntimeRestartStore(
        root / "restart.sqlite3", policy
    )

    supervisor = RuntimeSupervisor(
        PythonProcessBackend(
            ("-c", child_program),
            root,
            windows_job=True,
        ),
        policy,
        restart_store=store,
        instance_lock=RuntimeInstanceLock(
            root / "runtime.lock"
        ),
    )

    task = asyncio.create_task(supervisor.run())

    async with asyncio.timeout(20):
        while True:
            state = supervisor.snapshot()

            assert not task.done()

            if (
                state.state == RuntimeState.RUNNING
                and state.pid is not None
                and (root / "child.json").exists()
            ):
                bootstrap = psutil.Process(state.pid)

                (root / "bootstrap.json").write_text(json.dumps({
                    "pid": state.pid,
                    "created": bootstrap.create_time(),
                }))

                os._exit(23)

            await asyncio.sleep(0.02)

asyncio.run(main())
"""


def same_process_running(identity):
    try:
        process = psutil.Process(identity["pid"])

        return (
            process.create_time() == identity["created"]
            and process.is_running()
        )

    except psutil.NoSuchProcess:
        return False


@pytest.mark.skipif(
    os.name != "nt",
    reason="Windows Job Object integration",
)
async def test_supervisor_crash_recovery(tmp_path):
    store = make_store(tmp_path, create=True)

    repo = Path(__file__).resolve().parents[2]

    owner = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-B",
        "-c",
        OWNER_PROGRAM,
        str(repo),
        cwd=tmp_path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    try:
        _, stderr = await asyncio.wait_for(
            owner.communicate(), timeout=40
        )

    finally:
        if owner.returncode is None:
            owner.kill()
            await owner.wait()

    assert owner.returncode == 23, stderr.decode(
        errors="replace"
    )

    print("SUPERVISOR CRASH DETECTED")

    child = json.loads(
        (tmp_path / "child.json").read_text()
    )

    bootstrap = json.loads(
        (tmp_path / "bootstrap.json").read_text()
    )

    async with asyncio.timeout(20):
        while (
            same_process_running(child)
            or same_process_running(bootstrap)
        ):
            await asyncio.sleep(0.1)

    print("ORPHAN PROCESSES TERMINATED")

    reopened = make_store(tmp_path)

    assert reopened.snapshot().pending
    assert reopened.snapshot().consecutive_attempts == 1

    print("PENDING ATTEMPT PRESERVED")

    blocked = await make_supervisor(
        tmp_path, reopened
    ).run()

    assert blocked.state == RuntimeState.ERROR
    assert blocked.starts == 0

    print("UNSAFE RESTART BLOCKED")

    lock = RuntimeInstanceLock(tmp_path / "runtime.lock")

    with lock:
        assert not same_process_running(child)
        assert not same_process_running(bootstrap)

        assert reopened.recover_pending()

    assert not reopened.snapshot().pending
    assert reopened.snapshot().consecutive_attempts == 1

    print("CRASH ATTEMPT RECOVERED")

    result = await make_supervisor(
        tmp_path, reopened, exit_code=0
    ).run()

    assert result.state == RuntimeState.STOPPED
    assert result.starts == 1
    assert result.last_exit.exit_code == 0

    assert not reopened.snapshot().pending
    assert reopened.snapshot().consecutive_attempts == 0

    print("PERSISTENT BUDGET RECOVERY OK")
    print("SUPERVISOR CRASH RECOVERY OK")


def make_guarded_supervisor(
    tmp_path, store, program="pass",
    recovery_timeout=25,
):
    return RuntimeSupervisor(
        PythonProcessBackend(
            ("-c", program),
            tmp_path,
            windows_job=True,
        ),
        POLICY,
        restart_store=store,
        instance_lock=RuntimeInstanceLock(
            tmp_path / "runtime.lock"
        ),
        recovery_timeout=recovery_timeout,
    )


@pytest.mark.skipif(os.name != "nt", reason="Windows Guardian")
async def test_verified_pending_automatically_recovered(tmp_path):
    store = make_store(tmp_path, create=True)

    token = store.reserve()
    store.confirm_cleanup(token)

    result = await make_guarded_supervisor(
        tmp_path, store
    ).run()

    assert result.state == RuntimeState.STOPPED
    assert result.starts == 1
    assert not store.snapshot().pending


@pytest.mark.skipif(os.name != "nt", reason="Windows Guardian")
async def test_unverified_pending_blocks_guarded_start(tmp_path):
    store = make_store(tmp_path, create=True)

    store.reserve()

    result = await make_guarded_supervisor(
        tmp_path,
        store,
        recovery_timeout=0.3,
    ).run()

    assert result.state == RuntimeState.ERROR
    assert result.starts == 0
    assert store.snapshot().pending


@pytest.mark.skipif(os.name != "nt", reason="Windows Guardian")
async def test_recovered_budget_still_enforced(tmp_path):
    store = make_store(tmp_path, create=True)

    store.complete(store.reserve(), 17, 0)
    token = store.reserve()
    store.confirm_cleanup(token)

    result = await make_guarded_supervisor(
        tmp_path, store
    ).run()

    assert result.state == RuntimeState.LOCKED_OUT
    assert result.starts == 0
    assert store.snapshot().locked_out


@pytest.mark.skipif(os.name != "nt", reason="Windows Guardian")
async def test_real_automatic_supervisor_recovery(tmp_path):
    store = make_store(tmp_path, create=True)

    repo = Path(__file__).resolve().parents[2]

    owner = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-B",
        "-c",
        OWNER_PROGRAM,
        str(repo),
        cwd=tmp_path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    try:
        _, stderr = await asyncio.wait_for(
            owner.communicate(), timeout=40
        )

    finally:
        if owner.returncode is None:
            owner.kill()
            await owner.wait()

    assert owner.returncode == 23, stderr.decode(
        errors="replace"
    )

    print("REAL SUPERVISOR CRASH")

    reopened = make_store(tmp_path)

    assert reopened.snapshot().pending
    assert reopened.snapshot().consecutive_attempts == 1

    program = """
import json
import psutil
from pathlib import Path

for name in ("child.json", "bootstrap.json"):
    identity = json.loads(Path(name).read_text())

    try:
        process = psutil.Process(identity["pid"])

        assert (
            process.create_time() != identity["created"]
            or not process.is_running()
        )

    except psutil.NoSuchProcess:
        pass

Path("recovered.ok").write_text("OK")
"""

    supervisor = make_guarded_supervisor(
        tmp_path, reopened, program
    )

    result = await supervisor.run()

    assert result.state == RuntimeState.STOPPED
    assert result.starts == 1
    assert result.last_exit.exit_code == 0

    assert (tmp_path / "recovered.ok").read_text() == "OK"
    assert not reopened.snapshot().pending
    assert reopened.snapshot().consecutive_attempts == 0

    print("GUARDIAN CONFIRMATION RECOVERED")
    print("OLD PROCESSES VERIFIED")
    print("AUTOMATIC RELAUNCH OK")
    print("FULL SUPERVISOR RECOVERY OK")
