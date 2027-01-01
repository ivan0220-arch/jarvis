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
from development_manager.execution.runtime_recovery import (
    RuntimeRecoveryCoordinator,
    RuntimeRecoveryError,
)

from development_manager.tests.test_runtime_release_resolution import (
    env, activate, OWNER, FIRST, SECOND,
)
from development_manager.tests.test_runtime_release_builder import (
    baseline,
)


def make_coordinator(env, tmp_path, crash=True, fallback_crash=False):
    calls = []

    def factory(directory):
        calls.append(directory.name)

        fail = (
            crash if directory.name == "active"
            else fallback_crash
        )

        backend = PythonProcessBackend(
            ("-c", f"raise SystemExit({17 if fail else 0})"),
            directory,
        )

        return RuntimeSupervisor(
            backend,
            RestartPolicy(
                max_consecutive_failures=1,
                initial_delay=0.1,
                max_delay=0.1,
            ),
        )

    lock = RuntimeInstanceLock(tmp_path / "recovery.lock")

    coordinator = RuntimeRecoveryCoordinator(
        env.service,
        baseline(),
        tmp_path,
        factory,
        lock,
    )

    return coordinator, calls, lock


async def test_automatic_rollback(env, tmp_path):
    activate(env, FIRST)
    activate(env, SECOND)

    coordinator, calls, lock = make_coordinator(env, tmp_path)

    plan = coordinator.prepare(owner_context=OWNER)

    result = await coordinator.run(
        plan, plan.digest, owner_context=OWNER
    )

    assert result.initial.state == RuntimeState.LOCKED_OUT
    assert result.restored.state == RuntimeState.STOPPED
    assert result.rollback.restored_release_id == FIRST
    assert calls == ["active", "fallback"]
    assert not lock.acquired

    assert env.service.snapshot(
        owner_context=OWNER
    ).active_release_id == FIRST


async def test_normal_exit_no_rollback(env, tmp_path):
    activate(env, FIRST)
    activate(env, SECOND)

    coordinator, calls, lock = make_coordinator(
        env, tmp_path, crash=False
    )

    plan = coordinator.prepare(owner_context=OWNER)

    result = await coordinator.run(
        plan, plan.digest, owner_context=OWNER
    )

    assert result.initial.state == RuntimeState.STOPPED
    assert result.rollback is None
    assert result.restored is None
    assert calls == ["active"]
    assert not lock.acquired

    assert env.service.snapshot(
        owner_context=OWNER
    ).active_release_id == SECOND


async def test_wrong_approval(env, tmp_path):
    activate(env, FIRST)
    activate(env, SECOND)

    coordinator, calls, lock = make_coordinator(env, tmp_path)

    plan = coordinator.prepare(owner_context=OWNER)

    with pytest.raises(RuntimeRecoveryError):
        await coordinator.run(
            plan, "0" * 64, owner_context=OWNER
        )

    assert calls == []
    assert not lock.acquired


async def test_no_infinite_rollback(env, tmp_path):
    activate(env, FIRST)
    activate(env, SECOND)

    coordinator, calls, lock = make_coordinator(
        env, tmp_path, fallback_crash=True
    )

    plan = coordinator.prepare(owner_context=OWNER)

    result = await coordinator.run(
        plan, plan.digest, owner_context=OWNER
    )

    assert result.initial.state == RuntimeState.LOCKED_OUT
    assert result.restored.state == RuntimeState.LOCKED_OUT
    assert calls == ["active", "fallback"]
    assert not lock.acquired

    assert env.service.snapshot(
        owner_context=OWNER
    ).previous_release_id is None


async def test_real_jarvis_version_rollback(env, tmp_path):
    import asyncio
    import hashlib
    import os
    import socket
    import httpx

    from dataclasses import replace

    from development_manager.tests.test_managed_jarvis_runtime import (
        copy_project,
        PROGRAM,
    )
    from development_manager.execution.release_validator import (
        ReleaseFile,
    )
    from development_manager.execution.runtime_health import (
        RuntimeHealthProbe,
    )
    from development_manager.execution.runtime_health_monitor import (
        RuntimeHealthMonitor,
        RuntimeHealthPolicy,
    )
    from development_manager.execution.runtime_journal import (
        RuntimeJournal,
    )

    source = tmp_path / "trusted_source"
    copy_project(source)

    base = {}

    for item in source.rglob("*"):
        if not item.is_file():
            continue

        path = item.relative_to(source).as_posix()

        if item.suffix == ".py" or (
            path.startswith("jarvis/gateway/api/")
            and item.suffix in {".html", ".css", ".js"}
        ):
            base[path] = item.read_bytes()

    target = "jarvis/gateway/api/server.py"
    original = base[target]

    stable = original + b"""

from pathlib import Path as RuntimeTestPath

RuntimeTestPath("release-version.txt").write_text("STABLE")
"""

    unstable = original + b"""

import os as runtime_os
import threading as runtime_threading
import time as runtime_time
from pathlib import Path as RuntimeTestPath

RuntimeTestPath("release-version.txt").write_text("UNSTABLE")

def runtime_crash():
    trigger = RuntimeTestPath("crash.trigger")

    while True:
        if trigger.exists():
            trigger.unlink()
            runtime_os._exit(17)

        runtime_time.sleep(0.05)

runtime_threading.Thread(
    target=runtime_crash,
    daemon=True,
).start()
"""

    for release_id, content in (
        (FIRST, stable),
        (SECOND, unstable),
    ):
        env.validated[release_id] = replace(
            env.validated[release_id],
            files=(
                ReleaseFile(
                    target,
                    hashlib.sha256(content).hexdigest(),
                    content,
                ),
            ),
        )

    activate(env, FIRST)
    activate(env, SECOND)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    instances = {}

    def factory(directory):
        (directory / ".isolated-test").write_text("OK")

        supervisor = RuntimeSupervisor(
            PythonProcessBackend(
                ("-c", PROGRAM, str(port)),
                directory,
                windows_job=os.name == "nt",
                health_auth=True,
            ),
            RestartPolicy(
                max_consecutive_failures=1,
                initial_delay=0.1,
                max_delay=0.1,
            ),
            monitor=RuntimeHealthMonitor(
                RuntimeHealthProbe(
                    port,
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
            journal=RuntimeJournal(directory / "runtime.sqlite3"),
            instance_lock=RuntimeInstanceLock(
                directory / "runtime.lock"
            ),
            grace_seconds=15,
        )

        instances[directory.name] = (directory, supervisor)

        return supervisor

    lock = RuntimeInstanceLock(tmp_path / "deployment.lock")

    coordinator = RuntimeRecoveryCoordinator(
        env.service,
        base,
        tmp_path,
        factory,
        lock,
    )

    plan = coordinator.prepare(owner_context=OWNER)

    task = asyncio.create_task(
        coordinator.run(plan, plan.digest, owner_context=OWNER)
    )

    async def wait_ready(name):
        async with asyncio.timeout(90):
            while True:
                assert not task.done(), "Recovery stopped unexpectedly"

                if name in instances:
                    directory, supervisor = instances[name]
                    state = supervisor.snapshot()

                    if (
                        state.state == RuntimeState.RUNNING
                        and state.health is not None
                        and state.health.ready
                        and state.instance_id is not None
                        and state.pid is not None
                    ):
                        return directory, state

                await asyncio.sleep(0.1)

    try:
        active_root, first = await wait_ready("active")

        assert (
            active_root / "release-version.txt"
        ).read_text() == "UNSTABLE"

        print("NEW JARVIS RELEASE READY")

        (active_root / "crash.trigger").write_text("CRASH")

        fallback_root, second = await wait_ready("fallback")

        assert (
            fallback_root / "release-version.txt"
        ).read_text() == "STABLE"

        assert first.instance_id != second.instance_id
        assert first.pid is not None
        assert second.pid is not None
        assert lock.acquired

        current = env.service.snapshot(owner_context=OWNER)

        assert current.active_release_id == FIRST
        assert current.previous_release_id is None
        assert current.generation == 3

        print("UNSTABLE RELEASE REJECTED")
        print("AUTOMATIC VERSION ROLLBACK OK")
        print("STABLE RELEASE RESTORED")

        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}",
            timeout=5,
            trust_env=False,
        ) as client:
            response = await client.get("/api/system/stats")
            assert response.status_code == 401

        print("AUTHORIZATION PRESERVED")

    finally:
        coordinator.request_stop()
        result = await asyncio.wait_for(task, timeout=30)

    assert result.initial.state == RuntimeState.LOCKED_OUT
    assert result.initial.last_exit.exit_code == 17
    assert result.rollback.restored_release_id == FIRST
    assert result.restored.state == RuntimeState.STOPPED
    assert result.restored.last_exit.exit_code == 0
    assert not result.restored.last_exit.forced
    assert not lock.acquired

    assert (fallback_root / "shutdown.ok").is_file()
    assert (source / target).read_bytes() == original

    print("CLEAN SHUTDOWN OK")
    print("REAL JARVIS VERSION RECOVERY OK")


from development_manager.tests.test_release_activation import (
    env as registered_env,
    activate as activate_registered,
    prepare as prepare_registered,
    second_release,
    snapshot as registered_snapshot,
)


async def test_registered_jarvis_runtime_recovery(
    registered_env, tmp_path
):
    import asyncio
    import hashlib
    import os
    import socket

    from development_manager.tests.test_release_testing import PATH
    from development_manager.tests.test_managed_jarvis_runtime import (
        copy_project,
        PROGRAM,
    )
    from development_manager.execution.runtime_health import (
        RuntimeHealthProbe,
    )
    from development_manager.execution.runtime_health_monitor import (
        RuntimeHealthMonitor,
        RuntimeHealthPolicy,
    )
    from development_manager.execution.runtime_journal import (
        RuntimeJournal,
    )

    env = registered_env

    activate_registered(env)

    second = await second_release(env)

    activate_registered(
        env,
        prepare_registered(env, second.release_id),
    )

    first_id = env.first.release_id
    second_id = second.release_id

    first_release = env.validator.validate(
        env.first.receipt, first_id
    )

    second_release_data = env.validator.validate(
        second.receipt, second_id
    )

    first_hash = hashlib.sha256(
        first_release.as_baseline()[PATH]
    ).hexdigest()

    second_hash = hashlib.sha256(
        second_release_data.as_baseline()[PATH]
    ).hexdigest()

    assert first_hash != second_hash

    print("REAL RELEASE REGISTRY OK")

    source = tmp_path / "trusted_source"
    copy_project(source)

    base = {}

    for item in source.rglob("*"):
        if not item.is_file():
            continue

        path = item.relative_to(source).as_posix()

        if item.suffix == ".py" or (
            path.startswith("jarvis/gateway/api/")
            and item.suffix in {".html", ".css", ".js"}
        ):
            base[path] = item.read_bytes()

    marker = "    server.run()"

    assert PROGRAM.count(marker) == 1

    program = PROGRAM.replace(
        marker,
        f"""
    import hashlib
    import runpy
    import time

    release_file = root / {PATH!r}

    runpy.run_path(str(release_file))

    (root / "release-hash.txt").write_text(
        hashlib.sha256(release_file.read_bytes()).hexdigest()
    )

    def crash_watcher():
        trigger = root / "crash.trigger"

        while True:
            if trigger.exists():
                trigger.unlink()
                os._exit(17)

            time.sleep(0.05)

    threading.Thread(
        target=crash_watcher,
        daemon=True,
    ).start()

    server.run()
""",
        1,
    )

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    instances = {}

    def factory(directory):
        (directory / ".isolated-test").write_text("OK")

        supervisor = RuntimeSupervisor(
            PythonProcessBackend(
                ("-c", program, str(port)),
                directory,
                windows_job=os.name == "nt",
                health_auth=True,
            ),
            RestartPolicy(
                max_consecutive_failures=1,
                initial_delay=0.1,
                max_delay=0.1,
            ),
            monitor=RuntimeHealthMonitor(
                RuntimeHealthProbe(
                    port,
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
            journal=RuntimeJournal(directory / "runtime.sqlite3"),
            instance_lock=RuntimeInstanceLock(
                directory / "runtime.lock"
            ),
            grace_seconds=15,
        )

        instances[directory.name] = (directory, supervisor)

        return supervisor

    lock = RuntimeInstanceLock(tmp_path / "deployment.lock")

    coordinator = RuntimeRecoveryCoordinator(
        env.activation,
        base,
        tmp_path,
        factory,
        lock,
    )

    plan = coordinator.prepare(owner_context=env.owner)

    task = asyncio.create_task(
        coordinator.run(
            plan, plan.digest, owner_context=env.owner
        )
    )

    async def wait_ready(name):
        async with asyncio.timeout(90):
            while True:
                assert not task.done(), "Recovery stopped"

                if name in instances:
                    directory, supervisor = instances[name]
                    state = supervisor.snapshot()

                    if (
                        state.state == RuntimeState.RUNNING
                        and state.health is not None
                        and state.health.ready
                        and state.instance_id is not None
                        and state.pid is not None
                    ):
                        return directory, state

                await asyncio.sleep(0.1)

    try:
        active_root, initial = await wait_ready("active")

        assert (
            active_root / "release-hash.txt"
        ).read_text() == second_hash

        print("REGISTERED UPDATE EXECUTED")

        (active_root / "crash.trigger").write_text("CRASH")

        fallback_root, restored = await wait_ready("fallback")

        assert (
            fallback_root / "release-hash.txt"
        ).read_text() == first_hash

        assert initial.instance_id != restored.instance_id

        state = registered_snapshot(env)

        assert state.active_release_id == first_id
        assert state.previous_release_id is None
        assert state.generation == 3

        print("REGISTERED RELEASE ROLLBACK OK")
        print("PREVIOUS VERIFIED CODE RESTORED")

    finally:
        coordinator.request_stop()
        result = await asyncio.wait_for(task, timeout=30)

    assert result.initial.state == RuntimeState.LOCKED_OUT
    assert result.initial.last_exit.exit_code == 17
    assert result.rollback.restored_release_id == first_id
    assert result.restored.state == RuntimeState.STOPPED
    assert result.restored.last_exit.exit_code == 0
    assert not result.restored.last_exit.forced
    assert not lock.acquired

    print("FULL REGISTERED RUNTIME RECOVERY OK")
