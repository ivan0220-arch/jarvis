import sqlite3

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace

import pytest

from development_manager.tests.test_testing_selector import make_env, full
from development_manager.execution.testing_profiles import TestPlatform as Platform
from development_manager.execution.testing_scheduler import TestScheduler as Scheduler
from development_manager.execution.testing_schedule_store import (
    TestScheduleStore as Store,
    ScheduleState as State,
)


@pytest.fixture
def env(tmp_path):
    selector, impact = make_env()

    plan = selector.select(
        full(impact),
        available_platforms=(Platform.WINDOWS, Platform.LINUX),
    )

    schedule = Scheduler().build(plan)
    path = tmp_path / "schedule.sqlite3"

    owner = object()

    store = Store(
        path, schedule, create=True,
        owner_authorizer=lambda context: context is owner,
    )

    store.approve(schedule.digest, owner_context=owner)

    return store, path, schedule


def test_fifo(env):
    store, _, _ = env

    for position, state in enumerate((
        State.PASSED, State.FAILED, State.PASSED,
    )):
        attempt = store.claim_next()

        assert attempt.position == position
        assert store.claim_next() is None

        store.finish(position, attempt.attempt_id, state)

    assert store.claim_next() is None


def test_reopen_running(env):
    store, path, schedule = env
    attempt = store.claim_next()

    reopened = Store(path, schedule)

    assert reopened.snapshot()[0] == attempt
    assert reopened.claim_next() is None

    reopened.finish(0, attempt.attempt_id, State.PASSED)
    assert reopened.claim_next().position == 1


def test_changed_schedule(env):
    _, path, schedule = env

    with pytest.raises(RuntimeError):
        Store(path, replace(schedule, tasks=tuple(reversed(schedule.tasks))))


def test_concurrent_claim(env):
    store, _, _ = env

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: store.claim_next(), range(2)))

    assert sum(item is not None for item in results) == 1


@pytest.mark.parametrize("state", [
    State.ERROR,
    State.TIMEOUT,
    State.BLOCKED,
])
def test_failure_stops_schedule(env, state):
    store, _, _ = env

    attempt = store.claim_next()
    store.finish(0, attempt.attempt_id, state)

    assert store.claim_next() is None
    assert store.snapshot()[1].state is State.QUEUED


def test_missing_database(env, tmp_path):
    _, _, schedule = env

    path = tmp_path / "missing.sqlite3"

    with pytest.raises(sqlite3.OperationalError):
        Store(path, schedule)

    assert not path.exists()


def test_wrong_attempt(env):
    store, _, _ = env
    attempt = store.claim_next()

    with pytest.raises(RuntimeError):
        store.finish(0, "0" * 32, State.PASSED)

    assert store.snapshot()[0] == attempt


def test_corrupted_order(env):
    _, path, schedule = env

    with closing(sqlite3.connect(path)) as conn:
        with conn:
            conn.execute("""
                UPDATE schedule_tasks
                SET state = 'passed', attempt_id = ?
                WHERE position = 1
            """, ("a" * 32,))

    with pytest.raises(RuntimeError):
        Store(path, schedule)


def test_unapproved_schedule(env, tmp_path):
    _, _, schedule = env

    store = Store(tmp_path / "unapproved.sqlite3", schedule, create=True)

    assert not store.approved

    with pytest.raises(RuntimeError):
        store.claim_next()

    with pytest.raises(PermissionError):
        store.approve(schedule.digest, owner_context=object())


def test_owner_approval(env, tmp_path):
    _, _, schedule = env
    owner = object()
    path = tmp_path / "approval.sqlite3"

    store = Store(
        path, schedule, create=True,
        owner_authorizer=lambda context: context is owner,
    )

    with pytest.raises(PermissionError):
        store.approve(schedule.digest, owner_context=object())

    with pytest.raises(ValueError):
        store.approve("0" * 64, owner_context=owner)

    approval = store.approve(schedule.digest, owner_context=owner)

    assert len(approval) == 32
    assert store.approve(schedule.digest, owner_context=owner) == approval

    reopened = Store(path, schedule)

    assert reopened.approved
    assert reopened.claim_next().position == 0


def test_invalid_approval_record(env):
    _, path, schedule = env

    with closing(sqlite3.connect(path)) as conn:
        with conn:
            conn.execute("UPDATE schedule_meta SET approval_id = 'invalid'")

    with pytest.raises(RuntimeError):
        Store(path, schedule)


def test_legacy_requires_approval(env, tmp_path):
    _, _, schedule = env
    path = tmp_path / "legacy.sqlite3"

    Store(path, schedule, create=True)

    with closing(sqlite3.connect(path)) as conn:
        with conn:
            conn.execute("ALTER TABLE schedule_meta DROP COLUMN approval_id")

    restored = Store(path, schedule)

    assert not restored.approved

    with pytest.raises(RuntimeError):
        restored.claim_next()
