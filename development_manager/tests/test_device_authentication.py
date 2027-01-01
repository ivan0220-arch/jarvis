import asyncio

import pytest

from development_manager.core.device_authentication import (
    DeviceAuthenticationManager,
)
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
    DeviceTrustError,
)


@pytest.fixture
def setup():
    owner = object()
    server_id = "a" * 64

    registry = TrustedDeviceRegistry(
        owner_authorizer=lambda ctx: ctx is owner,
        server_id=server_id,
    )

    auth = DeviceAuthenticationManager(
        registry,
        server_id=server_id,
    )

    return registry, auth, owner


async def enroll(registry, owner, device_id="station-01"):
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

    pending = registry.list_pending()[0]

    assert registry.decide(
        pending.request_id,
        pending.approval_id,
        pending.scope_digest,
        owner_context=owner,
        grant=True,
    )

    await asyncio.wait_for(task, 2)

    return private_key


@pytest.mark.asyncio
async def test_successful_authentication(setup):
    registry, auth, owner = setup

    private_key = await enroll(registry, owner)

    challenge = auth.begin("station-01")

    signature = sign_device_message(
        private_key, challenge.message()
    )

    assert auth.authenticate(
        challenge.challenge_id,
        "station-01",
        signature,
    )

    assert auth.pending_count() == 0


@pytest.mark.asyncio
async def test_unknown_device(setup):
    _, auth, _ = setup

    with pytest.raises(DeviceTrustError):
        auth.begin("unknown")


@pytest.mark.asyncio
async def test_foreign_key(setup):
    registry, auth, owner = setup

    await enroll(registry, owner)

    challenge = auth.begin("station-01")

    signature = sign_device_message(
        generate_device_key(),
        challenge.message(),
    )

    assert not auth.authenticate(
        challenge.challenge_id,
        "station-01",
        signature,
    )

    assert auth.pending_count() == 1


@pytest.mark.asyncio
async def test_signature_replay(setup):
    registry, auth, owner = setup

    private_key = await enroll(registry, owner)

    challenge = auth.begin("station-01")

    signature = sign_device_message(
        private_key, challenge.message()
    )

    assert auth.authenticate(
        challenge.challenge_id,
        "station-01",
        signature,
    )

    assert not auth.authenticate(
        challenge.challenge_id,
        "station-01",
        signature,
    )


@pytest.mark.asyncio
async def test_foreign_device(setup):
    registry, auth, owner = setup

    private_key = await enroll(
        registry, owner, "station-01"
    )

    await enroll(registry, owner, "station-02")

    challenge = auth.begin("station-01")

    signature = sign_device_message(
        private_key, challenge.message()
    )

    assert not auth.authenticate(
        challenge.challenge_id,
        "station-02",
        signature,
    )

    assert auth.authenticate(
        challenge.challenge_id,
        "station-01",
        signature,
    )


@pytest.mark.asyncio
async def test_expired_challenge(setup, monkeypatch):
    from development_manager.core import device_challenge

    registry, auth, owner = setup

    private_key = await enroll(registry, owner)

    challenge = auth.begin("station-01")

    signature = sign_device_message(
        private_key, challenge.message()
    )

    with monkeypatch.context() as patch:
        patch.setattr(
            device_challenge.time,
            "monotonic",
            lambda: challenge.expires_at,
        )

        assert not auth.authenticate(
            challenge.challenge_id,
            "station-01",
            signature,
        )

        assert auth.pending_count() == 0


@pytest.mark.asyncio
async def test_duplicate_challenge(setup):
    registry, auth, owner = setup

    await enroll(registry, owner)

    auth.begin("station-01")

    with pytest.raises(DeviceTrustError):
        auth.begin("station-01")


@pytest.mark.asyncio
async def test_reauthentication(setup):
    registry, auth, owner = setup

    private_key = await enroll(registry, owner)

    first = auth.begin("station-01")

    signature = sign_device_message(
        private_key, first.message()
    )

    assert auth.authenticate(
        first.challenge_id,
        "station-01",
        signature,
    )

    second = auth.begin("station-01")

    assert first.challenge_id != second.challenge_id

    assert not auth.authenticate(
        second.challenge_id,
        "station-01",
        signature,
    )

    new_signature = sign_device_message(
        private_key, second.message()
    )

    assert auth.authenticate(
        second.challenge_id,
        "station-01",
        new_signature,
    )


@pytest.mark.asyncio
async def test_parallel_authentication(setup):
    registry, auth, owner = setup

    private_key = await enroll(registry, owner)

    challenge = auth.begin("station-01")

    signature = sign_device_message(
        private_key, challenge.message()
    )

    async def attempt():
        await asyncio.sleep(0)

        return auth.authenticate(
            challenge.challenge_id,
            "station-01",
            signature,
        )

    results = await asyncio.gather(
        *(attempt() for _ in range(100))
    )

    assert results.count(True) == 1
    assert results.count(False) == 99


@pytest.mark.asyncio
@pytest.mark.parametrize("signature", [
    None, 123, "", b"", b"x" * 63, b"x" * 65,
])
async def test_invalid_signature(setup, signature):
    registry, auth, owner = setup

    await enroll(registry, owner)

    challenge = auth.begin("station-01")

    assert not auth.authenticate(
        challenge.challenge_id,
        "station-01",
        signature,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("device_id", [
    None, 123, True, "", "unknown",
])
async def test_invalid_device(setup, device_id):
    _, auth, _ = setup

    with pytest.raises(DeviceTrustError):
        auth.begin(device_id)


@pytest.mark.parametrize("server_id", [
    None, "", 123, "a" * 63, "z" * 64,
])
def test_invalid_server_identity(setup, server_id):
    registry, _, _ = setup

    with pytest.raises(ValueError):
        DeviceAuthenticationManager(
            registry,
            server_id=server_id,
        )


def test_invalid_registry():
    with pytest.raises(TypeError):
        DeviceAuthenticationManager(
            object(),
            server_id="a" * 64,
        )
