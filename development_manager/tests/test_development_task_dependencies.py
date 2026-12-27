import pytest

from development_manager.execution.development_task import (
    DevelopmentTask,
    DevelopmentTaskState as State,
    DevelopmentTaskPriority as Priority,
    DevelopmentTaskError,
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


@pytest.fixture(params=["memory", "sqlite"])
def manager(request, tmp_path):
    if request.param == "sqlite":
        return DevelopmentTaskManager(
            DevelopmentTaskStorage(tmp_path / "tasks.sqlite3")
        )

    return DevelopmentTaskManager()


def create(manager, name, **kwargs):
    return manager.create(
        title=name,
        description="Development task",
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


def approve(manager, task):
    return advance(
        manager,
        task,
        State.PLANNED,
        State.APPROVED,
    )


def complete(manager, task):
    return advance(
        manager,
        task,
        State.PLANNED,
        State.APPROVED,
        State.RUNNING,
        State.REVIEW_REQUIRED,
        State.COMPLETED,
    )


def test_dependency_creation(manager):
    first = create(manager, "First")

    second = create(
        manager,
        "Second",
        depends_on=(first.task_id,),
    )

    assert second.depends_on == (first.task_id,)
    assert not manager.dependencies_satisfied(second.task_id)


def test_unknown_dependency_rejected(manager):
    with pytest.raises(DevelopmentTaskError):
        create(
            manager,
            "Invalid",
            depends_on=("unknown-task",),
        )

    assert manager.count() == 0


def test_blocked_task_cannot_run(manager):
    first = create(manager, "First")

    second = approve(
        manager,
        create(
            manager,
            "Second",
            depends_on=(first.task_id,),
        ),
    )

    with pytest.raises(DevelopmentTaskError):
        manager.transition(
            second.task_id,
            State.RUNNING,
            expected_state=State.APPROVED,
        )

    assert manager.get(second.task_id).state == State.APPROVED


def test_dependency_completion_unblocks_task(manager):
    first = create(manager, "First")

    second = approve(
        manager,
        create(
            manager,
            "Second",
            depends_on=(first.task_id,),
        ),
    )

    queue = DevelopmentTaskQueue(manager)

    assert queue.pending() == ()
    assert queue.blocked() == (second,)

    complete(manager, first)

    assert queue.blocked() == ()
    assert queue.peek() == second
    assert queue.claim_next().task_id == second.task_id


def test_all_dependencies_must_complete(manager):
    first = create(manager, "First")
    second = create(manager, "Second")

    third = approve(
        manager,
        create(
            manager,
            "Third",
            depends_on=(
                first.task_id,
                second.task_id,
            ),
        ),
    )

    complete(manager, first)

    assert not manager.dependencies_satisfied(third.task_id)

    complete(manager, second)

    assert manager.dependencies_satisfied(third.task_id)


def test_priority_does_not_override_dependencies(manager):
    first = approve(
        manager,
        create(manager, "First", priority=Priority.LOW),
    )

    urgent = approve(
        manager,
        create(
            manager,
            "Urgent",
            priority=Priority.URGENT,
            depends_on=(first.task_id,),
        ),
    )

    queue = DevelopmentTaskQueue(manager)

    assert queue.peek() == first
    assert queue.blocked() == (urgent,)


def test_failed_dependency_remains_blocked(manager):
    first = create(manager, "First")

    running = advance(
        manager,
        first,
        State.PLANNED,
        State.APPROVED,
        State.RUNNING,
    )

    manager.transition(
        running.task_id,
        State.FAILED,
        expected_state=State.RUNNING,
        reason="Tests failed",
    )

    second = approve(
        manager,
        create(
            manager,
            "Second",
            depends_on=(first.task_id,),
        ),
    )

    queue = DevelopmentTaskQueue(manager)

    assert queue.claim_next() is None
    assert queue.blocked() == (second,)


def test_duplicate_dependencies_rejected(manager):
    first = create(manager, "First")

    with pytest.raises(DevelopmentTaskError):
        create(
            manager,
            "Invalid",
            depends_on=(first.task_id, first.task_id),
        )


def test_self_dependency_rejected():
    with pytest.raises(DevelopmentTaskError):
        DevelopmentTask(
            task_id="SELF",
            title="Invalid",
            description="Self dependency",
            acceptance_criteria=("Success",),
            depends_on=("SELF",),
        )


def test_dependencies_persist_after_restart(tmp_path):
    path = tmp_path / "tasks.sqlite3"

    manager = DevelopmentTaskManager(
        DevelopmentTaskStorage(path)
    )

    first = create(manager, "First")

    second = create(
        manager,
        "Second",
        depends_on=(first.task_id,),
    )

    restored = DevelopmentTaskManager(
        DevelopmentTaskStorage(path)
    )

    assert restored.get(second.task_id).depends_on == (
        first.task_id,
    )

    assert not restored.dependencies_satisfied(second.task_id)

    complete(restored, first)

    assert restored.dependencies_satisfied(second.task_id)
