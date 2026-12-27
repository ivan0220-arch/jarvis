import asyncio

import pytest

from development_manager.execution.development_task import (
    DevelopmentTaskState as State,
    DevelopmentTaskError,
)

from development_manager.execution.development_task_manager import (
    DevelopmentTaskManager,
)

from development_manager.execution.development_task_approval import (
    DevelopmentTaskApproval,
)


def planned_task(manager):
    task = manager.create(
        title="Improve JARVIS",
        description="Improve component reliability",
        acceptance_criteria=("All tests pass",),
    )

    return manager.transition(
        task.task_id,
        State.PLANNED,
        expected_state=State.CREATED,
    )


async def pending_request(service):
    async def wait():
        while True:
            pending = service.approval_system.list_pending()

            if pending:
                return pending[0]

            await asyncio.sleep(0.01)

    return await asyncio.wait_for(wait(), timeout=3)


async def test_manual_approval_required(monkeypatch):
    monkeypatch.setenv("DM_AUTO_APPROVE", "1")

    manager = DevelopmentTaskManager()
    service = DevelopmentTaskApproval(manager, timeout=5)

    task = planned_task(manager)

    running = asyncio.create_task(
        service.request_approval(task.task_id)
    )

    try:
        request = await pending_request(service)

        assert request.step_id == task.task_id
        assert manager.get(task.task_id).state == State.PLANNED
        assert service.queue().claim_next() is None

        service.approval_system.grant(request.request_id)

        approved = await asyncio.wait_for(running, timeout=3)

        assert approved.state == State.APPROVED
        assert service.is_verified(task.task_id)

        claimed = service.queue().claim_next()

        assert claimed.state == State.RUNNING
        assert claimed.task_id == task.task_id

    finally:
        if not running.done():
            running.cancel()
            await asyncio.gather(running, return_exceptions=True)


async def test_rejected_task_cannot_run():
    manager = DevelopmentTaskManager()
    service = DevelopmentTaskApproval(manager, timeout=5)

    task = planned_task(manager)

    running = asyncio.create_task(
        service.request_approval(task.task_id)
    )

    try:
        request = await pending_request(service)

        service.approval_system.reject(request.request_id)

        result = await asyncio.wait_for(running, timeout=3)

        assert result.state == State.CANCELLED
        assert not service.is_verified(task.task_id)
        assert service.queue().claim_next() is None

    finally:
        if not running.done():
            running.cancel()
            await asyncio.gather(running, return_exceptions=True)


async def test_approval_timeout():
    manager = DevelopmentTaskManager()
    service = DevelopmentTaskApproval(manager, timeout=0.1)

    task = planned_task(manager)

    result = await asyncio.wait_for(
        service.request_approval(task.task_id),
        timeout=3,
    )

    assert result.state == State.CANCELLED
    assert not service.is_verified(task.task_id)


async def test_duplicate_approval_request():
    manager = DevelopmentTaskManager()
    service = DevelopmentTaskApproval(manager, timeout=5)

    task = planned_task(manager)

    running = asyncio.create_task(
        service.request_approval(task.task_id)
    )

    try:
        request = await pending_request(service)

        with pytest.raises(DevelopmentTaskError):
            await service.request_approval(task.task_id)

        service.approval_system.reject(request.request_id)

        await asyncio.wait_for(running, timeout=3)

    finally:
        if not running.done():
            running.cancel()
            await asyncio.gather(running, return_exceptions=True)


def test_direct_state_transition_does_not_authorize():
    manager = DevelopmentTaskManager()
    service = DevelopmentTaskApproval(manager)

    task = planned_task(manager)

    manager.transition(
        task.task_id,
        State.APPROVED,
        expected_state=State.PLANNED,
    )

    assert service.queue().claim_next() is None
    assert not service.is_verified(task.task_id)
    assert len(service.queue().blocked()) == 1


async def test_service_restart_fails_closed():
    manager = DevelopmentTaskManager()
    service = DevelopmentTaskApproval(manager, timeout=5)

    task = planned_task(manager)

    running = asyncio.create_task(
        service.request_approval(task.task_id)
    )

    try:
        request = await pending_request(service)

        service.approval_system.grant(request.request_id)

        await asyncio.wait_for(running, timeout=3)

        restarted = DevelopmentTaskApproval(manager)

        assert not restarted.is_verified(task.task_id)
        assert restarted.queue().claim_next() is None

    finally:
        if not running.done():
            running.cancel()
            await asyncio.gather(running, return_exceptions=True)
