import asyncio
import socket
import os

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

from development_manager.execution.runtime_health import (
    RuntimeHealthProbe,
)

from development_manager.execution.runtime_health_monitor import (
    RuntimeHealthMonitor,
    RuntimeHealthPolicy,
    HealthFailure,
)


SERVER = r"""
import os
import sys
import threading
from pathlib import Path
from http.server import HTTPServer, BaseHTTPRequestHandler

port = int(sys.argv[1])
mode = sys.argv[2]

marker = Path("attempt.txt")

attempt = int(marker.read_text()) + 1 if marker.exists() else 1
marker.write_text(str(attempt))

checks = 0


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        global checks

        if self.path == "/api/health/live":
            status, body = 200, b'{"status":"alive"}'

        else:
            checks += 1

            failing = (
                mode == "never"
                or (mode == "recover" and attempt == 1)
                or (mode == "lose" and attempt == 1 and Path("lose.txt").exists())
            )

            if failing:
                status, body = 503, b'{"status":"not_ready"}'
            else:
                status, body = 200, b'{"status":"ready"}'

        self.send_response(status)
        self.send_header(
            "X-Jarvis-Instance-ID",
            os.environ["JARVIS_RUNTIME_INSTANCE_ID"],
        )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


with HTTPServer(("127.0.0.1", port), Handler) as server:
    def stop():
        sys.stdin.buffer.readline()
        server.shutdown()

    threading.Thread(target=stop, daemon=True).start()

    server.serve_forever(poll_interval=0.02)
"""


def make_supervisor(
    tmp_path, mode, *,
    windows_job=False,
    journal=None,
    instance_lock=None,
):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    backend = PythonProcessBackend(
        ("-c", SERVER, str(port), mode),
        tmp_path,
        windows_job=windows_job,
    )

    monitor = RuntimeHealthMonitor(
        RuntimeHealthProbe(
            port, timeout=3.0,
            require_instance_identity=True,
        ),
        RuntimeHealthPolicy(
            startup_timeout=8,
            check_interval=0.15,
            max_consecutive_failures=2,
        ),
    )

    return RuntimeSupervisor(
        backend,
        RestartPolicy(
            max_consecutive_failures=2,
            initial_delay=0.05,
            max_delay=0.1,
        ),
        monitor=monitor,
        journal=journal,
        instance_lock=instance_lock,
        grace_seconds=1,
    )


async def wait_ready(supervisor, starts=1):
    async with asyncio.timeout(25):
        while True:
            state = supervisor.snapshot()

            if (
                state.starts == starts
                and state.health is not None
                and state.health.ready
                and state.pid is not None
            ):
                return

            await asyncio.sleep(0.02)


async def test_healthy_server(tmp_path):
    supervisor = make_supervisor(tmp_path, "healthy")

    task = asyncio.create_task(supervisor.run())

    try:
        await wait_ready(supervisor)
    finally:
        supervisor.request_stop()
        result = await asyncio.wait_for(task, timeout=10)

    assert result.state == RuntimeState.STOPPED
    assert result.starts == 1
    assert result.health_failures == 0


async def test_startup_failure_restarts(tmp_path):
    supervisor = make_supervisor(tmp_path, "recover")

    task = asyncio.create_task(supervisor.run())

    try:
        await wait_ready(supervisor, starts=2)
    finally:
        supervisor.request_stop()
        result = await asyncio.wait_for(task, timeout=10)

    assert result.state == RuntimeState.STOPPED
    assert result.starts == 2
    assert result.health_failures == 1

    assert result.last_health_failure == HealthFailure.STARTUP_TIMEOUT


async def test_readiness_loss_restarts(tmp_path):
    supervisor = make_supervisor(tmp_path, "lose")

    task = asyncio.create_task(supervisor.run())

    try:
        await wait_ready(supervisor)
        first_id = supervisor.snapshot().instance_id
        assert first_id is not None
        (tmp_path / "lose.txt").write_text("FAIL")
        await wait_ready(supervisor, starts=2)
        assert supervisor.snapshot().instance_id != first_id
    finally:
        supervisor.request_stop()
        result = await asyncio.wait_for(task, timeout=10)

    assert result.starts == 2
    assert result.health_failures == 1

    assert result.last_health_failure == HealthFailure.READINESS_LOST


async def test_permanent_failure_lockout(tmp_path):
    supervisor = make_supervisor(tmp_path, "never")

    result = await asyncio.wait_for(
        supervisor.run(), timeout=35
    )

    assert result.state == RuntimeState.LOCKED_OUT
    assert result.starts == 2
    assert result.health_failures == 2
    assert result.pid is None


async def test_manual_stop_during_startup(tmp_path):
    supervisor = make_supervisor(tmp_path, "never")

    task = asyncio.create_task(supervisor.run())

    try:
        async with asyncio.timeout(5):
            while supervisor.snapshot().state != RuntimeState.RUNNING:
                await asyncio.sleep(0.01)

    finally:
        supervisor.request_stop()
        result = await asyncio.wait_for(task, timeout=10)

    assert result.state == RuntimeState.STOPPED
    assert result.starts == 1
    assert result.health_failures == 0
    assert result.pid is None


@pytest.mark.skipif(
    os.name != "nt",
    reason="Windows Job Objects required",
)
async def test_full_windows_runtime_recovery(tmp_path):
    from development_manager.execution.runtime_journal import (
        RuntimeJournal,
        RuntimeEventKind as Kind,
    )
    from development_manager.execution.runtime_instance_lock import (
        RuntimeInstanceLock,
    )

    journal = RuntimeJournal(
        tmp_path / "runtime.sqlite3"
    )

    lock = RuntimeInstanceLock(
        tmp_path / "runtime.lock"
    )

    supervisor = make_supervisor(
        tmp_path,
        "lose",
        windows_job=True,
        journal=journal,
        instance_lock=lock,
    )

    task = asyncio.create_task(supervisor.run())

    try:
        await wait_ready(supervisor)

        first_id = supervisor.snapshot().instance_id

        assert first_id is not None
        assert lock.acquired

        (tmp_path / "lose.txt").write_text("FAIL")

        await wait_ready(supervisor, starts=2)

        assert supervisor.snapshot().instance_id != first_id
        assert lock.acquired

    finally:
        supervisor.request_stop()
        result = await asyncio.wait_for(task, timeout=15)

    assert result.state == RuntimeState.STOPPED
    assert result.starts == 2
    assert result.health_failures == 1
    assert result.pid is None
    assert not lock.acquired

    events = tuple(reversed(
        journal.list_recent(run_id=result.run_id)
    ))

    assert [event.kind for event in events] == [
        Kind.STARTED,
        Kind.EXITED,
        Kind.RESTART_SCHEDULED,
        Kind.STARTED,
        Kind.EXITED,
        Kind.STOPPED,
    ]

    assert events[1].health_failure == HealthFailure.READINESS_LOST

    print("FULL WINDOWS RUNTIME RECOVERY OK")
