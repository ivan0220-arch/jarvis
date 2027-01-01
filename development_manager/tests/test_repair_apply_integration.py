import asyncio

from dataclasses import replace
from types import SimpleNamespace

import pytest

from development_manager.tests.test_autonomous_repair import (
    ProbeGenerator, make_request, PATH, REVISION,
)
from development_manager.tests.test_model_repair_integration import (
    make_backend,
)
from development_manager.execution.autonomous_repair import (
    AutonomousRepairService, RepairState,
)
from development_manager.execution.automatic_testing import (
    AutomaticTestingService,
)
from development_manager.execution.change_review import (
    ChangeReviewService,
)
from development_manager.execution.change_owner_approval import (
    ChangeOwnerApproval,
)
from development_manager.execution.controlled_apply import (
    ControlledApplyService, ApplyState,
)
from development_manager.execution.change_rollback import (
    ControlledRollbackService, RollbackState,
)
from development_manager.execution.memory_apply_backend import (
    MemoryApplyBackend,
)


async def make_flow(memory_revision=REVISION, *, test_backend=None):
    request = make_request()

    original = request.targets[0].base_content.encode()

    reviewer = ChangeReviewService(
        AutomaticTestingService(
            make_backend() if test_backend is None else test_backend
        )
    )

    repair = AutonomousRepairService(
        ProbeGenerator([41, 42]),
        reviewer,
    )

    result = await repair.run(
        request,
        baseline_revision=REVISION,
    )

    assert result.state == RepairState.READY_FOR_OWNER
    assert len(result.attempts) == 2

    owner = object()

    def authorize(context):
        return context is owner

    approval = ChangeOwnerApproval(
        reviewer,
        owner_authorizer=authorize,
        timeout=5.0,
    )

    memory = MemoryApplyBackend(
        memory_revision,
        {PATH: original},
    )

    return SimpleNamespace(
        result=result,
        original=original,
        owner=owner,
        approval=approval,
        memory=memory,
        apply=ControlledApplyService(approval, memory),
        rollback=ControlledRollbackService(
            memory, owner_authorizer=authorize
        ),
    )


def content(env):
    return env.memory.snapshot((PATH,)).files[0].content


async def begin_approval(env):
    task = asyncio.create_task(
        env.approval.request_approval(
            env.result.review.review_id,
            env.result.review.digest,
        )
    )

    try:
        async with asyncio.timeout(3):
            while True:
                requests = env.approval.list_pending()

                if requests:
                    return task, requests[0]

                if task.done():
                    raise AssertionError("Approval not pending")

                await asyncio.sleep(0.01)

    except BaseException:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        raise


def decide(env, pending, grant, *, owner=None, digest=None):
    return env.approval.decide(
        pending.review_id,
        pending.request_id,
        pending.review_digest if digest is None else digest,
        owner_context=env.owner if owner is None else owner,
        grant=grant,
    )


async def authorize(env, grant=True):
    task, pending = await begin_approval(env)

    try:
        assert decide(env, pending, grant)
        return await asyncio.wait_for(task, timeout=3)

    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

async def test_full_repair_apply_rollback():
    env = await make_flow()

    assert content(env) == env.original

    permit = await authorize(env)
    assert permit is not None

    applied = env.apply.apply(env.result.proposal, permit)

    assert applied.state == ApplyState.APPLIED
    assert b"return 42" in content(env)

    transaction = applied.transaction_id

    plan = env.rollback.inspect(
        transaction, owner_context=env.owner
    )

    assert plan is not None

    restored = env.rollback.rollback(
        transaction,
        plan.digest,
        owner_context=env.owner,
    )

    assert restored.state == RollbackState.ROLLED_BACK
    assert content(env) == env.original

    print("REPAIR OK")
    print("OWNER APPROVAL OK")
    print("CONTROLLED APPLY OK")
    print("ROLLBACK OK")


async def test_owner_rejection():
    env = await make_flow()

    permit = await authorize(env, grant=False)

    assert permit is None
    assert content(env) == env.original


async def test_unauthorized_owner():
    env = await make_flow()
    task, pending = await begin_approval(env)

    try:
        assert not decide(
            env, pending, True, owner=object()
        )

        assert content(env) == env.original
        assert decide(env, pending, False)

        assert await asyncio.wait_for(task, 3) is None

    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_wrong_review_digest():
    env = await make_flow()
    task, pending = await begin_approval(env)

    try:
        assert not decide(
            env, pending, True, digest="0" * 64
        )

        assert decide(env, pending, False)
        assert await asyncio.wait_for(task, 3) is None

    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def test_no_permit():
    env = await make_flow()

    result = env.apply.apply(env.result.proposal, None)

    assert not result.successful
    assert content(env) == env.original


async def test_permit_cannot_be_reused():
    env = await make_flow()
    permit = await authorize(env)

    first = env.apply.apply(env.result.proposal, permit)
    assert first.successful

    snapshot = env.memory.snapshot((PATH,))

    second = env.apply.apply(env.result.proposal, permit)

    assert not second.successful
    assert env.memory.snapshot((PATH,)) == snapshot


async def test_modified_proposal_blocked():
    env = await make_flow()
    permit = await authorize(env)

    proposal = env.result.proposal
    change = replace(
        proposal.changes[0],
        content="def value():\n    return 99\n",
    )

    modified = replace(proposal, changes=(change,))

    applied = env.apply.apply(modified, permit)

    assert not applied.successful
    assert content(env) == env.original


async def test_stale_baseline_blocked():
    env = await make_flow(memory_revision="b" * 40)
    permit = await authorize(env)

    applied = env.apply.apply(env.result.proposal, permit)

    assert not applied.successful
    assert content(env) == env.original


async def test_rollback_requires_owner():
    env = await make_flow()
    permit = await authorize(env)

    applied = env.apply.apply(env.result.proposal, permit)
    assert applied.successful

    transaction = applied.transaction_id

    plan = env.rollback.inspect(
        transaction, owner_context=env.owner
    )
    assert plan is not None

    denied = env.rollback.rollback(
        transaction,
        plan.digest,
        owner_context=object(),
    )

    assert denied.state == RollbackState.BLOCKED
    assert b"return 42" in content(env)


async def test_persistent_repair_apply_rollback(tmp_path):
    await _persistent_repair_apply_rollback(tmp_path, await make_flow())


async def _persistent_repair_apply_rollback(tmp_path, env):
    import asyncio

    from development_manager.execution.sqlite_apply_backend import (
        SQLiteApplyBackend,
    )

    from development_manager.execution.controlled_apply import (
        ControlledApplyService,
    )

    from development_manager.execution.change_rollback import (
        ControlledRollbackService,
        RollbackState,
    )

    from development_manager.tests.test_autonomous_repair import (
        PATH, REVISION,
    )


    database = tmp_path / "persistent_repair.sqlite3"

    backend = SQLiteApplyBackend(
        database,
        REVISION,
        {PATH: env.original},
    )

    review = env.result.review

    pending_task = asyncio.create_task(
        env.approval.request_approval(
            review.review_id,
            review.digest,
        )
    )

    try:
        async with asyncio.timeout(5):
            while not env.approval.list_pending():
                await asyncio.sleep(0.01)

        pending = env.approval.list_pending()[0]

        assert env.approval.decide(
            review.review_id,
            pending.request_id,
            review.digest,
            owner_context=env.owner,
            grant=True,
        )

        permit = await pending_task

    finally:
        if not pending_task.done():
            pending_task.cancel()
            await asyncio.gather(
                pending_task,
                return_exceptions=True,
            )

    assert permit is not None

    service = ControlledApplyService(
        env.approval, backend
    )

    applied = service.apply(
        env.result.proposal,
        permit,
    )

    assert applied.successful

    reopened = SQLiteApplyBackend(database)

    snapshot = reopened.snapshot((PATH,))

    assert snapshot.files[0].content == (
        env.result.proposal.changes[0].content.encode("utf-8")
    )

    assert snapshot.baseline_revision == applied.receipt.new_revision

    from development_manager.execution.controlled_workspace_export import (
        ControlledWorkspaceExport,
    )

    export_root = tmp_path / "exports"
    export_root.mkdir()

    exporter = ControlledWorkspaceExport(
        reopened,
        export_root,
        owner_authorizer=lambda context: context is env.owner,
    )

    export_plan = reopened.get_rollback_plan(applied.transaction_id)

    exported = exporter.export(
        applied.transaction_id,
        export_plan.digest,
        owner_context=env.owner,
    )

    assert (exported.directory / PATH).read_bytes() == (
        env.result.proposal.changes[0].content.encode("utf-8")
    )

    assert (exported.directory / "manifest.json").is_file()

    print("FILESYSTEM EXPORT OK")

    from development_manager.execution.filesystem_apply_preflight import (
        FilesystemApplyPreflight,
    )

    from development_manager.execution.versioned_filesystem_apply import (
        VersionedFilesystemApply,
    )

    workspace = tmp_path / "workspace"
    workspace.mkdir()

    original_file = workspace / PATH
    original_file.parent.mkdir(parents=True, exist_ok=True)
    original_file.write_bytes(env.original)

    from development_manager.tests.test_release_testing import (
        TEST_PATH, TRUSTED_TEST,
    )

    trusted_test = workspace / TEST_PATH
    trusted_test.parent.mkdir(parents=True, exist_ok=True)
    trusted_test.write_bytes(TRUSTED_TEST)

    release_baseline = {
        PATH: env.original,
        TEST_PATH: TRUSTED_TEST,
    }


    releases = tmp_path / "releases"
    releases.mkdir()

    preflight = FilesystemApplyPreflight(
        reopened,
        workspace,
        export_root,
        owner_authorizer=lambda context: context is env.owner,
    )

    apply_plan = preflight.check(
        exported,
        export_plan.digest,
        owner_context=env.owner,
    )

    versioned = VersionedFilesystemApply(
        preflight,
        releases,
    )

    release = versioned.apply(
        exported,
        export_plan.digest,
        apply_plan.digest,
        owner_context=env.owner,
        baseline_files=release_baseline,
    )

    assert (release.directory / PATH).read_bytes() == (
        env.result.proposal.changes[0].content.encode("utf-8")
    )

    assert original_file.read_bytes() == env.original
    assert (release.directory / "manifest.json").is_file()

    print("VERSIONED FILESYSTEM APPLY OK")

    import os

    from development_manager.execution.release_validator import ReleaseValidator
    from development_manager.execution.release_testing import ReleaseTestingService
    from development_manager.execution.release_manager import ReleaseManager
    from development_manager.execution.release_activation import ReleaseActivationService
    from development_manager.execution.release_health import ReleaseHealthCheck
    from development_manager.execution.release_trial import ReleaseTrialService, TrialState

    from development_manager.tests.test_release_testing import (
        ProbeBackend as ReleaseProbeBackend,
    )

    authorize = lambda context: context is env.owner

    validator = ReleaseValidator(releases)

    tester = ReleaseTestingService(
        validator,
        baseline_revision=REVISION,
        baseline=release_baseline,
        test_paths=(TEST_PATH,),
        backend=(
            None
            if os.getenv("JARVIS_REAL_REPAIR_TEST") == "1"
            else ReleaseProbeBackend()
        ),
    )

    registry = ReleaseManager(
        tmp_path / "release_registry.sqlite3",
        validator,
        tester,
        owner_authorizer=authorize,
        create=True,
    )

    registered = await registry.register(
        release,
        release.manifest_sha256,
        owner_context=env.owner,
    )

    activation = ReleaseActivationService(
        tmp_path / "activation.sqlite3",
        registry,
        validator,
        required_suite_digest=tester.suite_digest,
        owner_authorizer=authorize,
        create=True,
    )

    trial = ReleaseTrialService(
        activation,
        ReleaseHealthCheck(registry, tester),
    )

    trial_plan = trial.prepare(
        registered.release_id,
        owner_context=env.owner,
    )

    activated = await trial.run(
        trial_plan,
        trial_plan.digest,
        owner_context=env.owner,
    )

    assert activated.state == TrialState.ACTIVATED

    assert activation.snapshot(
        owner_context=env.owner,
    ).active_release_id == registered.release_id

    recovery = activation.prepare_rollback(
        owner_context=env.owner,
    )

    activation.rollback(
        recovery,
        recovery.digest,
        owner_context=env.owner,
    )

    assert activation.snapshot(
        owner_context=env.owner,
    ).active_release_id is None

    print("RELEASE LIFECYCLE OK")




    rollback_service = ControlledRollbackService(
        reopened,
        owner_authorizer=lambda context: context is env.owner,
    )

    plan = rollback_service.inspect(
        applied.transaction_id,
        owner_context=env.owner,
    )

    assert plan is not None

    denied = rollback_service.rollback(
        applied.transaction_id,
        plan.digest,
        owner_context=object(),
    )

    assert denied.state == RollbackState.BLOCKED

    restored = rollback_service.rollback(
        applied.transaction_id,
        plan.digest,
        owner_context=env.owner,
    )

    assert restored.successful

    final = SQLiteApplyBackend(database)

    assert final.snapshot((PATH,)).files[0].content == env.original

    replay = ControlledApplyService(
        env.approval, final
    ).apply(env.result.proposal, permit)

    assert not replay.successful

    print("PERSISTENT REPAIR OK")
    print("OWNER CONTROL OK")
    print("ROLLBACK OK")
