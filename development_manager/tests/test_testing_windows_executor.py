import sys

import pytest

from development_manager.execution.testing_windows_executor import (
    WindowsTestExecutor,
)
from development_manager.execution.testing_schedule_store import (
    TestScheduleStore as Store,
    ScheduleState as State,
)
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot as Snapshot,
)
from development_manager.tests.test_testing_source_snapshot import (
    schedule, PATH, CONTENT,
)


pytestmark = pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows required",
)

OWNER = object()


def environment(tmp_path, source=CONTENT, approved=True):
    plan = schedule(source)
    snapshot = Snapshot({PATH: source})

    store = Store(
        tmp_path / "schedule.sqlite3",
        plan,
        create=True,
        owner_authorizer=lambda owner: owner is OWNER,
    )

    if approved:
        store.approve(
            snapshot.bind(plan),
            owner_context=OWNER,
            snapshot=snapshot,
        )

    return WindowsTestExecutor(store, snapshot), store, plan


async def test_real_success(tmp_path):
    executor, store, plan = environment(tmp_path)

    result = await executor.run_next()

    assert result.state == State.PASSED
    assert store.snapshot()[0] == result
    assert await executor.run_next() is None

    print("REAL SCHEDULED WINDOWS PYTEST OK")


async def test_real_failure(tmp_path):
    executor, store, _ = environment(
        tmp_path,
        b"def test_value():\n    assert False\n",
    )

    result = await executor.run_next()

    assert result.state == State.FAILED

    print("REAL FUNCTIONAL FAILURE DETECTED")


async def test_unapproved_execution(tmp_path):
    executor, store, _ = environment(
        tmp_path, approved=False
    )

    with pytest.raises(RuntimeError):
        await executor.run_next()

    assert store.snapshot()[0].state == State.QUEUED


async def test_changed_source(tmp_path):
    executor, store, _ = environment(tmp_path)

    changed = Snapshot({
        PATH: CONTENT,
        "jarvis/example.py": b"value = 99",
    })

    executor = WindowsTestExecutor(store, changed)

    with pytest.raises(RuntimeError):
        await executor.run_next()

    assert store.snapshot()[0].state == State.QUEUED


async def test_real_skipped(tmp_path):
    executor, store, _ = environment(
        tmp_path,
        b"import pytest\n"
        b"def test_value():\n    pytest.skip('Unavailable')\n",
    )

    result = await executor.run_next()

    assert result.state == State.BLOCKED


async def test_real_timeout(tmp_path):
    executor, store, _ = environment(
        tmp_path,
        b"import time\n"
        b"def test_value():\n    time.sleep(120)\n",
    )

    result = await executor.run_next()

    assert result.state == State.TIMEOUT

    print("WINDOWS TIMEOUT CLEANUP OK")
