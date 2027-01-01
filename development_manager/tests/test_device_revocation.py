import pytest

from development_manager.core.device_authentication import (
    DeviceAuthenticationManager,
)
from development_manager.core.device_session import (
    DeviceSessionManager,
)
from development_manager.core.device_identity import (
    generate_device_key,
    sign_device_message,
)
from development_manager.core.device_trust import (
    DevicePermission,
    DeviceTrustState,
    DeviceTrustError,
)
from development_manager.core.trusted_device_registry import (
    TrustedDeviceRegistry,
)
from development_manager.tests.test_device_session import (
    enroll,
    open_session,
)


@pytest.fixture
def setup():
    owner = object()

    registry = TrustedDeviceRegistry(
        owner_authorizer=lambda ctx: ctx is owner,
    )

    sessions = DeviceSessionManager(registry)

    return registry, sessions, owner


@pytest.mark.asyncio
async def test_owner_revocation(setup):
    registry, _, owner = setup

    await enroll(registry, owner)

    assert registry.revoke(
        "station-01", owner_context=owner
    )

    assert registry.get(
        "station-01"
    ).state is DeviceTrustState.REVOKED


@pytest.mark.asyncio
async def test_unauthorized_revocation(setup):
    registry, _, owner = setup

    await enroll(registry, owner)

    assert not registry.revoke(
        "station-01", owner_context=object()
    )

    assert registry.get(
        "station-01"
    ).state is DeviceTrustState.TRUSTED


@pytest.mark.asyncio
async def test_unknown_device_revocation(setup):
    registry, _, owner = setup

    assert not registry.revoke(
        "unknown", owner_context=owner
    )


@pytest.mark.asyncio
async def test_revocation_idempotent(setup):
    registry, _, owner = setup

    await enroll(registry, owner)

    assert registry.revoke(
        "station-01", owner_context=owner
    )

    first = registry.get("station-01")

    assert registry.revoke(
        "station-01", owner_context=owner
    )

    assert registry.get("station-01") == first


@pytest.mark.asyncio
async def test_all_permissions_revoked(setup):
    registry, _, owner = setup

    await enroll(registry, owner)

    assert registry.revoke(
        "station-01", owner_context=owner
    )

    assert not any(
        registry.allows("station-01", permission)
        for permission in DevicePermission
    )


@pytest.mark.asyncio
async def test_active_session_revoked(setup):
    registry, sessions, owner = setup

    key = await enroll(registry, owner)
    _, token = open_session(sessions, key)

    assert registry.revoke(
        "station-01", owner_context=owner
    )

    assert sessions.validate(token) is None
    assert sessions.active_count() == 0

    assert not sessions.allows(
        token, DevicePermission.STATUS_READ
    )


@pytest.mark.asyncio
async def test_pending_challenge_removed(setup):
    registry, _, owner = setup

    key = await enroll(registry, owner)

    auth = DeviceAuthenticationManager(
        registry,
        server_id=registry.server_id,
    )

    challenge = auth.begin("station-01")

    signature = sign_device_message(
        key, challenge.message()
    )

    assert auth.pending_count() == 1

    assert registry.revoke(
        "station-01", owner_context=owner
    )

    assert auth.pending_count() == 0
    assert auth._challenges.pending_count() == 0

    assert not auth.authenticate(
        challenge.challenge_id,
        "station-01",
        signature,
    )


@pytest.mark.asyncio
async def test_reauthentication_blocked(setup):
    registry, sessions, owner = setup

    await enroll(registry, owner)

    assert registry.revoke(
        "station-01", owner_context=owner
    )

    with pytest.raises(DeviceTrustError):
        sessions.begin("station-01")


@pytest.mark.asyncio
async def test_reregistration_blocked(setup):
    registry, _, owner = setup

    await enroll(registry, owner)

    assert registry.revoke(
        "station-01", owner_context=owner
    )

    with pytest.raises(DeviceTrustError):
        registry.create_pairing("station-01")


@pytest.mark.asyncio
async def test_other_device_unaffected(setup):
    registry, sessions, owner = setup

    first = await enroll(registry, owner, "station-01")
    second = await enroll(registry, owner, "station-02")

    _, first_token = open_session(
        sessions, first, "station-01"
    )

    _, second_token = open_session(
        sessions, second, "station-02"
    )

    assert registry.revoke(
        "station-01", owner_context=owner
    )

    assert sessions.validate(first_token) is None
    assert sessions.validate(second_token) is not None
    assert sessions.active_count() == 1


@pytest.mark.asyncio
async def test_revoked_record_preserved(setup):
    registry, _, owner = setup

    await enroll(registry, owner)

    original = registry.get("station-01")

    assert registry.revoke(
        "station-01", owner_context=owner
    )

    revoked = registry.get("station-01")

    assert revoked.public_key == original.public_key
    assert revoked.approval_digest == original.approval_digest
    assert revoked.permissions == original.permissions
    assert len(registry.list_devices()) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("device_id", [
    None, 123, True, "", "unknown",
])
async def test_invalid_revocation_identity(setup, device_id):
    registry, _, owner = setup

    assert not registry.revoke(
        device_id, owner_context=owner
    )


@pytest.mark.asyncio
async def test_revocation_without_authorizer():
    registry = TrustedDeviceRegistry()

    assert not registry.revoke(
        "station-01", owner_context=object()
    )


@pytest.mark.asyncio
async def test_authorizer_exception():
    def broken_authorizer(context):
        raise RuntimeError("Authorization unavailable")

    registry = TrustedDeviceRegistry(
        owner_authorizer=broken_authorizer,
    )

    assert not registry.revoke(
        "station-01", owner_context=object()
    )


@pytest.mark.asyncio
async def test_revoked_key_cannot_change_identity(setup):
    from development_manager.core.device_identity import (
        export_public_key,
    )

    registry, _, owner = setup

    key = await enroll(registry, owner)

    assert registry.revoke(
        "station-01", owner_context=owner
    )

    request, token = registry.create_pairing("station-02")

    challenge = registry.begin(
        request.request_id,
        request.device_id,
        token,
        export_public_key(key),
        (DevicePermission.STATUS_READ,),
    )

    import asyncio

    task = asyncio.create_task(
        registry.complete(
            challenge.challenge_id,
            sign_device_message(
                key, challenge.message()
            ),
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

    with pytest.raises(DeviceTrustError):
        await asyncio.wait_for(task, 2)

    assert registry.get("station-02") is None
    assert len(registry.list_devices()) == 1


@pytest.mark.asyncio
async def test_revoked_identity_cannot_use_new_key(setup):
    from development_manager.core.device_identity import (
        export_public_key,
    )

    registry, _, owner = setup

    await enroll(registry, owner)

    assert registry.revoke(
        "station-01", owner_context=owner
    )

    request, token = registry.create_pairing("station-02")

    with pytest.raises(DeviceTrustError):
        registry.begin(
            request.request_id,
            "station-01",
            token,
            export_public_key(generate_device_key()),
            (DevicePermission.STATUS_READ,),
        )


@pytest.mark.asyncio
async def test_other_challenge_preserved(setup):
    registry, _, owner = setup

    await enroll(registry, owner, "station-01")
    second_key = await enroll(
        registry, owner, "station-02"
    )

    auth = DeviceAuthenticationManager(
        registry,
        server_id=registry.server_id,
    )

    auth.begin("station-01")
    second = auth.begin("station-02")

    assert auth.pending_count() == 2

    assert registry.revoke(
        "station-01", owner_context=owner
    )

    assert auth.pending_count() == 1
    assert auth._challenges.pending_count() == 1

    assert auth.authenticate(
        second.challenge_id,
        "station-02",
        sign_device_message(
            second_key, second.message()
        ),
    )


@pytest.mark.asyncio
async def test_multiple_session_managers_revoked(setup):
    registry, first_manager, owner = setup

    second_manager = DeviceSessionManager(registry)

    key = await enroll(registry, owner)

    _, first_token = open_session(
        first_manager, key
    )

    _, second_token = open_session(
        second_manager, key
    )

    assert registry.revoke(
        "station-01", owner_context=owner
    )

    assert first_manager.validate(first_token) is None
    assert second_manager.validate(second_token) is None

    assert first_manager.active_count() == 0
    assert second_manager.active_count() == 0


@pytest.mark.asyncio
async def test_revoked_record_cannot_be_modified(setup):
    from dataclasses import FrozenInstanceError

    registry, _, owner = setup

    await enroll(registry, owner)

    assert registry.revoke(
        "station-01", owner_context=owner
    )

    device = registry.get("station-01")

    with pytest.raises(FrozenInstanceError):
        device.state = DeviceTrustState.TRUSTED

    assert registry.get(
        "station-01"
    ).state is DeviceTrustState.REVOKED


@pytest.mark.asyncio
async def test_unauthorized_repeat_revocation(setup):
    registry, _, owner = setup

    await enroll(registry, owner)

    assert registry.revoke(
        "station-01", owner_context=owner
    )

    assert not registry.revoke(
        "station-01", owner_context=object()
    )
