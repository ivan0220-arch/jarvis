import pytest

from development_manager.core.trusted_device import TrustedDevice
from development_manager.core.trusted_device_registry import TrustedDeviceRegistry
from development_manager.core.device_trust_store import DeviceTrustStore
from development_manager.core.device_trust import (
    DevicePermission, DeviceTrustState, DeviceTrustError,
)

OWNER = object()
PERMISSION = DevicePermission.STATUS_READ


@pytest.fixture
def env(tmp_path):
    store = DeviceTrustStore(tmp_path / "trust.sqlite3", create=True)
    device = TrustedDevice(
        device_id="station",
        public_key=b"x" * 32,
        permissions=(PERMISSION,),
        approval_digest="a" * 64,
    )
    store.save_device(device)
    return store, device


def registry(store):
    return TrustedDeviceRegistry(
        store=store,
        owner_authorizer=lambda owner: owner is OWNER,
    )


async def test_restore(env):
    store, device = env
    restored = registry(store)
    assert restored.get("station") == device
    assert restored.allows("station", PERMISSION)
    assert restored.server_id == store.server_id


def test_server_mismatch(env):
    store, _ = env
    wrong = "0" * 64 if store.server_id != "0" * 64 else "1" * 64
    with pytest.raises(DeviceTrustError):
        TrustedDeviceRegistry(store=store, server_id=wrong)


async def test_persistent_revocation(env):
    store, _ = env
    first = registry(store)
    assert not first.revoke("station", owner_context=None)
    assert first.revoke("station", owner_context=OWNER)
    restored = registry(store)
    assert restored.get("station").state is DeviceTrustState.REVOKED
    assert not restored.allows("station", PERMISSION)


async def test_external_revocation(env):
    store, _ = env
    first = registry(store)
    second = registry(store)
    assert first.allows("station", PERMISSION)
    assert second.revoke("station", owner_context=OWNER)
    assert not first.allows("station", PERMISSION)

async def test_storage_failure(env, monkeypatch):
    store, _ = env
    restored = registry(store)

    def fail(self):
        raise DeviceTrustError("Storage unavailable")

    monkeypatch.setattr(DeviceTrustStore, "load_devices", fail)

    with pytest.raises(DeviceTrustError):
        restored.allows("station", PERMISSION)

from development_manager.core.device_identity import generate_device_key
from development_manager.core.device_connection import DeviceConnectionManager
from development_manager.tests.test_device_trusted_registry import enroll


async def test_real_enrollment_persisted(tmp_path):
    path = tmp_path / "persistent.sqlite3"
    store = DeviceTrustStore(path, create=True)
    first = registry(store)

    key = generate_device_key()

    device = await enroll(first, OWNER, "station-01", key)

    assert store.load_devices() == (device,)

    restored = DeviceConnectionManager(
        store=DeviceTrustStore(path),
        owner_authorizer=lambda owner: owner is OWNER,
    )

    assert restored.server_id == first.server_id
    assert restored.list_devices() == (device,)

    assert restored.revoke_device(
        "station-01", owner_context=OWNER
    )

    restarted = DeviceConnectionManager(
        store=DeviceTrustStore(path),
    )

    assert restarted.list_devices()[0].state is DeviceTrustState.REVOKED

from development_manager.tests.test_device_connection import (
    enroll as enroll_connection,
    connect,
)
from development_manager.core.device_identity import sign_device_message


def manager_at(path, create=False):
    return DeviceConnectionManager(
        store=DeviceTrustStore(path, create=create),
        owner_authorizer=lambda owner: owner is OWNER,
    )


async def test_connection_restart(tmp_path):
    path = tmp_path / "restart.sqlite3"
    first = manager_at(path, create=True)
    key = await enroll_connection(first, OWNER)

    session, token = connect(first, key)
    assert first.validate_connection(token) == session

    restored = manager_at(path)
    assert restored.server_id == first.server_id
    assert restored.validate_connection(token) is None
    assert restored.active_count() == 0

    new_session, new_token = connect(restored, key)
    assert new_token != token
    assert restored.validate_connection(new_token) == new_session
    assert restored.allows(new_token, PERMISSION)

    assert restored.revoke_device("station-01", owner_context=OWNER)
    assert restored.validate_connection(new_token) is None

    restarted = manager_at(path)

    with pytest.raises(DeviceTrustError):
        connect(restarted, key)


async def test_old_challenge_after_restart(tmp_path):
    path = tmp_path / "challenge.sqlite3"
    first = manager_at(path, create=True)
    key = await enroll_connection(first, OWNER)
    challenge = first.begin_connection("station-01")

    restored = manager_at(path)

    with pytest.raises(DeviceTrustError):
        restored.complete_connection(
            challenge.challenge_id,
            "station-01",
            sign_device_message(key, challenge.message()),
        )

    assert restored.active_count() == 0


async def test_foreign_key_after_restart(tmp_path):
    path = tmp_path / "foreign.sqlite3"
    first = manager_at(path, create=True)
    await enroll_connection(first, OWNER)
    restored = manager_at(path)

    with pytest.raises(DeviceTrustError):
        connect(restored, generate_device_key())

    assert restored.active_count() == 0
