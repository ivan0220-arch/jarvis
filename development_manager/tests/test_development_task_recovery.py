import pytest

from development_manager.execution.development_task import (
    DevelopmentTaskState as State,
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

from development_manager.execution.development_task_recovery import (
    DevelopmentTaskRecovery,
)


@pytest.fixture
def manager(tmp_path):
    return DevelopmentTaskManager(
        DevelopmentTaskStorage(tmp_path / "tasks.sqlite3")
    )


def create_task(manager, name, **kwargs):
    return manager.create(
        title=name,
        description="Recovery test",
        acceptance_criteria=("All tests pass",),
        **kwargs,
    )


def advance(manager, task, *states):
    for state in states:
        task = manager.transition(
            task.task_id,
            state,
            expected_state=task.state,
        )

    return task


def make_running(manager, name="Running"):
    return advance(
        manager,
        create_task(manager, name),
        State.PLANNED,
        State.APPROVED,
        State.RUNNING,
    )


def test_recover_empty_storage(manager):
    result = DevelopmentTaskRecovery(manager).recover()

    assert result.recovered_count == 0
    assert result.failed == ()
    assert result.cancelled == ()


def test_running_task_becomes_failed(manager):
    task = make_running(manager)

    result = DevelopmentTaskRecovery(manager).recover()

    restored = manager.get(task.task_id)

    assert restored.state == State.FAILED
    assert "interrupted" in restored.reason
    assert result.failed == (task.task_id,)
    assert result.recovered_count == 1


def test_stale_approval_is_invalidated(manager):
    task = advance(
        manager,
        create_task(manager, "Approved"),
        State.PLANNED,
        State.APPROVED,
    )

    result = DevelopmentTaskRecovery(manager).recover()

    restored = manager.get(task.task_id)

    assert restored.state == State.CANCELLED
    assert "approval" in restored.reason
    assert result.cancelled == (task.task_id,)


def test_created_and_planned_tasks_are_preserved(manager):
    created = create_task(manager, "Created")

    planned = advance(
        manager,
        create_task(manager, "Planned"),
        State.PLANNED,
    )

    DevelopmentTaskRecovery(manager).recover()

    assert manager.get(created.task_id) == created
    assert manager.get(planned.task_id) == planned


def test_review_required_is_preserved(manager):
    running = make_running(manager)

    review = advance(
        manager,
        running,
        State.REVIEW_REQUIRED,
    )

    result = DevelopmentTaskRecovery(manager).recover()

    assert manager.get(review.task_id) == review
    assert result.review_required == (review.task_id,)
    assert result.recovered_count == 0


def test_terminal_tasks_unchanged(manager):
    completed = advance(
        manager,
        make_running(manager, "Completed"),
        State.REVIEW_REQUIRED,
        State.COMPLETED,
    )

    cancelled = advance(
        manager,
        create_task(manager, "Cancelled"),
        State.CANCELLED,
    )

    running = make_running(manager, "Failed")

    failed = manager.transition(
        running.task_id,
        State.FAILED,
        expected_state=State.RUNNING,
        reason="Test failure",
    )

    before = manager.list_tasks()

    result = DevelopmentTaskRecovery(manager).recover()

    assert result.recovered_count == 0
    assert manager.list_tasks() == before
    assert manager.get(completed.task_id) == completed
    assert manager.get(cancelled.task_id) == cancelled
    assert manager.get(failed.task_id) == failed


def test_recovery_is_idempotent(manager):
    task = make_running(manager)

    recovery = DevelopmentTaskRecovery(manager)

    assert recovery.recover().recovered_count == 1

    history = manager.history(task.task_id)

    assert recovery.recover().recovered_count == 0
    assert manager.history(task.task_id) == history


def test_recovery_preserves_previous_history(manager):
    task = make_running(manager)

    previous = manager.history(task.task_id)

    DevelopmentTaskRecovery(manager).recover()

    history = manager.history(task.task_id)

    assert history[:-1] == previous
    assert history[-1].state == State.FAILED
    assert len(history) == len(previous) + 1


def test_recovery_persists_after_second_restart(tmp_path):
    path = tmp_path / "tasks.sqlite3"

    first = DevelopmentTaskManager(
        DevelopmentTaskStorage(path)
    )

    task = make_running(first)

    second = DevelopmentTaskManager(
        DevelopmentTaskStorage(path)
    )

    DevelopmentTaskRecovery(second).recover()

    third = DevelopmentTaskManager(
        DevelopmentTaskStorage(path)
    )

    assert third.get(task.task_id).state == State.FAILED

    assert (
        DevelopmentTaskRecovery(third)
        .recover()
        .recovered_count
    ) == 0


def test_failed_dependency_remains_blocked(manager):
    first = make_running(manager)

    DevelopmentTaskRecovery(manager).recover()

    second = advance(
        manager,
        create_task(
            manager,
            "Dependent",
            depends_on=(first.task_id,),
        ),
        State.PLANNED,
        State.APPROVED,
    )

    queue = DevelopmentTaskQueue(manager)

    assert queue.peek() is None
    assert queue.blocked() == (second,)


def test_storage_failure_is_reported(manager, monkeypatch):
    make_running(manager)

    def fail(*args, **kwargs):
        raise OSError("Storage unavailable")

    monkeypatch.setattr(manager, "transition", fail)

    with pytest.raises(OSError):
        DevelopmentTaskRecovery(manager).recover()
