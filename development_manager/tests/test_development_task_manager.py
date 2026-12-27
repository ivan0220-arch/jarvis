from concurrent.futures import ThreadPoolExecutor

import pytest

from development_manager.execution.development_task import (
    DevelopmentTaskState as State,
    DevelopmentTaskError,
)
from development_manager.execution.development_task_manager import (
    DevelopmentTaskManager,
)


@pytest.fixture
def manager():
    return DevelopmentTaskManager()


def create_task(manager):
    return manager.create(
        title="Improve JARVIS",
        description="Improve component reliability",
        acceptance_criteria=("All tests pass",),
    )


def test_create_task(manager):
    task = create_task(manager)

    assert task.state == State.CREATED
    assert manager.get(task.task_id) == task
    assert manager.count() == 1


def test_unique_task_ids(manager):
    first = create_task(manager)
    second = create_task(manager)

    assert first.task_id != second.task_id
    assert manager.count() == 2


def test_unknown_task(manager):
    with pytest.raises(DevelopmentTaskError):
        manager.get("unknown")


def test_empty_manager(manager):
    assert manager.list_tasks() == ()
    assert manager.count() == 0


def test_list_tasks(manager):
    first = create_task(manager)
    second = create_task(manager)

    assert manager.list_tasks() == (first, second)


def test_filter_by_state(manager):
    first = create_task(manager)
    second = create_task(manager)

    planned = manager.transition(
        first.task_id,
        State.PLANNED,
        expected_state=State.CREATED,
    )

    assert manager.list_tasks(State.PLANNED) == (planned,)
    assert manager.list_tasks(State.CREATED) == (second,)
    assert manager.count(State.PLANNED) == 1


def test_transition_updates_task(manager):
    task = create_task(manager)

    updated = manager.transition(
        task.task_id,
        State.PLANNED,
        expected_state=State.CREATED,
    )

    assert updated.state == State.PLANNED
    assert manager.get(task.task_id) == updated
    assert task.state == State.CREATED


def test_invalid_transition(manager):
    task = create_task(manager)

    with pytest.raises(DevelopmentTaskError):
        manager.transition(
            task.task_id,
            State.COMPLETED,
            expected_state=State.CREATED,
        )

    assert manager.get(task.task_id) == task
    assert manager.history(task.task_id) == (task,)


def test_state_conflict(manager):
    task = create_task(manager)

    manager.transition(
        task.task_id,
        State.PLANNED,
        expected_state=State.CREATED,
    )

    with pytest.raises(DevelopmentTaskError):
        manager.transition(
            task.task_id,
            State.APPROVED,
            expected_state=State.CREATED,
        )


def test_task_history(manager):
    task = create_task(manager)

    planned = manager.transition(
        task.task_id,
        State.PLANNED,
        expected_state=State.CREATED,
    )

    approved = manager.transition(
        task.task_id,
        State.APPROVED,
        expected_state=State.PLANNED,
    )

    assert manager.history(task.task_id) == (
        task,
        planned,
        approved,
    )


def test_unknown_task_history(manager):
    with pytest.raises(DevelopmentTaskError):
        manager.history("unknown")


def test_complete_lifecycle(manager):
    task = create_task(manager)

    states = (
        State.PLANNED,
        State.APPROVED,
        State.RUNNING,
        State.REVIEW_REQUIRED,
        State.COMPLETED,
    )

    for state in states:
        task = manager.transition(
            task.task_id,
            state,
            expected_state=task.state,
        )

    assert task.state == State.COMPLETED
    assert task.terminal
    assert len(manager.history(task.task_id)) == 6


def test_independent_tasks(manager):
    first = create_task(manager)
    second = create_task(manager)

    manager.transition(
        first.task_id,
        State.PLANNED,
        expected_state=State.CREATED,
    )

    assert manager.get(second.task_id).state == State.CREATED


def test_concurrent_transition(manager):
    task = create_task(manager)

    def update():
        try:
            manager.transition(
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
    assert len(manager.history(task.task_id)) == 2
