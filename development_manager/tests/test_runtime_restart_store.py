import pytest
import sqlite3

from development_manager.execution.restart_policy import (
    RestartPolicy,
)
from development_manager.execution.runtime_restart_store import (
    RuntimeRestartStore,
    RestartStoreError,
)


POLICY = RestartPolicy(
    max_consecutive_failures=3,
    max_restarts=5,
)


def make_store(tmp_path):
    return RuntimeRestartStore(
        tmp_path / "restart.sqlite3",
        POLICY,
        create=True,
    )


def test_initial_state(tmp_path):
    store = make_store(tmp_path)

    state = store.snapshot()

    assert state.consecutive_attempts == 0
    assert not state.pending
    assert not state.locked_out


def test_reservation_survives_restart(tmp_path):
    store = make_store(tmp_path)

    store.reserve()

    reopened = RuntimeRestartStore(
        tmp_path / "restart.sqlite3", POLICY
    )

    assert reopened.snapshot().pending
    assert reopened.snapshot().consecutive_attempts == 1

    assert reopened.recover_pending()
    assert not reopened.snapshot().pending


def test_repeated_crashes_lockout(tmp_path):
    store = make_store(tmp_path)

    for _ in range(3):
        assert store.reserve() is not None

        store = RuntimeRestartStore(
            tmp_path / "restart.sqlite3", POLICY
        )

        assert store.recover_pending()

    assert store.snapshot().locked_out
    assert store.reserve() is None


def test_lockout_survives_restart(tmp_path):
    store = make_store(tmp_path)

    for _ in range(3):
        store.complete(store.reserve(), 1, 0.1)

    reopened = RuntimeRestartStore(
        tmp_path / "restart.sqlite3", POLICY
    )

    assert reopened.snapshot().locked_out
    assert reopened.reserve() is None


def test_normal_stop_clears_budget(tmp_path):
    store = make_store(tmp_path)

    store.complete(store.reserve(), 1, 0.1)
    store.complete(store.reserve(), 0, 0.1)

    state = store.snapshot()

    assert state.consecutive_attempts == 0
    assert state.recent_launches == 0


def test_stable_uptime(tmp_path):
    store = make_store(tmp_path)

    store.complete(store.reserve(), 1, 0.1)
    store.complete(store.reserve(), 1, 120)

    assert store.snapshot().consecutive_attempts == 0


def test_duplicate_reservation_blocked(tmp_path):
    store = make_store(tmp_path)

    store.reserve()

    with pytest.raises(RestartStoreError):
        store.reserve()


def test_wrong_token_blocked(tmp_path):
    store = make_store(tmp_path)

    store.reserve()

    with pytest.raises(RestartStoreError):
        store.complete("wrong-token", 0, 0)

    assert store.snapshot().pending


def test_policy_change_blocked(tmp_path):
    make_store(tmp_path)

    with pytest.raises(RestartStoreError):
        RuntimeRestartStore(
            tmp_path / "restart.sqlite3",
            RestartPolicy(max_consecutive_failures=5),
        )


def test_missing_database_blocked(tmp_path):
    with pytest.raises(sqlite3.OperationalError):
        RuntimeRestartStore(tmp_path / "missing.sqlite3")


def test_clock_rollback_blocked(tmp_path):
    clock = [1000.0]

    store = RuntimeRestartStore(
        tmp_path / "restart.sqlite3",
        create=True,
        clock=lambda: clock[0],
    )

    store.complete(store.reserve(), 1, 0.1)

    clock[0] = 900.0

    with pytest.raises(RestartStoreError):
        store.reserve()


def test_rolling_launch_limit(tmp_path):
    policy = RestartPolicy(
        max_consecutive_failures=10,
        max_restarts=2,
    )

    store = RuntimeRestartStore(
        tmp_path / "restart.sqlite3",
        policy,
        create=True,
    )

    for _ in range(3):
        store.complete(store.reserve(), 1, 120)

    assert store.snapshot().locked_out
    assert store.reserve() is None


def test_unconfirmed_recovery_blocked(tmp_path):
    store = make_store(tmp_path)
    token = store.reserve()

    assert store.pending_attempt() == token
    assert not store.recover_verified()
    assert store.snapshot().pending


def test_wrong_cleanup_identity(tmp_path):
    store = make_store(tmp_path)
    store.reserve()

    with pytest.raises(RestartStoreError):
        store.confirm_cleanup("wrong-token")


def test_cleanup_receipt_persists(tmp_path):
    store = make_store(tmp_path)
    token = store.reserve()

    store.confirm_cleanup(token)

    reopened = RuntimeRestartStore(
        tmp_path / "restart.sqlite3", POLICY
    )

    assert reopened.recover_verified()
    assert not reopened.snapshot().pending
    assert reopened.snapshot().consecutive_attempts == 1


def test_cleanup_receipt_single_use(tmp_path):
    store = make_store(tmp_path)
    token = store.reserve()

    store.confirm_cleanup(token)

    assert store.recover_verified()
    assert not store.recover_verified()

    assert store.reserve() != token
    assert not store.recover_verified()


def test_cleanup_receipt_removed_on_completion(tmp_path):
    store = make_store(tmp_path)
    token = store.reserve()

    store.confirm_cleanup(token)
    store.complete(token, 0, 0)

    assert not store.recover_verified()

    with pytest.raises(RestartStoreError):
        store.confirm_cleanup(token)


def test_verified_crashes_exhaust_budget(tmp_path):
    store = make_store(tmp_path)

    for _ in range(3):
        token = store.reserve()

        store.confirm_cleanup(token)

        assert store.recover_verified()

    assert store.snapshot().locked_out
    assert store.reserve() is None
