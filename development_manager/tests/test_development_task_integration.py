import asyncio

import pytest

from development_manager.execution.development_task import (
    DevelopmentTaskState as State,
    DevelopmentTaskPriority as Priority,
)

from development_manager.execution.development_task_service import (
    DevelopmentTaskService,
)


@pytest.fixture
def service(tmp_path):
    return DevelopmentTaskService(
        tmp_path / "development_tasks.sqlite3",
        approval_timeout=5,
    )


def create(service, title, **kwargs):
    return service.create_task(
        title=title,
        description="JARVIS development",
        acceptance_criteria=("All tests pass",),
        **kwargs,
    )


async def decide(service, task):
    service.plan_task(task.task_id)

    waiting = asyncio.create_task(
        service.request_approval(task.task_id)
    )

    async def wait_pending():
        while True:
            pending = service.approval_system.list_pending()

            for request in pending:
                if request.step_id == task.task_id:
                    return request

            await asyncio.sleep(0.01)

    try:
        request = await asyncio.wait_for(
            wait_pending(),
            timeout=3,
        )

        service.approval_system.grant(request.request_id)

        return await asyncio.wait_for(waiting, timeout=3)

    finally:
        if not waiting.done():
            waiting.cancel()
            await asyncio.gather(
                waiting,
                return_exceptions=True,
            )


async def test_development_task_full_pipeline(service):
    task = create(service, "Improve JARVIS")

    assert task.state == State.CREATED
    assert service.claim_next() is None

    approved = await decide(service, task)

    assert approved.state == State.APPROVED

    claimed = service.claim_next()

    assert claimed.task_id == task.task_id
    assert claimed.state == State.RUNNING

    reviewed = service.mark_review_required(
        claimed.task_id
    )

    assert reviewed.state == State.REVIEW_REQUIRED

    assert [
        item.state
        for item in service.history(task.task_id)
    ] == [
        State.CREATED,
        State.PLANNED,
        State.APPROVED,
        State.RUNNING,
        State.REVIEW_REQUIRED,
    ]


async def test_service_priority_queue(service):
    low = create(
        service,
        "Low",
        priority=Priority.LOW,
    )

    urgent = create(
        service,
        "Urgent",
        priority=Priority.URGENT,
    )

    await decide(service, low)
    await decide(service, urgent)

    assert service.claim_next().task_id == urgent.task_id
    assert service.claim_next().task_id == low.task_id
    assert service.claim_next() is None


async def test_service_dependency_protection(service):
    first = create(service, "First")

    second = create(
        service,
        "Second",
        priority=Priority.URGENT,
        depends_on=(first.task_id,),
    )

    await decide(service, first)
    await decide(service, second)

    assert service.claim_next().task_id == first.task_id

    service.mark_review_required(first.task_id)

    assert service.claim_next() is None
    assert service.blocked()[0].task_id == second.task_id


async def test_service_records_execution_failure(service):
    task = create(service, "Broken task")

    await decide(service, task)

    service.claim_next()

    failed = service.fail_task(
        task.task_id,
        "Automated tests failed",
    )

    assert failed.state == State.FAILED
    assert failed.reason == "Automated tests failed"
    assert service.running() == ()


async def test_service_recovers_interrupted_task(tmp_path):
    path = tmp_path / "tasks.sqlite3"

    first = DevelopmentTaskService(path, approval_timeout=5)

    task = create(first, "Interrupted")

    await decide(first, task)

    first.claim_next()

    second = DevelopmentTaskService(
        path,
        recover_interrupted=True,
    )

    assert second.get(task.task_id).state == State.FAILED
    assert second.recovery_result.failed == (task.task_id,)
    assert second.claim_next() is None


async def test_service_invalidates_old_approval(tmp_path):
    path = tmp_path / "tasks.sqlite3"

    first = DevelopmentTaskService(path, approval_timeout=5)

    task = create(first, "Approved before restart")

    await decide(first, task)

    second = DevelopmentTaskService(
        path,
        recover_interrupted=True,
    )

    assert second.get(task.task_id).state == State.CANCELLED

    assert second.recovery_result.cancelled == (
        task.task_id,
    )

    assert second.claim_next() is None
