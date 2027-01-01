import sqlite3

from contextlib import closing

import pytest

from development_manager.execution.release_activation import (
    ReleaseActivationError,
)

from development_manager.execution.release_validator import (
    ReleaseValidationError,
)

from development_manager.tests.test_release_activation import (
    env, reopen, snapshot, prepare, activate, second_release,
)

from development_manager.tests.test_release_testing import PATH


@pytest.fixture
async def active_pair(env):
    activate(env)

    env.second = await second_release(env)

    activate(
        env,
        prepare(env, env.second.release_id),
    )

    return env


def rollback(env, plan=None):
    if plan is None:
        plan = env.activation.prepare_rollback(
            owner_context=env.owner,
        )

    return env.activation.rollback(
        plan,
        plan.digest,
        owner_context=env.owner,
    )


async def test_first_activation_rollback(env):
    activate(env)
    result = rollback(env)

    assert result.restored_release_id is None
    assert snapshot(env).active_release_id is None
    assert snapshot(env).generation == 2


async def test_previous_release_restored(active_pair):
    env = active_pair
    result = rollback(env)

    assert result.failed_release_id == env.second.release_id
    assert result.restored_release_id == env.first.release_id
    assert snapshot(env).active_release_id == env.first.release_id
    assert snapshot(env).previous_release_id is None


async def test_no_active_release(env):
    with pytest.raises(ReleaseActivationError):
        rollback(env)


async def test_unauthorized_prepare_rollback(active_pair):
    with pytest.raises(ReleaseActivationError):
        active_pair.activation.prepare_rollback(
            owner_context=object(),
        )


async def test_unauthorized_rollback(active_pair):
    env = active_pair

    plan = env.activation.prepare_rollback(
        owner_context=env.owner,
    )

    with pytest.raises(ReleaseActivationError):
        env.activation.rollback(
            plan, plan.digest, owner_context=object()
        )


async def test_wrong_rollback_digest(active_pair):
    env = active_pair

    plan = env.activation.prepare_rollback(
        owner_context=env.owner,
    )

    with pytest.raises(ReleaseActivationError):
        env.activation.rollback(
            plan, "0" * 64, owner_context=env.owner
        )

    assert snapshot(env).active_release_id == env.second.release_id


async def test_stale_rollback_plan(env):
    activate(env)

    plan = env.activation.prepare_rollback(
        owner_context=env.owner,
    )

    second = await second_release(env)
    activate(env, prepare(env, second.release_id))

    with pytest.raises(ReleaseActivationError):
        rollback(env, plan)


async def test_rollback_replay_blocked(active_pair):
    env = active_pair

    plan = env.activation.prepare_rollback(
        owner_context=env.owner,
    )

    rollback(env, plan)

    with pytest.raises(ReleaseActivationError):
        rollback(env, plan)


async def test_corrupted_active_release_can_rollback(active_pair):
    env = active_pair

    (env.second.receipt.directory / PATH).write_bytes(
        b"broken release\n"
    )

    result = rollback(env)

    assert result.restored_release_id == env.first.release_id


async def test_corrupted_fallback_blocked(active_pair):
    env = active_pair

    (env.first.receipt.directory / PATH).write_bytes(
        b"broken fallback\n"
    )

    with pytest.raises(ReleaseValidationError):
        rollback(env)

    assert snapshot(env).active_release_id == env.second.release_id


async def test_rollback_survives_restart(active_pair):
    env = active_pair

    rollback(env)
    restored = reopen(env)

    assert restored.snapshot(
        owner_context=env.owner,
    ) == snapshot(env)


async def test_rollback_is_atomic(active_pair):
    env = active_pair

    with closing(sqlite3.connect(env.activation_db)) as conn:
        with conn:
            conn.execute("""
                CREATE TRIGGER reject_rollback
                BEFORE UPDATE ON activation_state
                BEGIN
                    SELECT RAISE(ABORT, 'Simulated failure');
                END
            """)

    original = snapshot(env)

    with pytest.raises(sqlite3.IntegrityError):
        rollback(env)

    assert snapshot(env) == original

    with closing(sqlite3.connect(env.activation_db)) as conn:
        assert conn.execute("""
            SELECT COUNT(*) FROM sqlite_master
            WHERE type = 'table'
            AND name = 'release_rollback_history'
        """).fetchone()[0] == 0
