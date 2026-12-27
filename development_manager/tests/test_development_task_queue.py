from concurrent.futures import ThreadPoolExecutor

import pytest

from development_manager.execution.development_task import (
    DevelopmentTaskState as State,
    DevelopmentTaskPriority as Priority,
)

from development_manager.execution.development_task_manager import (
    DevelopmentTaskManager,
)

from development_manager.execution.development_task_storage import (
    DevelopmentTaskStorage,
)

from development_manager.execution.development_task_queue import (
    DevelopmentTaskQueue,
)


@pytest.fixture
def manager():
    return DevelopmentTaskManager()


def create_task(
    manager,
    name,
    priority=Priority.NORMAL,
):
    return manager.create(
        title=name,
        description="Development task",
        acceptance_criteria=("All tests pass",),
        priority=priority,
    )


def approve_task(manager, task):
    planned = manager.transition(
        task.task_id,
        State.PLANNED,
        expected_state=State.CREATED,
    )

    return manager.transition(
        planned.task_id,
        State.APPROVED,
        expected_state=State.PLANNED,
    )


def test_empty_queue(manager):
    queue = DevelopmentTaskQueue(manager)

    assert queue.count() == 0
    assert queue.peek() is None
    assert queue.claim_next() is None
    assert queue.running() == ()


def test_unapproved_tasks_are_excluded(manager):
    queue = DevelopmentTaskQueue(manager)

    create_task(manager, "Created")

    planned = create_task(manager, "Planned")

    manager.transition(
        planned.task_id,
        State.PLANNED,
        expected_state=State.CREATED,
    )

    assert queue.count() == 0
    assert queue.claim_next() is None


def test_queue_priority_order(manager):
    queue = DevelopmentTaskQueue(manager)

    for name, priority in (
        ("Low", Priority.LOW),
        ("Normal", Priority.NORMAL),
        ("Urgent", Priority.URGENT),
        ("High", Priority.HIGH),
    ):
        approve_task(
            manager,
            create_task(manager, name, priority),
        )

    assert [
        task.title for task in queue.pending()
    ] == ["Urgent", "High", "Normal", "Low"]


def test_queue_preserves_fifo(manager):
    queue = DevelopmentTaskQueue(manager)

    for name in ("First", "Second", "Third"):
        approve_task(
            manager,
            create_task(manager, name),
        )

    assert [
        queue.claim_next().title
        for _ in range(3)
    ] == ["First", "Second", "Third"]


def test_peek_does_not_change_state(manager):
    queue = DevelopmentTaskQueue(manager)

    task = approve_task(
        manager,
        create_task(manager, "Task"),
    )

    assert queue.peek() == task
    assert queue.peek() == task
    assert manager.get(task.task_id).state == State.APPROVED
    assert queue.count() == 1


def test_claim_moves_task_to_running(manager):
    queue = DevelopmentTaskQueue(manager)

    task = approve_task(
        manager,
        create_task(manager, "Task"),
    )

    claimed = queue.claim_next()

    assert claimed.task_id == task.task_id
    assert claimed.state == State.RUNNING
    assert queue.count() == 0
    assert queue.running() == (claimed,)
    assert len(manager.history(task.task_id)) == 4


def test_task_cannot_be_claimed_twice(manager):
    queue = DevelopmentTaskQueue(manager)

    approve_task(
        manager,
        create_task(manager, "Task"),
    )

    assert queue.claim_next() is not None
    assert queue.claim_next() is None


def test_cancelled_task_is_excluded(manager):
    queue = DevelopmentTaskQueue(manager)

    task = approve_task(
        manager,
        create_task(manager, "Cancelled"),
    )

    manager.transition(
        task.task_id,
        State.CANCELLED,
        expected_state=State.APPROVED,
    )

    assert queue.count() == 0
    assert queue.claim_next() is None


def test_concurrent_claims(manager):
    queue = DevelopmentTaskQueue(manager)

    tasks = [
        approve_task(
            manager,
            create_task(manager, f"Task {index}"),
        )
        for index in range(10)
    ]

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(
            lambda _: queue.claim_next(),
            range(30),
        ))

    claimed = [
        task for task in results
        if task is not None
    ]

    assert len(claimed) == 10

    assert {
        task.task_id for task in claimed
    } == {
        task.task_id for task in tasks
    }

    assert queue.count() == 0
    assert len(queue.running()) == 10


def test_queue_restored_after_restart(tmp_path):
    path = tmp_path / "tasks.sqlite3"

    manager = DevelopmentTaskManager(
        DevelopmentTaskStorage(path)
    )

    queue = DevelopmentTaskQueue(manager)

    first = approve_task(
        manager,
        create_task(manager, "First"),
    )

    second = approve_task(
        manager,
        create_task(manager, "Second"),
    )

    assert queue.claim_next().task_id == first.task_id

    restarted = DevelopmentTaskManager(
        DevelopmentTaskStorage(path)
    )

    restored_queue = DevelopmentTaskQueue(restarted)

    assert restored_queue.count() == 1
    assert restored_queue.peek().task_id == second.task_id
    assert restored_queue.running()[0].task_id == first.task_id

    claimed = restored_queue.claim_next()

    assert claimed.task_id == second.task_id
    assert claimed.state == State.RUNNING


def test_persistent_concurrent_claims(tmp_path):
    path = tmp_path / "tasks.sqlite3"

    manager = DevelopmentTaskManager(
        DevelopmentTaskStorage(path)
    )

    task = approve_task(
        manager,
        create_task(manager, "Shared task"),
    )

    def claim():
        instance = DevelopmentTaskManager(
            DevelopmentTaskStorage(path)
        )

        return DevelopmentTaskQueue(
            instance
        ).claim_next()

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(
            lambda _: claim(),
            range(20),
        ))

    claimed = [
        result for result in results
        if result is not None
    ]

    assert len(claimed) == 1
    assert claimed[0].task_id == task.task_id
    assert len(manager.history(task.task_id)) == 4


def test_queue_propagates_storage_error(
    manager, monkeypatch
):
    queue = DevelopmentTaskQueue(manager)

    approve_task(
        manager,
        create_task(manager, "Task"),
    )

    def broken(*args, **kwargs):
        raise OSError("Storage unavailable")

    monkeypatch.setattr(manager, "transition", broken)

    with pytest.raises(OSError):
        queue.claim_next()

    assert queue.count() == 1
