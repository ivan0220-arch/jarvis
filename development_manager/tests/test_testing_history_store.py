import sqlite3

from contextlib import closing

import pytest

from development_manager.execution.testing_history_store import (
    TestHistoryStore as History,
)
from development_manager.execution.testing_schedule_store import (
    ScheduleState as State,
)
from development_manager.tests.test_testing_diagnostics import (
    environment,
    mark,
)


@pytest.fixture
def env(tmp_path):
    execution = environment(tmp_path)
    path = tmp_path / "history.sqlite3"
    history = History(path, create=True)
    return execution, history, path


def test_empty_history(env):
    execution, history, path = env
    assert history.list_recent() == ()


def test_queued_not_recorded(env):
    (store, snapshot), history, path = env
    assert history.capture(store, snapshot) == 0


def test_passed_recorded(env):
    execution, history, path = env
    mark(execution, State.PASSED)
    assert history.capture(*execution) == 1
    assert history.list_recent()[0].entry.state == State.PASSED


def test_duplicate_capture(env):
    execution, history, path = env
    mark(execution, State.PASSED)

    assert history.capture(*execution) == 1
    assert history.capture(*execution) == 0
    assert len(history.list_recent()) == 1

def test_history_survives_restart(env):
    execution, history, path = env
    mark(execution, State.PASSED)

    history.capture(*execution)

    restored = History(path)

    assert restored.list_recent() == history.list_recent()


def test_failed_recorded(env):
    execution, history, path = env
    mark(execution, State.FAILED)

    assert history.capture(*execution) == 1
    assert history.list_recent()[0].entry.state == State.FAILED


def test_running_not_recorded(env):
    execution, history, path = env
    store, snapshot = execution

    assert store.claim_next(snapshot=snapshot) is not None
    assert history.capture(store, snapshot) == 0


def test_corrupted_history(env):
    execution, history, path = env
    mark(execution, State.PASSED)
    history.capture(*execution)

    with closing(sqlite3.connect(path)) as conn:
        with conn:
            conn.execute(
                "UPDATE test_history SET payload = '{}'"
            )

    with pytest.raises(RuntimeError):
        history.list_recent()


def test_missing_database(tmp_path):
    path = tmp_path / "missing.sqlite3"

    with pytest.raises(sqlite3.OperationalError):
        History(path)

    assert not path.exists()
