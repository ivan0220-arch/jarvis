import sqlite3

from contextlib import closing

import pytest

from development_manager.execution.runtime_restart_store import (
    RuntimeRestartStore,
    RestartStoreError,
)


def test_identity_survives_restart(tmp_path):
    path = tmp_path / "restart.sqlite3"
    store = RuntimeRestartStore(path, create=True)

    identity = store.identity()
    token = store.reserve()

    reopened = RuntimeRestartStore(path)

    assert reopened.identity() == identity
    assert reopened.pending_attempt() == token


def test_distinct_stores(tmp_path):
    first = RuntimeRestartStore(
        tmp_path / "first.sqlite3", create=True
    )

    second = RuntimeRestartStore(
        tmp_path / "second.sqlite3", create=True
    )

    assert first.identity().store_id != second.identity().store_id


def test_stop_request_preserves_pending(tmp_path):
    store = RuntimeRestartStore(
        tmp_path / "restart.sqlite3", create=True
    )

    token = store.reserve()
    before = store.snapshot()

    store.record_stop_request()

    assert store.identity().stop_generation == 1
    assert store.pending_attempt() == token
    assert store.snapshot() == before


def test_normal_exit_marks_stop(tmp_path):
    store = RuntimeRestartStore(
        tmp_path / "restart.sqlite3", create=True
    )

    store.complete(store.reserve(), 1, 0)

    assert store.identity().stop_generation == 0

    store.complete(store.reserve(), 0, 0)

    assert store.identity().stop_generation == 1
    assert store.snapshot().consecutive_attempts == 0


def test_replacement_detectable(tmp_path):
    path = tmp_path / "restart.sqlite3"

    store = RuntimeRestartStore(path, create=True)
    identity = store.identity()

    path.unlink()

    replacement = RuntimeRestartStore(path, create=True)

    assert replacement.identity().store_id != identity.store_id


def test_corrupt_identity_rejected(tmp_path):
    path = tmp_path / "restart.sqlite3"
    store = RuntimeRestartStore(path, create=True)

    store.identity()

    with closing(sqlite3.connect(path)) as conn:
        with conn:
            conn.execute("""
                UPDATE restart_identity
                SET store_id = 'invalid'
            """)

    with pytest.raises(RestartStoreError):
        store.identity()
