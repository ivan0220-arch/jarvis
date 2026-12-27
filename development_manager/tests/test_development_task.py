import pytest

from development_manager.execution.development_task import (
    DevelopmentTask,
    DevelopmentTaskError,
    DevelopmentTaskState as State,
)


def make_task():
    return DevelopmentTask(
        title="Improve logging",
        description="Optimize log reader",
        acceptance_criteria=(
            "Existing tests pass",
            "New tests cover changes",
        ),
    )


def test_task_creation():
    task = make_task()

    assert task.task_id
    assert task.state == State.CREATED
    assert task.terminal is False
    assert task.created_at.tzinfo is not None


def test_complete_task_lifecycle():
    task = make_task()
    original_id = task.task_id

    for state in (
        State.PLANNED,
        State.APPROVED,
        State.RUNNING,
        State.REVIEW_REQUIRED,
        State.COMPLETED,
    ):
        task = task.transition(state)

    assert task.task_id == original_id
    assert task.state == State.COMPLETED
    assert task.terminal is True


@pytest.mark.parametrize(
    "state",
    [
        State.APPROVED,
        State.RUNNING,
        State.COMPLETED,
    ],
)
def test_cannot_skip_lifecycle_stages(state):
    with pytest.raises(DevelopmentTaskError):
        make_task().transition(state)


@pytest.mark.parametrize(
    "title,description,criteria",
    [
        ("", "Description", ("Test",)),
        ("Title", "", ("Test",)),
        ("Title", "Description", ()),
        ("Title", "Description", ("",)),
    ],
)
def test_invalid_task(title, description, criteria):
    with pytest.raises(DevelopmentTaskError):
        DevelopmentTask(
            title=title,
            description=description,
            acceptance_criteria=criteria,
        )


def test_failure_requires_reason():
    task = make_task()

    for state in (
        State.PLANNED,
        State.APPROVED,
        State.RUNNING,
    ):
        task = task.transition(state)

    with pytest.raises(DevelopmentTaskError):
        task.transition(State.FAILED)

    failed = task.transition(
        State.FAILED,
        reason="Tests failed",
    )

    assert failed.terminal is True
    assert failed.reason == "Tests failed"


def test_cancelled_task_cannot_restart():
    task = make_task().transition(State.CANCELLED)

    assert task.terminal is True

    with pytest.raises(DevelopmentTaskError):
        task.transition(State.RUNNING)


def test_transition_preserves_previous_snapshot():
    original = make_task()
    updated = original.transition(State.PLANNED)

    assert original.state == State.CREATED
    assert updated.state == State.PLANNED
    assert original.task_id == updated.task_id
