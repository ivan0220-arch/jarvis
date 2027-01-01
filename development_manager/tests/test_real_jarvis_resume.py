import asyncio
import hashlib
import os
import socket
import subprocess
import sys

from pathlib import Path

import httpx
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
    RuntimeRecoveryCoordinator,
)
from development_manager.execution.runtime_recovery_journal import (
    RuntimeRecoveryJournal,
)
from development_manager.execution.runtime_release_builder import (
    RuntimeReleaseBuilder,
)
from development_manager.execution.runtime_health import (
    RuntimeHealthProbe,
)
from development_manager.execution.runtime_health_monitor import (
    RuntimeHealthMonitor, RuntimeHealthPolicy,
)
from development_manager.execution.runtime_journal import (
    RuntimeJournal,
)
from development_manager.tests.test_release_activation import (
    env, activate, prepare, second_release, reopen, snapshot,
)
from development_manager.tests.test_release_testing import PATH
from development_manager.tests.test_managed_jarvis_runtime import (
    copy_project, PROGRAM,
)


pytestmark = pytest.mark.skipif(
    os.name != "nt",
    reason="Windows Guardian integration",
)


def make_supervisor(directory, port, program, store_path, lock_path):
    directory = Path(directory)

    (directory / ".isolated-test").write_text("OK")

    return RuntimeSupervisor(
        PythonProcessBackend(
            ("-c", program, str(port)),
            directory,
            windows_job=True,
            health_auth=True,
        ),
        monitor=RuntimeHealthMonitor(
            RuntimeHealthProbe(
                int(port),
                timeout=5,
                require_instance_identity=True,
                require_health_auth=True,
            ),
            RuntimeHealthPolicy(
                startup_timeout=45,
                check_interval=0.3,
                max_consecutive_failures=3,
            ),
        ),
        restart_store=RuntimeRestartStore(store_path),
        instance_lock=RuntimeInstanceLock(lock_path),
        journal=RuntimeJournal(directory / "runtime.sqlite3"),
        grace_seconds=15,
        recovery_timeout=25,
    )


async def interrupted_owner(
    directory, port, program, store_path, lock_path, ready_path
):
    supervisor = make_supervisor(
        directory, port, program, store_path, lock_path
    )

    supervisor.bind_restart_identity(
        supervisor.guarded_restart_store.identity()
    )

    task = asyncio.create_task(supervisor.run())

    try:
        async with asyncio.timeout(90):
            while True:
                assert not task.done()

                state = supervisor.snapshot()

                if (
                    state.state == RuntimeState.RUNNING
                    and state.health is not None
                    and state.health.ready
                    and state.instance_id is not None
                ):
                    ready = Path(ready_path)
                    temporary = ready.with_suffix(".tmp")

                    temporary.write_text(state.instance_id)
                    temporary.replace(ready)

                    break

                await asyncio.sleep(0.1)

        await task

    finally:
        if not task.done():
            supervisor.request_stop()
            await task


OWNER_PROGRAM = r"""
import asyncio
import sys

sys.path.insert(0, sys.argv[1])

from development_manager.tests.test_real_jarvis_resume import (
    interrupted_owner,
)

asyncio.run(interrupted_owner(*sys.argv[2:]))
"""


async def test_real_jarvis_resume(env, tmp_path):
    activate(env)

    second = await second_release(env)
    activate(env, prepare(env, second.release_id))

    source = tmp_path / "trusted_source"
    copy_project(source)

    baseline = {}

    for item in source.rglob("*"):
        if not item.is_file():
            continue

        path = item.relative_to(source).as_posix()

        if item.suffix == ".py" or (
            path.startswith("jarvis/gateway/api/")
            and item.suffix in {".html", ".css", ".js"}
        ):
            baseline[path] = item.read_bytes()

    stable = env.validator.validate(
        env.first.receipt, env.first.release_id
    )

    expected_hash = hashlib.sha256(
        stable.as_baseline()[PATH]
    ).hexdigest()

    marker = "    server.run()"

    assert PROGRAM.count(marker) == 1

    program = PROGRAM.replace(
        marker,
        f"""
    import hashlib
    import runpy

    release_file = root / {PATH!r}
    runpy.run_path(str(release_file))

    (root / "release-hash.txt").write_text(
        hashlib.sha256(release_file.read_bytes()).hexdigest()
    )

    server.run()
""",
        1,
    )

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    store = RuntimeRestartStore(
        tmp_path / "fallback.sqlite3",
        create=True,
    )

    lock_path = tmp_path / "fallback.lock"
    deployment_lock = tmp_path / "deployment.lock"

    instances = {}

    def factory(directory):
        supervisor = make_supervisor(
            directory,
            port,
            program,
            store.db_path,
            lock_path,
        )

        instances["restored"] = (directory, supervisor)

        return supervisor

    def coordinator():
        return RuntimeRecoveryCoordinator(
            reopen(env),
            baseline,
            tmp_path,
            factory,
            RuntimeInstanceLock(deployment_lock),
        )

    plan = coordinator().prepare(owner_context=env.owner)

    journal = RuntimeRecoveryJournal(env.activation)

    receipt = journal.commit(
        plan,
        plan.digest,
        owner_context=env.owner,
    )

    journal.claim_launch(
        plan.digest,
        store,
        owner_context=env.owner,
    )

    builder = RuntimeReleaseBuilder()

    image = builder.build(
        baseline,
        env.activation.resolve_active(owner_context=env.owner),
    )

    first_root = builder.materialize(
        image,
        plan.fallback_image_digest,
        tmp_path / "first-runtime",
    )

    ready_path = tmp_path / "first-ready.txt"
    project = Path(__file__).resolve().parents[2]

    process = subprocess.Popen(
        [
            sys.executable,
            "-I", "-B", "-c",
            OWNER_PROGRAM,
            str(project),
            str(first_root),
            str(port),
            program,
            str(store.db_path),
            str(lock_path),
            str(ready_path),
        ],
        cwd=project,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    try:
        async with asyncio.timeout(90):
            while not ready_path.exists():
                assert process.poll() is None
                await asyncio.sleep(0.1)

        first_identity = ready_path.read_text()

        assert len(first_identity) == 32

        assert (
            first_root / "release-hash.txt"
        ).read_text() == expected_hash

        token = store.pending_attempt()

        assert token is not None

        print("FIRST REAL JARVIS READY")

        process.kill()
        await asyncio.to_thread(process.wait, timeout=10)

        assert store.pending_attempt() == token

        print("SUPERVISOR CRASH CONFIRMED")

    finally:
        if process.poll() is None:
            process.kill()
            await asyncio.to_thread(process.wait, timeout=10)

    recovery = coordinator()

    task = asyncio.create_task(
        recovery.resume(
            plan.digest,
            owner_context=env.owner,
        )
    )

    try:
        async with asyncio.timeout(90):
            while True:
                assert not task.done(), "Resume stopped unexpectedly"

                if "restored" in instances:
                    directory, supervisor = instances["restored"]
                    state = supervisor.snapshot()

                    if (
                        state.state == RuntimeState.RUNNING
                        and state.health is not None
                        and state.health.ready
                        and state.instance_id is not None
                    ):
                        break

                await asyncio.sleep(0.1)

        assert state.instance_id != first_identity

        assert (
            directory / "release-hash.txt"
        ).read_text() == expected_hash

        assert snapshot(env).generation == 3

        print("REAL JARVIS RESUMED")
        print("VERIFIED RELEASE RESTORED")
        print("NEW INSTANCE IDENTITY OK")
        print("NO DUPLICATE ROLLBACK")

        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}",
            trust_env=False,
            timeout=5,
        ) as client:
            response = await client.get("/api/system/stats")
            assert response.status_code == 401

        print("AUTHORIZATION PRESERVED")

    finally:
        recovery.request_stop()
        result = await asyncio.wait_for(task, timeout=30)

    assert result.rollback == receipt
    assert result.restored.state == RuntimeState.STOPPED
    assert result.restored.starts == 1
    assert result.restored.last_exit.exit_code == 0
    assert not result.restored.last_exit.forced
    assert not store.snapshot().pending
    assert (directory / "shutdown.ok").exists()
    assert snapshot(env).generation == 3

    print("CLEAN SHUTDOWN OK")
    print("FULL REAL JARVIS RESUME OK")
