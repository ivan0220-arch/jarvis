import asyncio

import pytest

from development_manager.core.device_session import (
    DeviceSessionManager,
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

    registry = TrustedDeviceRegistry(
        owner_authorizer=lambda ctx: ctx is owner,
    )

    sessions = DeviceSessionManager(registry)

    return registry, sessions, owner


async def enroll(registry, owner, device_id="station-01"):
    private_key = generate_device_key()

    request, token = registry.create_pairing(device_id)

    challenge = registry.begin(
        request.request_id,
        device_id,
        token,
        export_public_key(private_key),
        (DevicePermission.STATUS_READ,),
    )

    task = asyncio.create_task(
        registry.complete(
            challenge.challenge_id,
            sign_device_message(
                private_key, challenge.message()
            ),
        )
    )

    await asyncio.sleep(0)

    pending = next(
        item for item in registry.list_pending()
        if item.device_id == device_id
    )

    assert registry.decide(
        pending.request_id,
        pending.approval_id,
        pending.scope_digest,
        owner_context=owner,
        grant=True,
    )

    await asyncio.wait_for(task, 2)

    return private_key


def open_session(sessions, private_key, device_id="station-01"):
    challenge = sessions.begin(device_id)

    return sessions.complete(
        challenge.challenge_id,
        device_id,
        sign_device_message(
            private_key, challenge.message()
        ),
    )


@pytest.mark.asyncio
async def test_successful_session(setup):
    registry, sessions, owner = setup

    key = await enroll(registry, owner)

    session, token = open_session(sessions, key)

    assert sessions.validate(token) == session
    assert session.device_id == "station-01"
    assert len(token) == 43
    assert sessions.active_count() == 1


@pytest.mark.asyncio
async def test_unknown_device(setup):
    _, sessions, _ = setup

    with pytest.raises(DeviceTrustError):
        sessions.begin("unknown")


@pytest.mark.asyncio
async def test_foreign_key(setup):
    registry, sessions, owner = setup

    await enroll(registry, owner)

    with pytest.raises(DeviceTrustError):
        open_session(sessions, generate_device_key())

    assert sessions.active_count() == 0


@pytest.mark.asyncio
async def test_permission_isolation(setup):
    registry, sessions, owner = setup

    key = await enroll(registry, owner)
    _, token = open_session(sessions, key)

    for permission in DevicePermission:
        assert sessions.allows(
            token, permission
        ) == (permission is DevicePermission.STATUS_READ)


@pytest.mark.asyncio
async def test_session_replacement(setup):
    registry, sessions, owner = setup

    key = await enroll(registry, owner)

    first, first_token = open_session(sessions, key)
    second, second_token = open_session(sessions, key)

    assert first.session_id != second.session_id
    assert first_token != second_token
    assert sessions.validate(first_token) is None
    assert sessions.validate(second_token) == second
    assert sessions.active_count() == 1


@pytest.mark.asyncio
async def test_session_close(setup):
    registry, sessions, owner = setup

    key = await enroll(registry, owner)
    _, token = open_session(sessions, key)

    assert sessions.close(token)
    assert not sessions.close(token)
    assert sessions.validate(token) is None
    assert sessions.active_count() == 0

    assert not sessions.allows(
        token, DevicePermission.STATUS_READ
    )


@pytest.mark.asyncio
async def test_expired_session(setup, monkeypatch):
    from development_manager.core import device_session

    registry, sessions, owner = setup

    key = await enroll(registry, owner)
    session, token = open_session(sessions, key)

    with monkeypatch.context() as patch:
        patch.setattr(
            device_session.time,
            "monotonic",
            lambda: session.expires_at,
        )

        assert sessions.validate(token) is None
        assert sessions.active_count() == 0


@pytest.mark.asyncio
async def test_token_hash_storage(setup):
    import hashlib

    registry, sessions, owner = setup

    key = await enroll(registry, owner)
    session, token = open_session(sessions, key)

    digest = hashlib.sha256(
        token.encode("ascii")
    ).hexdigest()

    assert token not in sessions._sessions
    assert sessions._sessions[digest] == session
    assert token not in repr(sessions._sessions)


@pytest.mark.asyncio
async def test_session_capacity(setup, monkeypatch):
    registry, sessions, owner = setup

    monkeypatch.setattr(sessions, "MAX_SESSIONS", 1)

    first = await enroll(registry, owner, "station-01")
    second = await enroll(registry, owner, "station-02")

    _, token = open_session(
        sessions, first, "station-01"
    )

    with pytest.raises(DeviceTrustError):
        open_session(
            sessions, second, "station-02"
        )

    assert sessions.validate(token) is not None
    assert sessions.active_count() == 1


@pytest.mark.asyncio
async def test_replacement_at_capacity(setup, monkeypatch):
    registry, sessions, owner = setup

    monkeypatch.setattr(sessions, "MAX_SESSIONS", 1)

    key = await enroll(registry, owner)

    _, first = open_session(sessions, key)
    _, second = open_session(sessions, key)

    assert sessions.validate(first) is None
    assert sessions.validate(second) is not None
    assert sessions.active_count() == 1


@pytest.mark.asyncio
async def test_independent_devices(setup):
    registry, sessions, owner = setup

    first = await enroll(registry, owner, "station-01")
    second = await enroll(registry, owner, "station-02")

    _, first_token = open_session(
        sessions, first, "station-01"
    )

    second_session, second_token = open_session(
        sessions, second, "station-02"
    )

    assert sessions.active_count() == 2

    assert sessions.close(first_token)

    assert sessions.validate(second_token) == second_session
    assert sessions.active_count() == 1


@pytest.mark.asyncio
async def test_authentication_replay(setup):
    registry, sessions, owner = setup

    key = await enroll(registry, owner)

    challenge = sessions.begin("station-01")

    signature = sign_device_message(
        key, challenge.message()
    )

    _, token = sessions.complete(
        challenge.challenge_id,
        "station-01",
        signature,
    )

    with pytest.raises(DeviceTrustError):
        sessions.complete(
            challenge.challenge_id,
            "station-01",
            signature,
        )

    assert sessions.validate(token) is not None


@pytest.mark.asyncio
async def test_parallel_session_creation(setup):
    registry, sessions, owner = setup

    key = await enroll(registry, owner)

    challenge = sessions.begin("station-01")

    signature = sign_device_message(
        key, challenge.message()
    )

    async def attempt():
        await asyncio.sleep(0)

        try:
            sessions.complete(
                challenge.challenge_id,
                "station-01",
                signature,
            )
            return True
        except DeviceTrustError:
            return False

    results = await asyncio.gather(
        *(attempt() for _ in range(100))
    )

    assert results.count(True) == 1
    assert results.count(False) == 99
    assert sessions.active_count() == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("token", [
    None,
    123,
    True,
    "",
    "invalid",
    "a" * 42,
    "a" * 44,
    "!" * 43,
    "a" * 43,
])
async def test_invalid_token(setup, token):
    _, sessions, _ = setup

    assert sessions.validate(token) is None
    assert not sessions.close(token)

    assert not sessions.allows(
        token, DevicePermission.STATUS_READ
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("permission", [
    None, 123, True, "", "status_read",
])
async def test_invalid_permission(setup, permission):
    registry, sessions, owner = setup

    key = await enroll(registry, owner)
    _, token = open_session(sessions, key)

    assert not sessions.allows(token, permission)


def test_invalid_registry():
    with pytest.raises(TypeError):
        DeviceSessionManager(object())
