import asyncio
import sqlite3

from contextlib import closing
from types import SimpleNamespace

import pytest

from development_manager.execution.release_trial import (
    ReleaseTrialService,
    TrialState,
)

from development_manager.execution.release_health import (
    ReleaseHealthCheck,
)

from development_manager.execution.release_activation import (
    ReleaseActivationError,
)

from development_manager.execution.release_validator import (
    ReleaseValidationError,
)

from development_manager.execution.release_manager import (
    ReleaseManagerError,
)

from development_manager.execution.automatic_testing import (
    SandboxTestOutcome,
)

from development_manager.tests.test_release_activation import (
    env, reopen, snapshot, activate, second_release, prepare,
)

from development_manager.tests.test_release_testing import PATH


@pytest.fixture
def trial(env):
    health = ReleaseHealthCheck(
        env.manager, env.release.service
    )

    service = ReleaseTrialService(
        env.activation, health
    )

    return SimpleNamespace(
        env=env,
        health=health,
        service=service,
    )


def plan(trial, release_id=None):
    env = trial.env

    return trial.service.prepare(
        env.first.release_id if release_id is None else release_id,
        owner_context=env.owner,
    )


async def run(trial, prepared=None):
    if prepared is None:
        prepared = plan(trial)

    return await trial.service.run(
        prepared,
        prepared.digest,
        owner_context=trial.env.owner,
    )


def states(trial):
    with closing(sqlite3.connect(trial.env.activation_db)) as conn:
        return [
            row[0] for row in conn.execute(
                "SELECT state FROM release_trials"
            ).fetchall()
        ]


async def test_healthy_trial_activated(trial):
    result = await run(trial)

    assert result.state == TrialState.ACTIVATED
    assert snapshot(trial.env).active_release_id == trial.env.first.release_id
    assert states(trial) == ["committed"]


async def test_failed_first_trial(trial):
    trial.env.release.backend.outcome = SandboxTestOutcome(
        1, 0, 1, 0
    )

    result = await run(trial)

    assert result.state == TrialState.REJECTED
    assert snapshot(trial.env).active_release_id is None
    assert states(trial) == ["aborted"]


async def test_failed_trial_preserves_existing_release(trial):
    env = trial.env

    activate(env)
    second = await second_release(env)

    prepared = plan(trial, second.release_id)
    original = snapshot(env)

    env.release.backend.outcome = SandboxTestOutcome(
        1, 0, 1, 0
    )

    result = await run(trial, prepared)

    assert result.state == TrialState.REJECTED
    assert snapshot(env) == original


async def test_successful_trial_preserves_previous(trial):
    env = trial.env

    activate(env)
    second = await second_release(env)

    result = await run(
        trial, plan(trial, second.release_id)
    )

    assert result.state == TrialState.ACTIVATED
    assert snapshot(env).previous_release_id == env.first.release_id


async def test_wrong_digest_blocked(trial):
    prepared = plan(trial)

    with pytest.raises(ReleaseActivationError):
        await trial.service.run(
            prepared,
            "0" * 64,
            owner_context=trial.env.owner,
        )

    assert states(trial) == []


async def test_unauthorized_trial(trial):
    prepared = plan(trial)

    with pytest.raises(ReleaseActivationError):
        await trial.service.run(
            prepared,
            prepared.digest,
            owner_context=object(),
        )


async def test_cancelled_trial_aborted(trial):
    backend = trial.env.release.backend
    backend.entered.clear()
    backend.wait = True

    task = asyncio.create_task(run(trial))

    await asyncio.wait_for(
        backend.entered.wait(), timeout=5
    )

    assert states(trial) == ["pending"]
    assert snapshot(trial.env).generation == 0

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert states(trial) == ["aborted"]


async def test_concurrent_trial_blocked(trial):
    prepared = plan(trial)

    backend = trial.env.release.backend
    backend.entered.clear()
    backend.wait = True

    task = asyncio.create_task(run(trial, prepared))

    try:
        await asyncio.wait_for(
            backend.entered.wait(), timeout=5
        )

        with pytest.raises(ReleaseActivationError):
            await run(trial, prepared)

    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    assert states(trial) == ["aborted"]


async def test_pending_trial_recovery(trial):
    env = trial.env

    trial.service._begin(plan(trial), env.owner)

    restored = ReleaseTrialService(
        reopen(env), trial.health
    )

    assert restored.recover_pending(
        owner_context=env.owner,
    ) == 1

    assert states(trial) == ["aborted"]
    assert snapshot(env).generation == 0


async def test_committed_trial_survives_recovery(trial):
    await run(trial)

    restored = ReleaseTrialService(
        reopen(trial.env), trial.health
    )

    assert restored.recover_pending(
        owner_context=trial.env.owner,
    ) == 0

    assert states(trial) == ["committed"]


async def test_stale_trial_blocked(trial):
    prepared = plan(trial)

    activate(trial.env)

    with pytest.raises(ReleaseActivationError):
        await run(trial, prepared)


async def test_tampering_during_trial(trial):
    env = trial.env
    original_run = env.release.backend.run_tests

    async def tamper(request, *, timeout_seconds):
        result = await original_run(
            request, timeout_seconds=timeout_seconds
        )

        (env.first.receipt.directory / PATH).write_bytes(
            b"tampered = True\n"
        )

        return result

    env.release.backend.run_tests = tamper

    with pytest.raises(ReleaseValidationError):
        await run(trial)

    assert states(trial) == ["aborted"]
    assert snapshot(env).generation == 0


async def test_owner_revocation_during_trial(trial):
    env = trial.env
    original_run = env.release.backend.run_tests

    async def revoke(request, *, timeout_seconds):
        result = await original_run(
            request, timeout_seconds=timeout_seconds
        )

        env.access["enabled"] = False
        return result

    env.release.backend.run_tests = revoke

    with pytest.raises(ReleaseManagerError):
        await run(trial)

    env.access["enabled"] = True

    assert states(trial) == ["aborted"]
    assert snapshot(env).generation == 0


async def test_atomic_trial_publication(trial):
    env = trial.env

    with closing(sqlite3.connect(env.activation_db)) as conn:
        with conn:
            conn.execute("""
                CREATE TRIGGER reject_trial
                BEFORE UPDATE ON activation_state
                BEGIN
                    SELECT RAISE(ABORT, 'Simulated failure');
                END
            """)

    with pytest.raises(sqlite3.IntegrityError):
        await run(trial)

    assert states(trial) == ["aborted"]
    assert snapshot(env).generation == 0

    with closing(sqlite3.connect(env.activation_db)) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM activation_history"
        ).fetchone()[0] == 0
