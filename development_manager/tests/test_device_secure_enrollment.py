import asyncio

import pytest

from development_manager.core.device_secure_enrollment import (
    SecureDeviceEnrollment,
)
from development_manager.core.device_identity import (
    generate_device_key,
    export_public_key,
    sign_device_message,
    public_key_fingerprint,
)
from development_manager.core.device_trust import (
    DevicePermission,
    DeviceTrustError,
)


@pytest.fixture
def setup():
    owner = object()

    manager = SecureDeviceEnrollment(
        owner_authorizer=lambda ctx: ctx is owner
    )

    private_key = generate_device_key()
    public_key = export_public_key(private_key)

    request, token = manager.create_pairing("station-01")

    return manager, owner, private_key, public_key, request, token


def begin(setup):
    manager, _, private_key, public_key, request, token = setup

    challenge = manager.begin(
        request.request_id,
        request.device_id,
        token,
        public_key,
        (DevicePermission.STATUS_READ,),
    )

    signature = sign_device_message(
        private_key, challenge.message()
    )

    return challenge, signature


@pytest.mark.asyncio
async def test_secure_enrollment_success(setup):
    manager, owner, _, public_key, _, _ = setup

    challenge, signature = begin(setup)

    task = asyncio.create_task(
        manager.complete(challenge.challenge_id, signature)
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

    scope, verified_key = await asyncio.wait_for(task, 2)

    assert verified_key == public_key
    assert scope.digest == pending.scope_digest
    assert scope.key_fingerprint == public_key_fingerprint(public_key)
    assert scope.permissions == (DevicePermission.STATUS_READ,)
    assert not manager.list_pending()


@pytest.mark.asyncio
async def test_owner_rejection(setup):
    manager, owner, _, _, _, _ = setup

    challenge, signature = begin(setup)

    task = asyncio.create_task(
        manager.complete(challenge.challenge_id, signature)
    )

    await asyncio.sleep(0)

    pending = manager.list_pending()[0]

    assert manager.decide(
        pending.request_id,
        pending.approval_id,
        pending.scope_digest,
        owner_context=owner,
        grant=False,
    )

    assert await asyncio.wait_for(task, 2) is None
    assert not manager.list_pending()


@pytest.mark.asyncio
async def test_foreign_signature(setup):
    manager, _, _, _, _, _ = setup

    challenge, _ = begin(setup)

    signature = sign_device_message(
        generate_device_key(),
        challenge.message(),
    )

    with pytest.raises(DeviceTrustError):
        await manager.complete(
            challenge.challenge_id, signature
        )

    assert not manager.list_pending()


@pytest.mark.asyncio
async def test_pairing_token_replay(setup):
    begin(setup)

    with pytest.raises(DeviceTrustError):
        begin(setup)


@pytest.mark.asyncio
async def test_wrong_owner(setup):
    manager, owner, _, _, _, _ = setup

    challenge, signature = begin(setup)

    task = asyncio.create_task(
        manager.complete(challenge.challenge_id, signature)
    )

    await asyncio.sleep(0)

    pending = manager.list_pending()[0]

    assert not manager.decide(
        pending.request_id,
        pending.approval_id,
        pending.scope_digest,
        owner_context=object(),
        grant=True,
    )

    assert manager.decide(
        pending.request_id,
        pending.approval_id,
        pending.scope_digest,
        owner_context=owner,
        grant=False,
    )

    assert await asyncio.wait_for(task, 2) is None


@pytest.mark.asyncio
async def test_challenge_replay(setup):
    manager, owner, _, _, _, _ = setup

    challenge, signature = begin(setup)

    task = asyncio.create_task(
        manager.complete(challenge.challenge_id, signature)
    )

    await asyncio.sleep(0)

    with pytest.raises(DeviceTrustError):
        await manager.complete(
            challenge.challenge_id, signature
        )

    pending = manager.list_pending()[0]

    assert manager.decide(
        pending.request_id,
        pending.approval_id,
        pending.scope_digest,
        owner_context=owner,
        grant=True,
    )

    assert await asyncio.wait_for(task, 2) is not None

    with pytest.raises(DeviceTrustError):
        await manager.complete(
            challenge.challenge_id, signature
        )


@pytest.mark.asyncio
async def test_no_owner_authorizer():
    manager = SecureDeviceEnrollment()

    private_key = generate_device_key()
    public_key = export_public_key(private_key)

    request, token = manager.create_pairing("station-01")

    challenge = manager.begin(
        request.request_id,
        request.device_id,
        token,
        public_key,
        (DevicePermission.STATUS_READ,),
    )

    signature = sign_device_message(
        private_key, challenge.message()
    )

    result = await asyncio.wait_for(
        manager.complete(challenge.challenge_id, signature),
        2,
    )

    assert result is None
    assert not manager.list_pending()


@pytest.mark.asyncio
async def test_expired_challenge(setup, monkeypatch):
    from development_manager.core import device_challenge

    manager, _, _, _, _, _ = setup

    challenge, signature = begin(setup)

    monkeypatch.setattr(
        device_challenge.time,
        "monotonic",
        lambda: challenge.expires_at,
    )

    with pytest.raises(DeviceTrustError):
        await manager.complete(
            challenge.challenge_id, signature
        )

    assert not manager.list_pending()


@pytest.mark.asyncio
async def test_cancelled_enrollment(setup):
    manager, _, _, _, _, _ = setup

    challenge, signature = begin(setup)

    task = asyncio.create_task(
        manager.complete(challenge.challenge_id, signature)
    )

    await asyncio.sleep(0)

    assert manager.list_pending()

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert not manager.list_pending()

    with pytest.raises(DeviceTrustError):
        await manager.complete(
            challenge.challenge_id, signature
        )
