import pytest

from development_manager.execution.release_activation import (
    ReleaseActivationError,
)

from development_manager.execution.runtime_recovery_journal import (
    RuntimeRecoveryJournal,
)

from development_manager.execution.runtime_restart_store import (
    RuntimeRestartStore,
)

from development_manager.tests.test_runtime_recovery_journal import (
    env, prepared, commit,
)


@pytest.fixture
def launch(prepared, tmp_path):
    env, plan = prepared

    commit(env, plan)

    store = RuntimeRestartStore(
        tmp_path / "fallback-restart.sqlite3",
        create=True,
    )

    return env, plan, store


def claim(launch, *, resume=False, store=None):
    env, plan, original = launch

    RuntimeRecoveryJournal(env.activation).claim_launch(
        plan.digest,
        original if store is None else store,
        owner_context=env.owner,
        resume=resume,
    )


def test_same_store_recovery(launch):
    env, plan, store = launch

    claim(launch)

    claim(
        launch,
        resume=True,
        store=RuntimeRestartStore(store.db_path),
    )


def test_duplicate_launch_rejected(launch):
    claim(launch)

    with pytest.raises(ReleaseActivationError):
        claim(launch)


def test_replaced_store_rejected(launch):
    env, plan, store = launch

    claim(launch)

    store.db_path.unlink()

    replacement = RuntimeRestartStore(
        store.db_path,
        create=True,
    )

    with pytest.raises(ReleaseActivationError):
        claim(launch, resume=True, store=replacement)


def test_manual_stop_blocks_recovery(launch):
    env, plan, store = launch

    claim(launch)

    store.record_stop_request()

    with pytest.raises(ReleaseActivationError):
        claim(launch, resume=True)


def test_normal_exit_blocks_recovery(launch):
    env, plan, store = launch

    claim(launch)

    store.complete(store.reserve(), 0, 0)

    with pytest.raises(ReleaseActivationError):
        claim(launch, resume=True)


def test_finished_launch_rejected(launch):
    env, plan, store = launch

    claim(launch)

    RuntimeRecoveryJournal(env.activation).finish_launch(
        plan.digest,
        owner_context=env.owner,
    )

    with pytest.raises(ReleaseActivationError):
        claim(launch, resume=True)


def test_legacy_recovery_rejected(launch):
    env, plan, store = launch

    RuntimeRecoveryJournal(env.activation).claim_launch(
        plan.digest,
        None,
        owner_context=env.owner,
    )

    with pytest.raises(ReleaseActivationError):
        claim(launch, resume=True)


def test_pending_store_not_bound_as_new(launch):
    env, plan, store = launch

    store.reserve()

    with pytest.raises(ReleaseActivationError):
        claim(launch)


def test_existing_pending_store_binding_preserved(launch):
    env, plan, store = launch

    claim(launch)

    token = store.reserve()

    claim(launch, resume=True)

    assert store.pending_attempt() == token
    assert store.snapshot().consecutive_attempts == 1
