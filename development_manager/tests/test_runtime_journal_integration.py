import asyncio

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
from development_manager.execution.runtime_journal import (
    RuntimeJournal,
    RuntimeEventKind as Kind,
)


def setup(tmp_path, program):
    journal = RuntimeJournal(
        tmp_path / "runtime.sqlite3"
    )

    supervisor = RuntimeSupervisor(
        PythonProcessBackend(
            ("-c", program), tmp_path
        ),
        RestartPolicy(
            max_consecutive_failures=2,
            initial_delay=0.05,
            max_delay=0.1,
        ),
        journal=journal,
        grace_seconds=1,
    )

    return supervisor, journal


def events(journal):
    return tuple(reversed(journal.list_recent()))


async def test_normal_exit(tmp_path):
    supervisor, journal = setup(tmp_path, "pass")

    result = await supervisor.run()
    history = events(journal)

    assert result.state == RuntimeState.STOPPED
    assert [e.kind for e in history] == [
        Kind.STARTED, Kind.EXITED, Kind.STOPPED
    ]
    assert history[0].instance_id == history[1].instance_id
    assert history[1].exit_code == 0
    assert all(e.run_id == result.run_id for e in history)


async def test_restart_history(tmp_path):
    program = """
from pathlib import Path
p = Path("attempt.txt")
if not p.exists():
    p.write_text("1")
    raise SystemExit(1)
"""

    supervisor, journal = setup(tmp_path, program)

    result = await supervisor.run()
    history = events(journal)

    assert result.starts == 2

    assert [e.kind for e in history] == [
        Kind.STARTED,
        Kind.EXITED,
        Kind.RESTART_SCHEDULED,
        Kind.STARTED,
        Kind.EXITED,
        Kind.STOPPED,
    ]

    assert history[0].instance_id != history[3].instance_id
    assert history[1].exit_code == 1
    assert history[4].exit_code == 0


async def test_lockout_history(tmp_path):
    supervisor, journal = setup(
        tmp_path, "raise SystemExit(1)"
    )

    result = await supervisor.run()

    assert result.state == RuntimeState.LOCKED_OUT
    assert events(journal)[-1].kind == Kind.LOCKED_OUT


async def test_manual_stop(tmp_path):
    supervisor, journal = setup(
        tmp_path, "import sys; sys.stdin.buffer.readline()"
    )

    task = asyncio.create_task(supervisor.run())

    try:
        async with asyncio.timeout(10):
            while supervisor.snapshot().state != RuntimeState.RUNNING:
                await asyncio.sleep(0.02)

    finally:
        supervisor.request_stop()
        result = await asyncio.wait_for(task, timeout=10)

    assert result.state == RuntimeState.STOPPED

    assert [e.kind for e in events(journal)] == [
        Kind.STARTED, Kind.EXITED, Kind.STOPPED
    ]


async def test_launch_failure(tmp_path, monkeypatch):
    async def fail(self):
        raise OSError("Simulated launch failure")

    monkeypatch.setattr(PythonProcessBackend, "start", fail)

    supervisor, journal = setup(tmp_path, "pass")

    result = await supervisor.run()

    assert result.state == RuntimeState.LOCKED_OUT
    assert result.starts == 0

    assert [e.kind for e in events(journal)] == [
        Kind.LAUNCH_FAILED,
        Kind.RESTART_SCHEDULED,
        Kind.LAUNCH_FAILED,
        Kind.LOCKED_OUT,
    ]


async def test_journal_failure(tmp_path, monkeypatch):
    original = RuntimeJournal.record

    def fail(self, kind, **details):
        if kind == Kind.STARTED:
            raise OSError("Simulated journal failure")

        return original(self, kind, **details)

    monkeypatch.setattr(RuntimeJournal, "record", fail)

    supervisor, journal = setup(
        tmp_path, "import sys; sys.stdin.buffer.readline()"
    )

    result = await supervisor.run()

    assert result.state == RuntimeState.ERROR
    assert result.pid is None
    assert events(journal)[-1].kind == Kind.ERROR
