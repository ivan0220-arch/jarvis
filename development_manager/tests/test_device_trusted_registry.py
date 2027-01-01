import asyncio

import pytest

from development_manager.core.trusted_device_registry import (
    TrustedDeviceRegistry,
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

    registry = TrustedDeviceRegistry(
        owner_authorizer=lambda ctx: ctx is owner,
        server_id="a" * 64,
    )

    return registry, owner


async def prepare(registry, device_id, private_key=None):
    if private_key is None:
        private_key = generate_device_key()

    public_key = export_public_key(private_key)

    request, token = registry.create_pairing(device_id)

    challenge = registry.begin(
        request.request_id,
        device_id,
        token,
        public_key,
        (DevicePermission.STATUS_READ,),
    )

    signature = sign_device_message(
        private_key, challenge.message()
    )

    task = asyncio.create_task(
        registry.complete(
            challenge.challenge_id,
            signature,
        )
    )

    await asyncio.sleep(0)

    pending = next(
        item for item in registry.list_pending()
        if item.device_id == device_id
    )

    return task, pending


def decide(registry, owner, pending, grant=True):
    return registry.decide(
        pending.request_id,
        pending.approval_id,
        pending.scope_digest,
        owner_context=owner,
        grant=grant,
    )


async def enroll(registry, owner, device_id, private_key=None):
    task, pending = await prepare(
        registry, device_id, private_key
    )

    assert decide(registry, owner, pending)

    return await asyncio.wait_for(task, 2)


@pytest.mark.asyncio
async def test_successful_registration(setup):
    registry, owner = setup

    device = await enroll(registry, owner, "station-01")

    assert device.state is DeviceTrustState.TRUSTED
    assert registry.get("station-01") == device
    assert registry.list_devices() == (device,)


@pytest.mark.asyncio
async def test_unknown_device_blocked(setup):
    registry, _ = setup

    assert registry.get("unknown") is None

    assert not any(
        registry.allows("unknown", permission)
        for permission in DevicePermission
    )


@pytest.mark.asyncio
async def test_pending_device_blocked(setup):
    registry, owner = setup

    task, pending = await prepare(registry, "station-01")

    assert registry.get("station-01") is None
    assert not registry.list_devices()

    assert not registry.allows(
        "station-01", DevicePermission.STATUS_READ
    )

    assert decide(registry, owner, pending, False)
    assert await asyncio.wait_for(task, 2) is None


@pytest.mark.asyncio
async def test_permission_isolation(setup):
    registry, owner = setup

    await enroll(registry, owner, "station-01")

    for permission in DevicePermission:
        assert registry.allows(
            "station-01", permission
        ) == (permission is DevicePermission.STATUS_READ)


@pytest.mark.asyncio
async def test_owner_rejection(setup):
    registry, owner = setup

    task, pending = await prepare(registry, "station-01")

    assert decide(registry, owner, pending, False)
    assert await asyncio.wait_for(task, 2) is None
    assert not registry.list_devices()


@pytest.mark.asyncio
async def test_wrong_owner_blocked(setup):
    registry, owner = setup

    task, pending = await prepare(registry, "station-01")

    assert not decide(registry, object(), pending)
    assert registry.get("station-01") is None

    assert decide(registry, owner, pending, False)
    assert await asyncio.wait_for(task, 2) is None


@pytest.mark.asyncio
async def test_duplicate_device_blocked(setup):
    registry, owner = setup

    original = await enroll(registry, owner, "station-01")

    with pytest.raises(DeviceTrustError):
        registry.create_pairing("station-01")

    assert registry.get("station-01") == original


@pytest.mark.asyncio
async def test_duplicate_key_blocked(setup):
    registry, owner = setup

    private_key = generate_device_key()

    await enroll(
        registry, owner, "station-01", private_key
    )

    with pytest.raises(DeviceTrustError):
        await enroll(
            registry, owner, "station-02", private_key
        )

    assert len(registry.list_devices()) == 1
    assert registry.get("station-02") is None


@pytest.mark.asyncio
async def test_registry_capacity(setup, monkeypatch):
    registry, owner = setup

    monkeypatch.setattr(registry, "MAX_DEVICES", 2)

    await enroll(registry, owner, "station-01")
    await enroll(registry, owner, "station-02")

    with pytest.raises(DeviceTrustError):
        registry.create_pairing("station-03")

    assert len(registry.list_devices()) == 2


@pytest.mark.asyncio
async def test_concurrent_capacity_limit(setup, monkeypatch):
    registry, owner = setup

    monkeypatch.setattr(registry, "MAX_DEVICES", 1)

    first, first_pending = await prepare(
        registry, "station-01"
    )

    second, second_pending = await prepare(
        registry, "station-02"
    )

    assert decide(registry, owner, first_pending)
    assert decide(registry, owner, second_pending)

    results = await asyncio.wait_for(
        asyncio.gather(
            first, second, return_exceptions=True
        ),
        2,
    )

    assert sum(
        isinstance(result, DeviceTrustError)
        for result in results
    ) == 1

    assert len(registry.list_devices()) == 1


@pytest.mark.asyncio
async def test_sorted_registry(setup):
    registry, owner = setup

    await enroll(registry, owner, "station-03")
    await enroll(registry, owner, "station-01")
    await enroll(registry, owner, "station-02")

    assert [
        device.device_id
        for device in registry.list_devices()
    ] == [
        "station-01",
        "station-02",
        "station-03",
    ]


@pytest.mark.asyncio
async def test_cancelled_registration(setup):
    registry, _ = setup

    task, _ = await prepare(registry, "station-01")

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    assert not registry.list_devices()
    assert not registry.list_pending()


@pytest.mark.asyncio
async def test_no_direct_registration_method(setup):
    registry, _ = setup

    assert not hasattr(registry, "register")
    assert not hasattr(registry, "add")


@pytest.mark.asyncio
@pytest.mark.parametrize("device_id", [
    None, 123, True, "", "invalid id", "x" * 129,
])
async def test_invalid_device_identity(setup, device_id):
    registry, _ = setup

    with pytest.raises((ValueError, DeviceTrustError)):
        registry.create_pairing(device_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("permission", [
    None, 123, True, "", "status_read",
])
async def test_invalid_permission_type(setup, permission):
    registry, owner = setup

    await enroll(registry, owner, "station-01")

    assert not registry.allows(
        "station-01", permission
    )
