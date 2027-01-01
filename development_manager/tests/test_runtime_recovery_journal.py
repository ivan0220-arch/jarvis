import asyncio
import sqlite3

from contextlib import closing
from dataclasses import replace

import pytest

from development_manager.execution.release_activation import (
    ReleaseActivationService,
    ReleaseActivationError,
)

from development_manager.execution.runtime_recovery import (
    RuntimeRecoveryPlan,
)

from development_manager.execution.runtime_recovery_journal import (
    RuntimeRecoveryJournal,
)

from development_manager.tests.test_release_activation import (
    env,
    activate,
    prepare,
    second_release,
    snapshot,
    reopen,
)


@pytest.fixture
async def prepared(env):
    activate(env)

    second = await second_release(env)
    activate(env, prepare(env, second.release_id))

    plan = RuntimeRecoveryPlan(
        env.activation.prepare_rollback(
            owner_context=env.owner,
        ),
        "a" * 64,
        "b" * 64,
    )

    return env, plan


def commit(env, plan, service=None):
    journal = RuntimeRecoveryJournal(
        env.activation if service is None else service
    )

    return journal.commit(
        plan,
        plan.digest,
        owner_context=env.owner,
    )


def test_atomic_rollback(prepared):
    env, plan = prepared

    receipt = commit(env, plan)

    assert receipt.restored_release_id == env.first.release_id
    assert snapshot(env).active_release_id == env.first.release_id
    assert snapshot(env).generation == 3


def test_repeated_operation(prepared):
    env, plan = prepared

    first = commit(env, plan)
    second = commit(env, plan)

    assert first == second
    assert snapshot(env).generation == 3


def test_database_reopened(prepared):
    env, plan = prepared

    first = commit(env, plan)
    second = commit(env, plan, reopen(env))

    assert first == second
    assert snapshot(env).generation == 3


def test_unauthorized(prepared):
    env, plan = prepared

    with pytest.raises(ReleaseActivationError):
        RuntimeRecoveryJournal(env.activation).commit(
            plan, plan.digest, owner_context=object()
        )

    assert snapshot(env) == plan.rollback.baseline


def test_changed_plan(prepared):
    env, plan = prepared

    changed = replace(
        plan, fallback_image_digest="c" * 64
    )

    with pytest.raises(ReleaseActivationError):
        RuntimeRecoveryJournal(env.activation).commit(
            changed,
            plan.digest,
            owner_context=env.owner,
        )

    assert snapshot(env) == plan.rollback.baseline


def test_different_operation_after_commit(prepared):
    env, plan = prepared

    commit(env, plan)

    changed = replace(
        plan, fallback_image_digest="c" * 64
    )

    with pytest.raises(ReleaseActivationError):
        commit(env, changed)

    assert snapshot(env).generation == 3


def test_interrupted_transaction(prepared, monkeypatch):
    env, plan = prepared

    original = ReleaseActivationService._rollback_in_transaction

    def interrupted(self, *args, **kwargs):
        original(self, *args, **kwargs)
        raise RuntimeError("Simulated interruption")

    with monkeypatch.context() as patch:
        patch.setattr(
            ReleaseActivationService,
            "_rollback_in_transaction",
            interrupted,
        )

        with pytest.raises(RuntimeError):
            commit(env, plan)

    assert snapshot(env) == plan.rollback.baseline

    receipt = commit(env, plan)

    assert receipt.restored_release_id == env.first.release_id
    assert snapshot(env).generation == 3


def test_corrupted_journal(prepared):
    env, plan = prepared

    commit(env, plan)

    with closing(sqlite3.connect(env.activation_db)) as conn:
        with conn:
            conn.execute("""
                UPDATE runtime_recovery_commits
                SET plan_json = '{}'
            """)

    with pytest.raises(ReleaseActivationError):
        commit(env, plan)


async def test_concurrent_recovery(prepared):
    env, plan = prepared

    first, second = await asyncio.gather(
        asyncio.to_thread(commit, env, plan),
        asyncio.to_thread(commit, env, plan),
    )

    assert first == second
    assert snapshot(env).generation == 3

    print("SINGLE ROLLBACK VERIFIED")


def test_load_committed_plan(prepared):
    env, plan = prepared

    receipt = commit(env, plan)

    restored_plan, restored_receipt = RuntimeRecoveryJournal(
        reopen(env)
    ).load_committed(
        plan.digest,
        owner_context=env.owner,
    )

    assert restored_plan == plan
    assert restored_receipt == receipt
    assert snapshot(env).generation == 3


def test_load_missing_plan(prepared):
    env, plan = prepared

    with pytest.raises(ReleaseActivationError):
        RuntimeRecoveryJournal(env.activation).load_committed(
            plan.digest,
            owner_context=env.owner,
        )

    assert snapshot(env) == plan.rollback.baseline


def test_load_unauthorized(prepared):
    env, plan = prepared

    commit(env, plan)

    with pytest.raises(ReleaseActivationError):
        RuntimeRecoveryJournal(env.activation).load_committed(
            plan.digest,
            owner_context=object(),
        )


def test_load_stale_plan(prepared):
    env, plan = prepared

    commit(env, plan)

    activate(
        env,
        prepare(env, plan.rollback.baseline.active_release_id),
    )

    with pytest.raises(ReleaseActivationError):
        RuntimeRecoveryJournal(env.activation).load_committed(
            plan.digest,
            owner_context=env.owner,
        )

    assert snapshot(env).generation == 4


def test_load_wrong_digest(prepared):
    env, plan = prepared

    commit(env, plan)

    with pytest.raises(ReleaseActivationError):
        RuntimeRecoveryJournal(env.activation).load_committed(
            "0" * 64,
            owner_context=env.owner,
        )
