import shutil
import sys

import pytest

from development_manager.execution.managed_process import (
    ProcessCleanupUncertain,
)
from development_manager.execution.testing_schedule_store import (
    ScheduleState as State,
)
from development_manager.execution.testing_source_snapshot import (
    TestSourceSnapshot as Snapshot,
)
from development_manager.tests.test_testing_windows_executor import (
    environment as windows_env,
)
from development_manager.tests.test_testing_linux_executor import (
    environment as linux_env,
    PATH,
)


pytestmark = pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows required",
)


async def test_uncertain_windows_cleanup(tmp_path, monkeypatch):
    executor, store, _ = windows_env(tmp_path)
    directories = []

    async def fail(record, root, request):
        directories.append(root.parent)
        raise ProcessCleanupUncertain("Simulated cleanup failure")

    monkeypatch.setattr(executor, "_execute", fail)

    try:
        with pytest.raises(ProcessCleanupUncertain):
            await executor.run_next()

        assert store.snapshot()[0].state == State.RUNNING
        assert directories[0].is_dir()

        assert await executor.run_next() is None

    finally:
        for directory in directories:
            shutil.rmtree(directory)

    print("UNSAFE WINDOWS RESTART BLOCKED")


async def test_missing_linux_job(tmp_path):
    source = b"def test_value():\n    assert True\n"

    executor, store, runtime = linux_env(tmp_path, source)

    snapshot = Snapshot({PATH: source})

    pending = store.claim_next(snapshot=snapshot)

    assert pending.state == State.RUNNING

    with pytest.raises(
        RuntimeError, match="Worker job identity mismatch"
    ):
        await executor.run_next()

    assert store.snapshot()[0] == pending
    assert runtime.get_job(pending.attempt_id) is None

    print("UNSAFE LINUX RESTART BLOCKED")


async def test_windows_infrastructure_error(tmp_path, monkeypatch):
    executor, store, _ = windows_env(tmp_path)

    async def fail(*args):
        raise OSError("Simulated execution failure")

    monkeypatch.setattr(executor, "_execute", fail)

    result = await executor.run_next()

    assert result.state == State.ERROR
    assert await executor.run_next() is None

    print("INFRASTRUCTURE FAILURE BLOCKED")
