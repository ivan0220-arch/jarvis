import pytest

from development_manager.execution.development_task import (
    DevelopmentTaskState as State,
    DevelopmentTaskError,
)

from development_manager.execution.development_task_manager import (
    DevelopmentTaskManager,
)

from development_manager.execution.development_task_storage import (
    DevelopmentTaskStorage,
)


def make_manager(path):
    return DevelopmentTaskManager(
        storage=DevelopmentTaskStorage(path)
    )


def create_task(manager):
    return manager.create(
        title="Improve JARVIS",
        description="Improve component reliability",
        acceptance_criteria=("All tests pass",),
    )


def test_manager_restores_tasks(tmp_path):
    path = tmp_path / "tasks.sqlite3"

    manager = make_manager(path)
    task = create_task(manager)

    restarted = make_manager(path)

    assert restarted.get(task.task_id) == task
    assert restarted.count() == 1


def test_manager_restores_history(tmp_path):
    path = tmp_path / "tasks.sqlite3"

    manager = make_manager(path)
    task = create_task(manager)

    planned = manager.transition(
        task.task_id,
        State.PLANNED,
        expected_state=State.CREATED,
    )

    restarted = make_manager(path)

    assert restarted.history(task.task_id) == (
        task,
        planned,
    )

    assert restarted.get(task.task_id).state == State.PLANNED


def test_managers_share_current_state(tmp_path):
    path = tmp_path / "tasks.sqlite3"

    first = make_manager(path)
    second = make_manager(path)

    task = create_task(first)

    assert second.get(task.task_id) == task

    first.transition(
        task.task_id,
        State.PLANNED,
        expected_state=State.CREATED,
    )

    assert second.get(task.task_id).state == State.PLANNED

    with pytest.raises(DevelopmentTaskError):
        second.transition(
            task.task_id,
            State.APPROVED,
            expected_state=State.CREATED,
        )


def test_manager_persistent_filtering(tmp_path):
    path = tmp_path / "tasks.sqlite3"

    manager = make_manager(path)

    first = create_task(manager)
    second = create_task(manager)

    planned = manager.transition(
        first.task_id,
        State.PLANNED,
        expected_state=State.CREATED,
    )

    restarted = make_manager(path)

    assert restarted.count() == 2
    assert restarted.count(State.CREATED) == 1
    assert restarted.list_tasks(State.CREATED) == (second,)
    assert restarted.list_tasks(State.PLANNED) == (planned,)


def test_manager_storage_failure_is_not_hidden(
    tmp_path, monkeypatch
):
    storage = DevelopmentTaskStorage(
        tmp_path / "tasks.sqlite3"
    )

    manager = DevelopmentTaskManager(storage=storage)

    def fail(task):
        raise OSError("Storage unavailable")

    monkeypatch.setattr(storage, "create", fail)

    with pytest.raises(OSError):
        create_task(manager)

    assert manager.count() == 0


def test_manager_resumes_task_after_restart(tmp_path):
    path = tmp_path / "tasks.sqlite3"

    manager = make_manager(path)
    task = create_task(manager)

    for state in (
        State.PLANNED,
        State.APPROVED,
        State.RUNNING,
    ):
        task = manager.transition(
            task.task_id,
            state,
            expected_state=task.state,
        )

    restarted = make_manager(path)

    restored = restarted.get(task.task_id)

    assert restored.state == State.RUNNING

    reviewed = restarted.transition(
        restored.task_id,
        State.REVIEW_REQUIRED,
        expected_state=State.RUNNING,
    )

    completed = restarted.transition(
        reviewed.task_id,
        State.COMPLETED,
        expected_state=State.REVIEW_REQUIRED,
    )

    assert completed.terminal
    assert manager.get(task.task_id).state == State.COMPLETED
    assert len(manager.history(task.task_id)) == 6
