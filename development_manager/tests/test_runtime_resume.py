import asyncio
import hashlib
import os
import subprocess
import sys

from pathlib import Path
from types import SimpleNamespace

import pytest

from development_manager.execution.managed_process import (
    PythonProcessBackend,
)
from development_manager.execution.runtime_supervisor import (
    RuntimeSupervisor, RuntimeState,
)
from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
)
from development_manager.execution.runtime_restart_store import (
    RuntimeRestartStore,
)
from development_manager.execution.runtime_recovery import (
    RuntimeRecoveryCoordinator, RuntimeRecoveryError,
)
from development_manager.execution.runtime_recovery_journal import (
    RuntimeRecoveryJournal,
)
from development_manager.execution.runtime_release_builder import (
    RuntimeReleaseBuilder,
)
from development_manager.execution.release_activation import (
    ReleaseActivationError,
)
from development_manager.tests.test_release_activation import (
    env, activate, prepare, second_release, reopen, snapshot,
)
from development_manager.tests.test_release_testing import PATH


pytestmark = pytest.mark.skipif(
    os.name != "nt",
    reason="Windows Guardian integration",
)


@pytest.fixture
async def deployment(env, tmp_path):
    activate(env)

    second = await second_release(env)
    activate(env, prepare(env, second.release_id))

    baseline = {
        "jarvis/gateway/api/server.py": b"# baseline\n",
        "development_manager/core/application.py": b"# baseline\n",
        PATH: b"def value():\n    return 0\n",
    }

    root = tmp_path / "runtime"
    root.mkdir()

    store = RuntimeRestartStore(
        tmp_path / "fallback.sqlite3",
        create=True,
    )

    lock = tmp_path / "fallback.lock"
    marker = tmp_path / "restored.ok"

    rollback = env.activation.prepare_rollback(
        owner_context=env.owner,
    )

    target = env.activation.resolve_rollback_target(
        rollback,
        owner_context=env.owner,
    )

    checksum = hashlib.sha256(
        target.release.as_baseline()[PATH]
    ).hexdigest()

    verification = (
        "import pathlib, hashlib; "
        f"assert hashlib.sha256(pathlib.Path({PATH!r}).read_bytes())"
        f".hexdigest() == {checksum!r}; "
    )

    command = verification + (
        f"pathlib.Path({str(marker)!r}).write_text('OK')"
    )

    def coordinator(*, timeout=25, baseline_override=None):
        def factory(directory):
            return RuntimeSupervisor(
                PythonProcessBackend(
                    ("-c", command),
                    directory,
                    windows_job=True,
                ),
                instance_lock=RuntimeInstanceLock(lock),
                restart_store=RuntimeRestartStore(store.db_path),
                recovery_timeout=timeout,
                grace_seconds=1,
            )

        return RuntimeRecoveryCoordinator(
            reopen(env),
            baseline if baseline_override is None else baseline_override,
            root,
            factory,
            RuntimeInstanceLock(tmp_path / "coordinator.lock"),
        )

    plan = coordinator().prepare(owner_context=env.owner)

    journal = RuntimeRecoveryJournal(env.activation)

    receipt = journal.commit(
        plan,
        plan.digest,
        owner_context=env.owner,
    )

    return SimpleNamespace(
        env=env, plan=plan, receipt=receipt,
        journal=journal, store=store, lock=lock,
        marker=marker, coordinator=coordinator,
        baseline=baseline, verification=verification,
    )


async def resume(deployment, **options):
    return await deployment.coordinator(**options).resume(
        deployment.plan.digest,
        owner_context=deployment.env.owner,
    )


def verify_success(d, result):
    assert result.restored.state == RuntimeState.STOPPED
    assert result.restored.starts == 1
    assert result.rollback == d.receipt
    assert d.marker.read_text() == "OK"
    assert not d.store.snapshot().pending
    assert snapshot(d.env).generation == 3


async def test_resume_after_commit(deployment):
    d = deployment

    result = await resume(d)

    verify_success(d, result)

    with pytest.raises(ReleaseActivationError):
        await resume(d)

    print("RESUME OK")
    print("REPEATED LAUNCH BLOCKED")


async def test_unverified_process_blocks_resume(deployment):
    d = deployment

    d.journal.claim_launch(
        d.plan.digest,
        d.store,
        owner_context=d.env.owner,
    )

    token = d.store.reserve()

    result = await resume(d, timeout=0.3)

    assert result.restored.state == RuntimeState.ERROR
    assert result.restored.starts == 0
    assert d.store.pending_attempt() == token
    assert not d.marker.exists()

    print("UNVERIFIED PROCESS BLOCKED")


async def test_changed_image_blocks_resume(deployment):
    d = deployment

    changed = dict(d.baseline)
    changed["jarvis/gateway/api/server.py"] += b"# changed\n"

    with pytest.raises(RuntimeRecoveryError):
        await resume(d, baseline_override=changed)

    assert not d.marker.exists()

    print("CHANGED IMAGE BLOCKED")


CRASH_PROGRAM = r"""
import asyncio
import sys

from pathlib import Path

sys.path.insert(0, sys.argv[1])

from development_manager.execution.managed_process import (
    PythonProcessBackend,
)
from development_manager.execution.runtime_supervisor import (
    RuntimeSupervisor,
)
from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
)
from development_manager.execution.runtime_restart_store import (
    RuntimeRestartStore,
)

supervisor = RuntimeSupervisor(
    PythonProcessBackend(
        ("-c", sys.argv[5]),
        Path(sys.argv[2]),
        windows_job=True,
    ),
    restart_store=RuntimeRestartStore(sys.argv[3]),
    instance_lock=RuntimeInstanceLock(sys.argv[4]),
)

asyncio.run(supervisor.run())
"""


async def test_real_supervisor_crash_resume(deployment, tmp_path):
    d = deployment

    d.journal.claim_launch(
        d.plan.digest,
        d.store,
        owner_context=d.env.owner,
    )

    active = d.env.activation.resolve_active(
        owner_context=d.env.owner,
    )

    builder = RuntimeReleaseBuilder()

    image = builder.build(d.baseline, active)

    directory = builder.materialize(
        image,
        d.plan.fallback_image_digest,
        tmp_path / "interrupted-image",
    )

    marker = tmp_path / "first-instance.ok"

    command = d.verification + (
        f"pathlib.Path({str(marker)!r}).write_text('RUNNING'); "
        "import time; time.sleep(120)"
    )

    project = Path(__file__).resolve().parents[2]

    process = subprocess.Popen(
        [
            sys.executable,
            "-I", "-B", "-c",
            CRASH_PROGRAM,
            str(project),
            str(directory),
            str(d.store.db_path),
            str(d.lock),
            command,
        ],
        cwd=project,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    try:
        async with asyncio.timeout(30):
            while not marker.exists():
                assert process.poll() is None
                await asyncio.sleep(0.05)

        token = d.store.pending_attempt()

        assert token is not None

        print("FIRST INSTANCE RUNNING")

        process.kill()
        await asyncio.to_thread(process.wait, timeout=10)

        print("REAL SUPERVISOR CRASH")

        assert d.store.pending_attempt() == token

        result = await resume(d)

        verify_success(d, result)

        print("GUARDIAN CLEANUP VERIFIED")
        print("ORIGINAL BUDGET PRESERVED")
        print("NO SECOND ROLLBACK")
        print("REAL RUNTIME RESUME OK")

    finally:
        if process.poll() is None:
            process.kill()
            await asyncio.to_thread(process.wait, timeout=10)
