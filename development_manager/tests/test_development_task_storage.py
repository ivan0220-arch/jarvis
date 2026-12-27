from concurrent.futures import ThreadPoolExecutor

import pytest

from development_manager.execution.development_task import (
    DevelopmentTask,
    DevelopmentTaskState as State,
    DevelopmentTaskError,
)

from development_manager.execution.development_task_storage import (
    DevelopmentTaskStorage,
)


@pytest.fixture
def storage(tmp_path):
    return DevelopmentTaskStorage(
        tmp_path / "development_tasks.sqlite3"
    )


def make_task(storage):
    return storage.create(
        DevelopmentTask(
            title="Improve JARVIS",
            description="Improve reliability",
            acceptance_criteria=("All tests pass",),
        )
    )


def test_create_and_restore(storage):
    task = make_task(storage)
    assert storage.get(task.task_id) == task


def test_persistence_after_restart(storage):
    task = make_task(storage)
    restarted = DevelopmentTaskStorage(storage.path)
    assert restarted.get(task.task_id) == task


def test_empty_storage(storage):
    assert storage.list_tasks() == ()
    assert storage.count() == 0


def test_duplicate_task(storage):
    task = make_task(storage)

    with pytest.raises(DevelopmentTaskError):
        storage.create(task)

    assert storage.count() == 1
    assert len(storage.history(task.task_id)) == 1


def test_unknown_task(storage):
    with pytest.raises(DevelopmentTaskError):
        storage.get("unknown")


def test_unknown_history(storage):
    with pytest.raises(DevelopmentTaskError):
        storage.history("unknown")


def test_transition_persistence(storage):
    task = make_task(storage)

    updated = storage.transition(
        task.task_id,
        State.PLANNED,
        expected_state=State.CREATED,
    )

    restarted = DevelopmentTaskStorage(storage.path)

    assert restarted.get(task.task_id) == updated
    assert restarted.history(task.task_id) == (task, updated)


def test_invalid_transition_rollback(storage):
    task = make_task(storage)

    with pytest.raises(DevelopmentTaskError):
        storage.transition(
            task.task_id,
            State.COMPLETED,
            expected_state=State.CREATED,
        )

    assert storage.get(task.task_id) == task
    assert storage.history(task.task_id) == (task,)


def test_state_conflict(storage):
    task = make_task(storage)

    storage.transition(
        task.task_id,
        State.PLANNED,
        expected_state=State.CREATED,
    )

    with pytest.raises(DevelopmentTaskError):
        storage.transition(
            task.task_id,
            State.APPROVED,
            expected_state=State.CREATED,
        )

    assert len(storage.history(task.task_id)) == 2


def test_list_latest_snapshots(storage):
    first = make_task(storage)
    second = make_task(storage)

    updated = storage.transition(
        first.task_id,
        State.PLANNED,
        expected_state=State.CREATED,
    )

    assert storage.list_tasks() == (updated, second)
    assert storage.list_tasks(State.CREATED) == (second,)
    assert storage.list_tasks(State.PLANNED) == (updated,)


def test_reject_non_created_task(storage):
    task = DevelopmentTask(
        title="Test",
        description="Test task",
        acceptance_criteria=("Success",),
    ).transition(State.PLANNED)

    with pytest.raises(DevelopmentTaskError):
        storage.create(task)

    assert storage.count() == 0


def test_failure_reason_persistence(storage):
    task = make_task(storage)

    for state in (
        State.PLANNED,
        State.APPROVED,
        State.RUNNING,
    ):
        task = storage.transition(
            task.task_id,
            state,
            expected_state=task.state,
        )

    failed = storage.transition(
        task.task_id,
        State.FAILED,
        expected_state=State.RUNNING,
        reason="Tests failed",
    )

    restarted = DevelopmentTaskStorage(storage.path)
    result = restarted.get(failed.task_id)

    assert result.state == State.FAILED
    assert result.reason == "Tests failed"
    assert result.terminal
    assert len(restarted.history(task.task_id)) == 5


def test_concurrent_storage_updates(storage):
    task = make_task(storage)

    def update():
        instance = DevelopmentTaskStorage(storage.path)

        try:
            instance.transition(
                task.task_id,
                State.PLANNED,
                expected_state=State.CREATED,
            )
            return True

        except DevelopmentTaskError:
            return False

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(
            lambda _: update(),
            range(20),
        ))

    assert results.count(True) == 1
    assert results.count(False) == 19
    assert len(storage.history(task.task_id)) == 2


def test_unicode_roundtrip(storage):
    task = storage.create(
        DevelopmentTask(
            title="Развитие JARVIS",
            description="Повышение надежности",
            acceptance_criteria=("Все тесты проходят",),
        )
    )

    assert storage.get(task.task_id) == task
