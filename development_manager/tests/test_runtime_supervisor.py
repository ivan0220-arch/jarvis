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
    RuntimeState as State,
)


def make_supervisor(tmp_path, code, **options):
    policy_options = {
        "initial_delay": 0.02,
        "max_delay": 0.04,
    }

    policy_options.update(options)

    return RuntimeSupervisor(
        PythonProcessBackend(("-c", code), tmp_path),
        RestartPolicy(**policy_options),
        grace_seconds=0.1,
    )


async def run(supervisor):
    return await asyncio.wait_for(
        supervisor.run(), timeout=15
    )


async def wait_state(supervisor, state):
    async with asyncio.timeout(5):
        while supervisor.snapshot().state != state:
            await asyncio.sleep(0.01)


def test_initial_state(tmp_path):
    supervisor = make_supervisor(tmp_path, "pass")

    assert supervisor.snapshot().state == State.IDLE
    assert supervisor.snapshot().pid is None


async def test_normal_exit_no_restart(tmp_path):
    supervisor = make_supervisor(tmp_path, "pass")

    result = await run(supervisor)

    assert result.state == State.STOPPED
    assert result.starts == 1
    assert result.last_exit.exit_code == 0


async def test_repeated_failures_lockout(tmp_path):
    supervisor = make_supervisor(
        tmp_path, "raise SystemExit(1)"
    )

    result = await run(supervisor)

    assert result.state == State.LOCKED_OUT
    assert result.starts == 3
    assert result.pid is None


async def test_restart_recovers_process(tmp_path):
    code = """
from pathlib import Path
p = Path("attempt.marker")
if p.exists():
    raise SystemExit(0)
p.write_text("first")
raise SystemExit(1)
"""

    supervisor = make_supervisor(tmp_path, code)
    result = await run(supervisor)

    assert result.state == State.STOPPED
    assert result.starts == 2


async def test_stop_before_start(tmp_path):
    supervisor = make_supervisor(tmp_path, "pass")
    supervisor.request_stop()

    result = await run(supervisor)

    assert result.state == State.STOPPED
    assert result.starts == 0


async def test_stop_running_process(tmp_path):
    supervisor = make_supervisor(
        tmp_path,
        "import sys; sys.stdin.buffer.readline()",
    )

    task = asyncio.create_task(run(supervisor))

    try:
        await wait_state(supervisor, State.RUNNING)
    finally:
        supervisor.request_stop()

    result = await task

    assert result.state == State.STOPPED
    assert result.starts == 1
    assert result.pid is None


async def test_stop_during_backoff(tmp_path):
    supervisor = make_supervisor(
        tmp_path,
        "raise SystemExit(1)",
        initial_delay=10,
        max_delay=10,
    )

    task = asyncio.create_task(run(supervisor))

    try:
        await wait_state(supervisor, State.BACKOFF)
    finally:
        supervisor.request_stop()

    result = await asyncio.wait_for(task, timeout=5)

    assert result.state == State.STOPPED
    assert result.starts == 1


async def test_cancelled_supervisor_cleans_process(tmp_path):
    supervisor = make_supervisor(
        tmp_path, "import time; time.sleep(60)"
    )

    task = asyncio.create_task(supervisor.run())

    await wait_state(supervisor, State.RUNNING)

    child = supervisor._child

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert not child.running
    assert supervisor.snapshot().pid is None


async def test_supervisor_single_use(tmp_path):
    supervisor = make_supervisor(tmp_path, "pass")

    await run(supervisor)

    with pytest.raises(RuntimeError):
        await supervisor.run()


async def test_concurrent_run_blocked(tmp_path):
    supervisor = make_supervisor(
        tmp_path,
        "import sys; sys.stdin.buffer.readline()",
    )

    task = asyncio.create_task(run(supervisor))

    try:
        await wait_state(supervisor, State.RUNNING)

        with pytest.raises(RuntimeError):
            await supervisor.run()

    finally:
        supervisor.request_stop()
        await task


async def test_launch_failures_bounded(tmp_path):
    supervisor = make_supervisor(tmp_path, "pass")

    async def unavailable():
        raise OSError("Simulated launch failure")

    supervisor._backend.start = unavailable

    result = await run(supervisor)

    assert result.state == State.LOCKED_OUT
    assert result.starts == 0
    assert result.launch_failures == 3


async def test_unresponsive_process_forced_stop(tmp_path):
    supervisor = make_supervisor(
        tmp_path, "import time; time.sleep(60)"
    )

    task = asyncio.create_task(run(supervisor))

    try:
        await wait_state(supervisor, State.RUNNING)
    finally:
        supervisor.request_stop()

    result = await task

    assert result.state == State.STOPPED
    assert result.last_exit.forced
    assert result.pid is None


async def test_rolling_restart_budget(tmp_path):
    supervisor = make_supervisor(
        tmp_path,
        "raise SystemExit(1)",
        stable_uptime=0.001,
        max_restarts=1,
    )

    result = await run(supervisor)

    assert result.state == State.LOCKED_OUT
    assert result.starts == 2


async def test_cancel_during_launch(tmp_path):
    supervisor = make_supervisor(
        tmp_path, "import time; time.sleep(60)"
    )

    started = asyncio.Event()
    release = asyncio.Event()
    original_start = supervisor._backend.start
    children = []

    async def delayed_start():
        started.set()

        await release.wait()

        child = await original_start()
        children.append(child)

        return child

    supervisor._backend.start = delayed_start

    task = asyncio.create_task(supervisor.run())

    await asyncio.wait_for(started.wait(), timeout=5)

    task.cancel()
    release.set()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert len(children) == 1
    assert not children[0].running
    assert supervisor.snapshot().pid is None
