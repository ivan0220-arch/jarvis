import sys

import pytest

from development_manager.tests.test_repair_apply_integration import (
    make_flow, PATH, REVISION, make_request,
    _persistent_repair_apply_rollback,
)
from development_manager.tests.test_release_testing import (
    TEST_PATH, TRUSTED_TEST,
)
from development_manager.execution.linux_pytest_suite import LinuxPytestSuite
from development_manager.execution.linux_worker_queue import LinuxWorkerQueueStore
from development_manager.execution.linux_worker_runtime import LinuxWorkerRuntime
from development_manager.execution.runtime_instance_lock import RuntimeInstanceLock
from development_manager.execution.queued_pytest_backend import QueuedPytestBackend


@pytest.mark.skipif(sys.platform != "win32", reason="Windows WSL required")
async def test_real_queued_repair(tmp_path, monkeypatch):
    original = make_request().targets[0].base_content.encode()

    suite = LinuxPytestSuite(
        REVISION,
        {PATH: original, TEST_PATH: TRUSTED_TEST},
        (TEST_PATH,),
    )

    database = tmp_path / "worker.sqlite3"

    store = LinuxWorkerQueueStore(database, create=True)

    runtime = LinuxWorkerRuntime(
        store,
        RuntimeInstanceLock(tmp_path / "worker.lock"),
        pytest_suite=suite,
        poll_interval=0.1,
    )

    backend = QueuedPytestBackend(runtime, suite)

    try:
        await runtime.start()
        env = await make_flow(test_backend=backend)

    finally:
        await runtime.stop()

    restored = LinuxWorkerQueueStore(database)
    status = restored.summary()

    assert status.finished == 2
    assert status.failed == 1
    assert status.passed == 1
    assert restored.current() is None

    print("REAL FAILED ATTEMPT DETECTED")
    print("CORRECTED CODE PASSED")
    print("PERSISTENT REPAIR QUEUE OK")

    ids = restored.archive_finished()
    assert len(ids) == 2

    records = [restored.get(job_id) for job_id in ids]

    assert {item.result.state.value for item in records} == {
        "passed", "failed"
    }

    for record in records:
        assert record.result.pytest_report
        assert restored.enqueue(record.job) == record

    assert restored.claim_next() is None
    assert restored.summary().total == 0
    assert restored.archive_summary()["total"] == 2

    print("REAL PYTEST ARCHIVE OK")
    print("ARCHIVED JOB REPLAY BLOCKED")


    assert not env.apply.apply(env.result.proposal, None).successful
    print("UNAUTHORIZED APPLY BLOCKED")

    monkeypatch.setenv("JARVIS_REAL_REPAIR_TEST", "1")

    await _persistent_repair_apply_rollback(tmp_path, env)

    print("FULL QUEUED REPAIR LIFECYCLE OK")
