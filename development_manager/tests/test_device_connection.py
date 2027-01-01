import asyncio

import pytest

from development_manager.core.device_connection import (
    DeviceConnectionManager,
)
from development_manager.core.device_identity import (
    generate_device_key,
    export_public_key,
    sign_device_message,
)
from development_manager.core.device_trust import (
    DevicePermission,
    DeviceTrustState,
    DeviceTrustError,
)


@pytest.fixture
def setup():
    owner = object()

    manager = DeviceConnectionManager(
        owner_authorizer=lambda ctx: ctx is owner,
    )

    return manager, owner


async def prepare(manager, device_id):
    key = generate_device_key()

    request, token = manager.create_pairing(device_id)

    challenge = manager.begin_enrollment(
        request.request_id,
        device_id,
        token,
        export_public_key(key),
        (DevicePermission.STATUS_READ,),
    )

    task = asyncio.create_task(
        manager.complete_enrollment(
            challenge.challenge_id,
            sign_device_message(
                key, challenge.message()
            ),
        )
    )

    await asyncio.sleep(0)

    pending = next(
        item for item in manager.list_pending_approvals()
        if item.device_id == device_id
    )

    return key, task, pending


def decide(manager, owner, pending, grant=True):
    return manager.decide_enrollment(
        pending.request_id,
        pending.approval_id,
        pending.scope_digest,
        owner_context=owner,
        grant=grant,
    )


async def enroll(manager, owner, device_id="station-01"):
    key, task, pending = await prepare(
        manager, device_id
    )

    assert decide(manager, owner, pending)

    device = await asyncio.wait_for(task, 2)

    assert device.state is DeviceTrustState.TRUSTED

    return key


def connect(manager, key, device_id="station-01"):
    challenge = manager.begin_connection(device_id)

    return manager.complete_connection(
        challenge.challenge_id,
        device_id,
        sign_device_message(
            key, challenge.message()
        ),
    )


@pytest.mark.asyncio
async def test_initial_state(setup):
    manager, _ = setup

    assert manager.active_count() == 0
    assert not manager.list_devices()
    assert not manager.list_pending_approvals()
    assert len(manager.server_id) == 64


@pytest.mark.asyncio
async def test_full_connection_lifecycle(setup):
    manager, owner = setup

    key = await enroll(manager, owner)

    session, token = connect(manager, key)

    assert manager.validate_connection(token) == session
    assert manager.active_count() == 1

    assert manager.disconnect(token)
    assert manager.validate_connection(token) is None
    assert manager.active_count() == 0


@pytest.mark.asyncio
async def test_unknown_device_blocked(setup):
    manager, _ = setup

    with pytest.raises(DeviceTrustError):
        manager.begin_connection("unknown")


@pytest.mark.asyncio
async def test_pending_device_blocked(setup):
    manager, owner = setup

    _, task, pending = await prepare(
        manager, "station-01"
    )

    try:
        with pytest.raises(DeviceTrustError):
            manager.begin_connection("station-01")
    finally:
        assert decide(manager, owner, pending, False)
        assert await asyncio.wait_for(task, 2) is None


@pytest.mark.asyncio
async def test_owner_rejection(setup):
    manager, owner = setup

    _, task, pending = await prepare(
        manager, "station-01"
    )

    assert decide(manager, owner, pending, False)
    assert await asyncio.wait_for(task, 2) is None
    assert not manager.list_devices()


@pytest.mark.asyncio
async def test_wrong_owner(setup):
    manager, owner = setup

    _, task, pending = await prepare(
        manager, "station-01"
    )

    assert not decide(manager, object(), pending)
    assert decide(manager, owner, pending, False)
    assert await asyncio.wait_for(task, 2) is None


@pytest.mark.asyncio
async def test_permission_isolation(setup):
    manager, owner = setup

    key = await enroll(manager, owner)
    _, token = connect(manager, key)

    for permission in DevicePermission:
        assert manager.allows(
            token, permission
        ) == (permission is DevicePermission.STATUS_READ)


@pytest.mark.asyncio
async def test_foreign_key_blocked(setup):
    manager, owner = setup

    await enroll(manager, owner)

    with pytest.raises(DeviceTrustError):
        connect(manager, generate_device_key())

    assert manager.active_count() == 0


@pytest.mark.asyncio
async def test_reconnection(setup):
    manager, owner = setup

    key = await enroll(manager, owner)

    _, first = connect(manager, key)
    second_session, second = connect(manager, key)

    assert manager.validate_connection(first) is None
    assert manager.validate_connection(second) == second_session
    assert manager.active_count() == 1


@pytest.mark.asyncio
async def test_revocation(setup):
    manager, owner = setup

    key = await enroll(manager, owner)
    _, token = connect(manager, key)

    assert manager.revoke_device(
        "station-01",
        owner_context=owner,
    )

    assert manager.validate_connection(token) is None
    assert manager.active_count() == 0

    with pytest.raises(DeviceTrustError):
        manager.begin_connection("station-01")


@pytest.mark.asyncio
async def test_unauthorized_revocation(setup):
    manager, owner = setup

    key = await enroll(manager, owner)
    session, token = connect(manager, key)

    assert not manager.revoke_device(
        "station-01",
        owner_context=object(),
    )

    assert manager.validate_connection(token) == session


@pytest.mark.asyncio
async def test_pending_connection_invalidated(setup):
    manager, owner = setup

    key = await enroll(manager, owner)

    challenge = manager.begin_connection("station-01")

    signature = sign_device_message(
        key, challenge.message()
    )

    assert manager.revoke_device(
        "station-01",
        owner_context=owner,
    )

    assert manager._sessions._auth.pending_count() == 0

    with pytest.raises(DeviceTrustError):
        manager.complete_connection(
            challenge.challenge_id,
            "station-01",
            signature,
        )


@pytest.mark.asyncio
async def test_independent_devices(setup):
    manager, owner = setup

    first = await enroll(manager, owner, "station-01")
    second = await enroll(manager, owner, "station-02")

    _, first_token = connect(
        manager, first, "station-01"
    )

    _, second_token = connect(
        manager, second, "station-02"
    )

    assert manager.active_count() == 2

    assert manager.revoke_device(
        "station-01",
        owner_context=owner,
    )

    assert manager.validate_connection(first_token) is None
    assert manager.validate_connection(second_token) is not None
    assert manager.active_count() == 1


@pytest.mark.asyncio
async def test_server_identity_consistency(setup):
    manager, owner = setup

    await enroll(manager, owner)

    challenge = manager.begin_connection("station-01")

    assert challenge.server_id == manager.server_id


@pytest.mark.asyncio
async def test_connection_replay(setup):
    manager, owner = setup

    key = await enroll(manager, owner)

    challenge = manager.begin_connection("station-01")

    signature = sign_device_message(
        key, challenge.message()
    )

    _, token = manager.complete_connection(
        challenge.challenge_id,
        "station-01",
        signature,
    )

    with pytest.raises(DeviceTrustError):
        manager.complete_connection(
            challenge.challenge_id,
            "station-01",
            signature,
        )

    assert manager.validate_connection(token) is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("token", [
    None, 123, True, "", "invalid", "a" * 43,
])
async def test_invalid_token(setup, token):
    manager, _ = setup

    assert manager.validate_connection(token) is None
    assert not manager.disconnect(token)

    assert not manager.allows(
        token, DevicePermission.STATUS_READ
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("permission", [
    None, 123, True, "", "status_read",
])
async def test_invalid_permission(setup, permission):
    manager, owner = setup

    key = await enroll(manager, owner)
    _, token = connect(manager, key)

    assert not manager.allows(token, permission)
