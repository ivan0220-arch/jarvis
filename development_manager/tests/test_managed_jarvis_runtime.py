import asyncio
import os
import shutil
import socket
from pathlib import Path

import httpx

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
from development_manager.execution.runtime_health import (
    RuntimeHealthProbe,
)
from development_manager.execution.runtime_health_monitor import (
    RuntimeHealthMonitor,
    RuntimeHealthPolicy,
)
from development_manager.execution.runtime_journal import (
    RuntimeJournal,
    RuntimeEventKind,
)
from development_manager.execution.runtime_instance_lock import (
    RuntimeInstanceLock,
)


PROGRAM = r"""
import os
import secrets
import sys
import threading
from pathlib import Path

root = Path.cwd().resolve()

assert (root / ".isolated-test").is_file()
assert not (root / ".env").exists()

sys.path.insert(0, str(root))

os.environ.update({
    "JARVIS_SECRET_KEY": secrets.token_urlsafe(48),
    "JARVIS_PASSWORD": secrets.token_urlsafe(32),
    "JARVIS_AUTH_DISABLED": "0",
    "JARVIS_COOKIE_SECURE": "0",
    "JARVIS_ENV": "development",
    "JARVIS_LLM_ENABLED": "0",
    "JARVIS_LLM_OPENAI_ENABLED": "0",
    "JARVIS_LLM_DEEPSEEK_ENABLED": "0",
})

with open(root / "runtime-output.log", "w", encoding="utf-8") as log:
    sys.stdout = log
    sys.stderr = log

    from jarvis.gateway.api import server as gateway
    import uvicorn

    config = uvicorn.Config(
        gateway.app,
        host="127.0.0.1",
        port=int(sys.argv[1]),
        lifespan="on",
        proxy_headers=False,
        access_log=False,
        log_level="warning",
    )

    server = uvicorn.Server(config)

    def stop():
        sys.stdin.buffer.readline()
        server.should_exit = True

    threading.Thread(target=stop, daemon=True).start()

    server.run()

    assert server.started
    assert not gateway.wf_app.running
    assert not gateway.app.state.api_ready
    assert not gateway.websocket_manager.clients

    (root / "shutdown.ok").write_text("OK")
"""


def copy_project(root):
    source = Path(__file__).resolve().parents[2]

    root.mkdir()

    for package in ("jarvis", "development_manager"):
        for directory, folders, files in os.walk(source / package):
            current = Path(directory)

            folders[:] = [
                name for name in folders
                if name not in {
                    "tests", "__pycache__", "data",
                    "logs", ".git", ".venv",
                }
                and not name.startswith(".")
                and not (current / name).is_symlink()
                and not (current / name).is_junction()
            ]

            for name in files:
                item = current / name

                if item.suffix not in {
                    ".py", ".html", ".css", ".js",
                }:
                    continue

                if item.is_symlink() or item.is_junction():
                    continue

                target = root / item.relative_to(source)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, target)

    (root / ".isolated-test").write_text("OK")


async def test_real_managed_jarvis(tmp_path):
    await _real_managed_jarvis(tmp_path, hybrid=False)


async def test_real_managed_hybrid_jarvis(tmp_path):
    if os.name != "nt":
        import pytest
        pytest.skip("Windows WSL required")

    await _real_managed_jarvis(tmp_path, hybrid=True)


async def _real_managed_jarvis(tmp_path, *, hybrid):
    root = tmp_path / "isolated_runtime"
    copy_project(root)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    import secrets

    password = secrets.token_urlsafe(32)

    program = PROGRAM.replace(
        '"JARVIS_PASSWORD": secrets.token_urlsafe(32),',
        f'"JARVIS_PASSWORD": {password!r},\n'
        f'    "JARVIS_LINUX_WORKER_ENABLED": "{int(hybrid)}",',
        1,
    )

    backend = PythonProcessBackend(
        ("-c", program, str(port)),
        root,
        windows_job=os.name == "nt",
        health_auth=True,
    )

    monitor = RuntimeHealthMonitor(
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
    )

    journal = RuntimeJournal(root / "runtime.sqlite3")
    lock = RuntimeInstanceLock(root / "runtime.lock")

    supervisor = RuntimeSupervisor(
        backend,
        RestartPolicy(
            max_consecutive_failures=1,
            initial_delay=0.1,
            max_delay=0.1,
        ),
        monitor=monitor,
        journal=journal,
        instance_lock=lock,
        grace_seconds=15,
    )

    task = asyncio.create_task(supervisor.run())

    try:
        async with asyncio.timeout(60):
            while True:
                state = supervisor.snapshot()

                assert not task.done(), (
                    f"Runtime stopped: {state.state}; "
                    f"log: {root / 'runtime-output.log'}"
                )

                if (
                    state.state == RuntimeState.RUNNING
                    and state.health is not None
                    and state.health.ready
                    and state.pid is not None
                    and state.instance_id is not None
                ):
                    break

                await asyncio.sleep(0.1)

        assert state.starts == 1
        assert lock.acquired

        print("REAL JARVIS READY")

        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}",
            timeout=5,
            trust_env=False,
        ) as client:
            response = await client.get("/api/health/live")
            assert response.status_code == 401

            response = await client.get("/api/health/ready")
            assert response.status_code == 401

            response = await client.get("/api/system/stats")
            assert response.status_code == 401

            payload = {"arguments": {"source": "value = 42"}}
            route = "/api/tools/hybrid_syntax_check"

            response = await client.post(route, json=payload)
            assert response.status_code == 401

            response = await client.post(
                "/api/auth/login", json={"password": password}
            )
            assert response.status_code == 200

            names = (await client.get("/api/tools")).json()["tools"]

            assert ("hybrid_syntax_check" in names) is hybrid
            assert ("linux_syntax_check" in names) is hybrid

            if hybrid:
                for source, expected in [
                    ("raise RuntimeError('MUST NEVER EXECUTE')", True),
                    ("def broken(:", False),
                ]:
                    response = await client.post(
                        route,
                        json={"arguments": {"source": source}},
                        timeout=120,
                    )

                    assert response.status_code == 200
                    answer = response.json()
                    assert answer["success"] is expected
                    assert answer["output"]["environment"] == "linux"

                print("AUTHORIZED LINUX EXECUTION OK")
                print("HTTP SYNTAX DIAGNOSTICS OK")

        print("AUTHORIZATION OK")
        print("INSTANCE IDENTITY OK")

        data = root / "development_manager/storage/data"

        assert (data / "test_kb.sqlite3").is_file()
        assert (data / "feedback.sqlite3").is_file()
        assert (data / "token_usage.sqlite3").is_file()
        assert not (root / ".env").exists()

        print("ISOLATED DATABASES OK")

    finally:
        supervisor.request_stop()
        result = await asyncio.wait_for(task, timeout=30)

    assert result.state == RuntimeState.STOPPED
    assert result.pid is None
    assert result.starts == 1
    assert result.health_failures == 0
    assert result.last_exit.exit_code == 0
    assert result.last_exit.requested_stop
    assert not result.last_exit.forced
    assert (root / "shutdown.ok").is_file()

    assert not lock.acquired

    events = journal.list_recent()

    assert [event.kind for event in reversed(events)] == [
        RuntimeEventKind.STARTED,
        RuntimeEventKind.EXITED,
        RuntimeEventKind.STOPPED,
    ]

    print("RUNTIME JOURNAL OK")
    print("GRACEFUL SHUTDOWN OK")
    print("INSTANCE LOCK RELEASED")
    database = data / "linux_worker" / "queue.sqlite3"

    if hybrid:
        from development_manager.execution.linux_worker_queue import LinuxWorkerQueueStore

        store = LinuxWorkerQueueStore(database)
        summary = store.summary()

        assert summary.passed == 1
        assert summary.failed == 1
        assert store.current() is None

        print("PERSISTENT HYBRID QUEUE OK")
    else:
        assert not database.exists()
        print("DISABLED WORKER ISOLATION OK")

    print("MANAGED JARVIS RUNTIME OK")


async def test_real_jarvis_crash_recovery(tmp_path):
    root = tmp_path / "crash_recovery"
    copy_project(root)

    marker = "    server.run()"

    assert PROGRAM.count(marker) == 1

    program = PROGRAM.replace(
        marker,
        """
    def crash_watcher():
        import time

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

    backend = PythonProcessBackend(
        ("-c", program, str(port)),
        root,
        windows_job=os.name == "nt",
        health_auth=True,
    )

    monitor = RuntimeHealthMonitor(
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
    )

    journal = RuntimeJournal(root / "runtime.sqlite3")
    lock = RuntimeInstanceLock(root / "runtime.lock")

    supervisor = RuntimeSupervisor(
        backend,
        RestartPolicy(
            max_consecutive_failures=3,
            initial_delay=0.2,
            max_delay=1,
        ),
        monitor=monitor,
        journal=journal,
        instance_lock=lock,
        grace_seconds=15,
    )

    async def wait_ready(starts):
        async with asyncio.timeout(60):
            while True:
                state = supervisor.snapshot()

                assert not task.done(), state.state

                if (
                    state.starts == starts
                    and state.state == RuntimeState.RUNNING
                    and state.health is not None
                    and state.health.ready
                    and state.pid is not None
                    and state.instance_id is not None
                ):
                    return state

                await asyncio.sleep(0.1)

    task = asyncio.create_task(supervisor.run())

    try:
        first = await wait_ready(1)

        print("FIRST JARVIS INSTANCE READY")

        (root / "crash.trigger").write_text("CRASH")

        second = await wait_ready(2)

        assert second.instance_id != first.instance_id
        assert second.last_exit.exit_code == 17
        assert not second.last_exit.requested_stop
        assert lock.acquired

        print("CRASH DETECTED")
        print("AUTOMATIC RESTART OK")
        print("NEW INSTANCE IDENTITY OK")

        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}",
            timeout=5,
            trust_env=False,
        ) as client:
            response = await client.get("/api/system/stats")
            assert response.status_code == 401

        print("AUTHORIZATION PRESERVED")

    finally:
        supervisor.request_stop()
        result = await asyncio.wait_for(task, timeout=30)

    assert result.state == RuntimeState.STOPPED
    assert result.starts == 2
    assert result.pid is None
    assert result.last_exit.exit_code == 0
    assert not result.last_exit.forced
    assert not lock.acquired
    assert (root / "shutdown.ok").is_file()

    events = list(reversed(journal.list_recent()))

    assert [event.kind for event in events] == [
        RuntimeEventKind.STARTED,
        RuntimeEventKind.EXITED,
        RuntimeEventKind.RESTART_SCHEDULED,
        RuntimeEventKind.STARTED,
        RuntimeEventKind.EXITED,
        RuntimeEventKind.STOPPED,
    ]

    assert events[1].exit_code == 17

    print("RECOVERY JOURNAL OK")
    print("GRACEFUL SHUTDOWN OK")
    print("REAL JARVIS CRASH RECOVERY OK")


async def test_materialized_jarvis_release(tmp_path):
    import hashlib

    from development_manager.execution.release_activation import (
        ActivationSnapshot,
        ResolvedActiveRelease,
    )
    from development_manager.execution.release_validator import (
        ReleaseFile,
        ValidatedRelease,
    )
    from development_manager.execution.runtime_release_builder import (
        RuntimeReleaseBuilder,
    )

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

    target = "jarvis/gateway/api/server.py"

    original = baseline[target]

    updated = original + (
        b"\n\nfrom pathlib import Path as RuntimeTestPath\n"
        b"RuntimeTestPath('release-executed.ok').write_text('RELEASE OK')\n"
    )

    release_id = "a" * 64

    resolved = ResolvedActiveRelease(
        snapshot=ActivationSnapshot(release_id, None, 1),
        release=ValidatedRelease(
            transaction_id="b" * 32,
            revision="c" * 40,
            manifest_sha256=release_id,
            preflight_digest="d" * 64,
            files=(
                ReleaseFile(
                    target,
                    hashlib.sha256(updated).hexdigest(),
                    updated,
                ),
            ),
        ),
    )

    builder = RuntimeReleaseBuilder()
    image = builder.build(baseline, resolved)

    root = builder.materialize(
        image,
        image.digest,
        tmp_path / "runtime_release",
    )

    (root / ".isolated-test").write_text("OK")

    assert (source / target).read_bytes() == original
    assert (root / target).read_bytes() == updated
    assert not (root / ".env").exists()

    print("RUNTIME RELEASE BUILT")

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    backend = PythonProcessBackend(
        ("-c", PROGRAM, str(port)),
        root,
        windows_job=os.name == "nt",
        health_auth=True,
    )

    monitor = RuntimeHealthMonitor(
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
    )

    journal = RuntimeJournal(root / "runtime.sqlite3")
    lock = RuntimeInstanceLock(root / "runtime.lock")

    supervisor = RuntimeSupervisor(
        backend,
        RestartPolicy(
            max_consecutive_failures=1,
            initial_delay=0.1,
            max_delay=0.1,
        ),
        monitor=monitor,
        journal=journal,
        instance_lock=lock,
        grace_seconds=15,
    )

    task = asyncio.create_task(supervisor.run())

    try:
        async with asyncio.timeout(60):
            while True:
                state = supervisor.snapshot()

                assert not task.done(), (
                    f"Runtime stopped: {state.state}; "
                    f"log: {root / 'runtime-output.log'}"
                )

                if (
                    state.state == RuntimeState.RUNNING
                    and state.health is not None
                    and state.health.ready
                    and state.pid is not None
                    and state.instance_id is not None
                ):
                    break

                await asyncio.sleep(0.1)

        assert (root / "release-executed.ok").read_text() == "RELEASE OK"
        assert not (source / "release-executed.ok").exists()
        assert (source / target).read_bytes() == original
        assert state.starts == 1

        print("NEW RELEASE EXECUTED")
        print("BASELINE UNCHANGED")
        print("REAL RELEASE READY")

    finally:
        supervisor.request_stop()
        result = await asyncio.wait_for(task, timeout=30)

    assert result.state == RuntimeState.STOPPED
    assert result.last_exit.exit_code == 0
    assert not result.last_exit.forced
    assert not lock.acquired
    assert (root / "shutdown.ok").is_file()

    print("RELEASE SHUTDOWN OK")
    print("REAL RUNTIME RELEASE OK")
