import asyncio

import pytest

from development_manager.core.device_enrollment import (
    DeviceEnrollment,
)
from development_manager.core.device_trust import (
    DevicePermission,
    DeviceTrustError,
)


PERMISSIONS = (DevicePermission.STATUS_READ,)


@pytest.mark.asyncio
@pytest.mark.parametrize("grant", [True, False])
async def test_enrollment_decision(grant):
    owner = object()

    enrollment = DeviceEnrollment(
        owner_authorizer=lambda ctx: ctx is owner
    )

    request, token = enrollment.create_pairing("station-01")

    task = asyncio.create_task(
        enrollment.request_approval(
            request.request_id,
            request.device_id,
            token,
            PERMISSIONS,
        )
    )

    await asyncio.sleep(0)
    pending = enrollment.list_pending()[0]

    assert enrollment.decide(
        pending.request_id,
        pending.approval_id,
        pending.scope_digest,
        owner_context=owner,
        grant=grant,
    )

    result = await task

    if grant:
        assert result.device_id == "station-01"
        assert result.permissions == PERMISSIONS
        assert result.digest == pending.scope_digest
    else:
        assert result is None

    assert not enrollment.list_pending()

    with pytest.raises(DeviceTrustError):
        await enrollment.request_approval(
            request.request_id,
            request.device_id,
            token,
            PERMISSIONS,
        )


@pytest.mark.asyncio
async def test_enrollment_invalid_token():
    enrollment = DeviceEnrollment(
        owner_authorizer=lambda ctx: True
    )

    request, _ = enrollment.create_pairing("station")

    with pytest.raises(DeviceTrustError):
        await enrollment.request_approval(
            request.request_id,
            request.device_id,
            "invalid-token",
            PERMISSIONS,
        )

    assert not enrollment.list_pending()


@pytest.mark.asyncio
async def test_enrollment_wrong_device():
    enrollment = DeviceEnrollment(
        owner_authorizer=lambda ctx: True
    )

    request, token = enrollment.create_pairing("station")

    with pytest.raises(DeviceTrustError):
        await enrollment.request_approval(
            request.request_id,
            "another-device",
            token,
            PERMISSIONS,
        )

    assert not enrollment.list_pending()

    task = asyncio.create_task(
        enrollment.request_approval(
            request.request_id,
            "station",
            token,
            PERMISSIONS,
        )
    )

    await asyncio.sleep(0)
    pending = enrollment.list_pending()[0]

    assert enrollment.decide(
        pending.request_id,
        pending.approval_id,
        pending.scope_digest,
        owner_context=None,
        grant=False,
    )

    assert await task is None


@pytest.mark.asyncio
async def test_duplicate_approval_blocked():
    enrollment = DeviceEnrollment(
        owner_authorizer=lambda ctx: True
    )

    request, token = enrollment.create_pairing("station")

    task = asyncio.create_task(
        enrollment.request_approval(
            request.request_id,
            request.device_id,
            token,
            PERMISSIONS,
        )
    )

    await asyncio.sleep(0)
    pending = enrollment.list_pending()[0]

    args = {
        "request_id": pending.request_id,
        "approval_id": pending.approval_id,
        "scope_digest": pending.scope_digest,
        "owner_context": None,
        "grant": True,
    }

    assert enrollment.decide(**args)
    assert not enrollment.decide(**args)

    assert await task is not None
    assert not enrollment.decide(**args)


@pytest.mark.asyncio
async def test_cancelled_enrollment():
    enrollment = DeviceEnrollment(
        owner_authorizer=lambda ctx: True
    )

    request, token = enrollment.create_pairing("station")

    task = asyncio.create_task(
        enrollment.request_approval(
            request.request_id,
            request.device_id,
            token,
            PERMISSIONS,
        )
    )

    await asyncio.sleep(0)

    assert len(enrollment.list_pending()) == 1

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert not enrollment.list_pending()

    with pytest.raises(DeviceTrustError):
        await enrollment.request_approval(
            request.request_id,
            request.device_id,
            token,
            PERMISSIONS,
        )


@pytest.mark.asyncio
async def test_enrollment_without_owner_authorizer():
    enrollment = DeviceEnrollment()

    request, token = enrollment.create_pairing("station")

    result = await enrollment.request_approval(
        request.request_id,
        request.device_id,
        token,
        PERMISSIONS,
    )

    assert result is None
    assert not enrollment.list_pending()
