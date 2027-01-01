import asyncio

import pytest

from development_manager.core.device_owner_approval import (
    DeviceOwnerApproval,
)
from development_manager.core.device_approval_scope import (
    DeviceApprovalScope,
)
from development_manager.core.device_pairing import (
    create_pairing_request,
)
from development_manager.core.device_trust import (
    DevicePermission,
)


def make_scope():
    request, _ = create_pairing_request("station-01")

    return DeviceApprovalScope(
        request.request_id,
        request.device_id,
        (DevicePermission.STATUS_READ,),
    )


@pytest.mark.asyncio
async def test_no_owner_authorizer():
    manager = DeviceOwnerApproval()

    assert await manager.request_approval(make_scope()) is False


@pytest.mark.asyncio
async def test_owner_approval():
    owner = object()

    manager = DeviceOwnerApproval(
        owner_authorizer=lambda ctx: ctx is owner
    )

    task = asyncio.create_task(
        manager.request_approval(make_scope())
    )

    await asyncio.sleep(0)
    pending = manager.list_pending()[0]

    assert manager.decide(
        pending.request_id,
        pending.approval_id,
        pending.scope_digest,
        owner_context=owner,
        grant=True,
    )

    assert await task is True
    assert not manager.list_pending()


@pytest.mark.asyncio
async def test_owner_rejection():
    manager = DeviceOwnerApproval(
        owner_authorizer=lambda ctx: True
    )

    task = asyncio.create_task(
        manager.request_approval(make_scope())
    )

    await asyncio.sleep(0)
    pending = manager.list_pending()[0]

    assert manager.decide(
        pending.request_id,
        pending.approval_id,
        pending.scope_digest,
        owner_context=None,
        grant=False,
    )

    assert await task is False
    assert not manager.list_pending()


@pytest.mark.asyncio
@pytest.mark.parametrize("attack", [
    "wrong_owner",
    "wrong_digest",
    "wrong_request",
    "wrong_approval",
    "invalid_grant",
])
async def test_approval_bypass_blocked(attack):
    owner = object()

    manager = DeviceOwnerApproval(
        owner_authorizer=lambda ctx: ctx is owner
    )

    task = asyncio.create_task(
        manager.request_approval(make_scope())
    )

    await asyncio.sleep(0)
    pending = manager.list_pending()[0]

    args = {
        "request_id": pending.request_id,
        "approval_id": pending.approval_id,
        "scope_digest": pending.scope_digest,
        "owner_context": owner,
        "grant": True,
    }

    changes = {
        "wrong_owner": ("owner_context", None),
        "wrong_digest": ("scope_digest", "0" * 64),
        "wrong_request": ("request_id", "invalid"),
        "wrong_approval": ("approval_id", "invalid"),
        "invalid_grant": ("grant", 1),
    }

    key, value = changes[attack]
    args[key] = value

    try:
        assert manager.decide(**args) is False
        assert not task.done()
    finally:
        manager.decide(
            pending.request_id,
            pending.approval_id,
            pending.scope_digest,
            owner_context=owner,
            grant=False,
        )

        assert await task is False


@pytest.mark.asyncio
async def test_auto_approval_disabled(monkeypatch):
    monkeypatch.setenv("DM_AUTO_APPROVE", "1")

    manager = DeviceOwnerApproval(
        owner_authorizer=lambda ctx: True
    )

    task = asyncio.create_task(
        manager.request_approval(make_scope())
    )

    await asyncio.sleep(0)

    try:
        assert not task.done()
        pending = manager.list_pending()[0]

        manager.decide(
            pending.request_id,
            pending.approval_id,
            pending.scope_digest,
            owner_context=None,
            grant=False,
        )

        assert await task is False
    finally:
        if not task.done():
            task.cancel()

            with pytest.raises(asyncio.CancelledError):
                await task


@pytest.mark.asyncio
async def test_owner_approval_timeout(monkeypatch):
    from development_manager.core import device_owner_approval

    original = device_owner_approval.ApprovalSystem

    def fast_approval(*args, **kwargs):
        kwargs["default_timeout"] = 0.05
        return original(*args, **kwargs)

    monkeypatch.setattr(
        device_owner_approval,
        "ApprovalSystem",
        fast_approval,
    )

    manager = DeviceOwnerApproval(
        owner_authorizer=lambda ctx: True
    )

    result = await asyncio.wait_for(
        manager.request_approval(make_scope()),
        timeout=2.0,
    )

    assert result is False
    assert not manager.list_pending()


@pytest.mark.asyncio
async def test_late_approval_blocked(monkeypatch):
    from development_manager.core import device_owner_approval

    original = device_owner_approval.ApprovalSystem

    def fast_approval(*args, **kwargs):
        kwargs["default_timeout"] = 0.05
        return original(*args, **kwargs)

    monkeypatch.setattr(
        device_owner_approval,
        "ApprovalSystem",
        fast_approval,
    )

    manager = DeviceOwnerApproval(
        owner_authorizer=lambda ctx: True
    )

    task = asyncio.create_task(
        manager.request_approval(make_scope())
    )

    await asyncio.sleep(0)
    pending = manager.list_pending()[0]

    assert await asyncio.wait_for(task, timeout=2.0) is False

    assert not manager.decide(
        pending.request_id,
        pending.approval_id,
        pending.scope_digest,
        owner_context=None,
        grant=True,
    )

    assert not manager.list_pending()
