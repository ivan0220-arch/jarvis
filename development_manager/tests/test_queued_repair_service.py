import sys
from types import SimpleNamespace

import pytest

from development_manager.tests.test_autonomous_repair import (
    ProbeGenerator, make_request, PATH, REVISION,
)
from development_manager.tests.test_release_testing import TEST_PATH, TRUSTED_TEST
from development_manager.tests.test_repair_apply_integration import authorize

from development_manager.execution.autonomous_repair import RepairState
from development_manager.execution.linux_pytest_suite import LinuxPytestSuite
from development_manager.execution.linux_worker_queue import LinuxWorkerQueueStore
from development_manager.execution.linux_worker_runtime import LinuxWorkerRuntime
from development_manager.execution.runtime_instance_lock import RuntimeInstanceLock
from development_manager.execution.sqlite_apply_backend import SQLiteApplyBackend
from development_manager.execution.queued_repair_service import QueuedRepairService


def make_env(tmp_path, revision=REVISION, changed=False):
    request = make_request()
    original = request.targets[0].base_content.encode()

    suite = LinuxPytestSuite(
        REVISION,
        {PATH: original, TEST_PATH: TRUSTED_TEST},
        (TEST_PATH,),
    )

    store = LinuxWorkerQueueStore(
        tmp_path / "queue.sqlite3", create=True
    )

    runtime = LinuxWorkerRuntime(
        store,
        RuntimeInstanceLock(tmp_path / "worker.lock"),
        pytest_suite=suite,
        poll_interval=0.1,
    )

    database = tmp_path / "workspace.sqlite3"

    workspace = SQLiteApplyBackend(
        database, revision,
        {PATH: b"value = 99\n" if changed else original},
    )

    owner = object()

    service = QueuedRepairService(
        runtime, suite, ProbeGenerator([41, 42]), workspace,
        owner_authorizer=lambda context: context is owner,
        approval_timeout=5,
    )

    return SimpleNamespace(
        request=request, original=original, runtime=runtime,
        store=store, workspace=workspace, owner=owner,
        service=service, approval=service.approval, database=database,
    )


@pytest.mark.parametrize("case", [
    "unauthorized",
    "inactive",
    "wrong_revision",
    "changed_content",
])
async def test_blocked(tmp_path, case):
    env = make_env(
        tmp_path,
        revision="b" * 40 if case == "wrong_revision" else REVISION,
        changed=case == "changed_content",
    )

    if case != "inactive":
        await env.runtime.start()

    try:
        result = await env.service.prepare(
            env.request,
            owner_context=object() if case == "unauthorized" else env.owner,
        )

        assert result.state == RepairState.BLOCKED
        assert env.store.summary().total == 0

    finally:
        await env.runtime.stop()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows WSL required")
async def test_real_repair_service(tmp_path):
    env = make_env(tmp_path)

    await env.runtime.start()

    try:
        env.result = await env.service.prepare(
            env.request, owner_context=env.owner
        )

        assert env.result.state == RepairState.READY_FOR_OWNER
        assert len(env.result.attempts) == 2

        summary = env.store.summary()
        assert summary.failed == 1
        assert summary.passed == 1

        assert env.workspace.snapshot((PATH,)).files[0].content == env.original

        proposal = env.result.proposal
        assert not env.service.apply.apply(proposal, None).successful

        print("PREPARATION WITHOUT MODIFICATION OK")

        permit = await authorize(env)
        assert permit is not None

        applied = env.service.apply.apply(proposal, permit)
        assert applied.successful

        reopened = SQLiteApplyBackend(env.database)
        assert b"return 42" in reopened.snapshot((PATH,)).files[0].content

        print("AUTHORIZED PERSISTENT APPLY OK")

        stale = await env.service.prepare(
            env.request, owner_context=env.owner
        )
        assert stale.state == RepairState.BLOCKED

        plan = env.service.rollback.inspect(
            applied.transaction_id, owner_context=env.owner
        )

        restored = env.service.rollback.rollback(
            applied.transaction_id,
            plan.digest,
            owner_context=env.owner,
        )

        assert restored.successful
        assert reopened.snapshot((PATH,)).files[0].content == env.original

        print("CONTROLLED ROLLBACK OK")
        print("UNIFIED REPAIR SERVICE OK")

    finally:
        await env.runtime.stop()
