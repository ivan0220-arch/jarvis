import sqlite3

from contextlib import closing
from dataclasses import replace

import pytest

from development_manager.core.device_trust_store import (
    DeviceTrustStore,
)
from development_manager.core.trusted_device import (
    TrustedDevice,
)
from development_manager.core.device_identity import (
    generate_device_key,
    export_public_key,
)
from development_manager.core.device_trust import (
    DevicePermission,
    DeviceTrustState,
    DeviceTrustError,
)


@pytest.fixture
def store(tmp_path):
    return DeviceTrustStore(
        tmp_path / "device_trust.sqlite3",
        create=True,
    )


@pytest.fixture
def device():
    return TrustedDevice(
        device_id="station-01",
        public_key=export_public_key(
            generate_device_key()
        ),
        permissions=(
            DevicePermission.STATUS_READ,
            DevicePermission.TASK_SUBMIT,
        ),
        approval_digest="a" * 64,
    )


def execute_sql(path, sql, parameters=()):
    with closing(sqlite3.connect(path)) as connection:
        with connection:
            connection.execute(sql, parameters)


def test_missing_database(tmp_path):
    path = tmp_path / "missing.sqlite3"

    with pytest.raises(DeviceTrustError):
        DeviceTrustStore(path)

    assert not path.exists()


def test_database_creation(tmp_path):
    path = tmp_path / "trust.sqlite3"

    store = DeviceTrustStore(path, create=True)

    assert path.is_file()
    assert len(store.server_id) == 64
    assert store.load_devices() == ()


def test_server_identity_persistence(store):
    restored = DeviceTrustStore(store._path)

    assert restored.server_id == store.server_id


def test_independent_server_identities(tmp_path):
    first = DeviceTrustStore(
        tmp_path / "first.sqlite3", create=True
    )

    second = DeviceTrustStore(
        tmp_path / "second.sqlite3", create=True
    )

    assert first.server_id != second.server_id


def test_overwrite_blocked(store):
    with pytest.raises(FileExistsError):
        DeviceTrustStore(store._path, create=True)


def test_save_and_restore(store, device):
    store.save_device(device)

    restored = DeviceTrustStore(store._path)

    saved = restored.load_devices()[0]

    assert saved.device_id == device.device_id
    assert saved.public_key == device.public_key
    assert saved.key_fingerprint == device.key_fingerprint
    assert saved.approval_digest == device.approval_digest
    assert saved.state is DeviceTrustState.TRUSTED
    assert set(saved.permissions) == set(device.permissions)


def test_permissions_restored(store, device):
    store.save_device(device)

    saved = store.load_devices()[0]

    for permission in DevicePermission:
        assert saved.allows(permission) == (
            permission in device.permissions
        )


def test_duplicate_identity(store, device):
    store.save_device(device)

    duplicate = replace(
        device,
        public_key=export_public_key(
            generate_device_key()
        ),
    )

    with pytest.raises(DeviceTrustError):
        store.save_device(duplicate)

    assert len(store.load_devices()) == 1


def test_duplicate_key(store, device):
    store.save_device(device)

    with pytest.raises(DeviceTrustError):
        store.save_device(
            replace(device, device_id="station-02")
        )

    assert len(store.load_devices()) == 1


def test_revocation_persistence(store, device):
    store.save_device(device)

    assert store.revoke_device(device.device_id)

    restored = DeviceTrustStore(store._path)

    saved = restored.load_devices()[0]

    assert saved.state is DeviceTrustState.REVOKED

    assert not any(
        saved.allows(permission)
        for permission in DevicePermission
    )


def test_revocation_idempotent(store, device):
    store.save_device(device)

    assert store.revoke_device(device.device_id)
    assert store.revoke_device(device.device_id)


def test_unknown_revocation(store):
    assert not store.revoke_device("unknown")


def test_revoked_identity_reuse_blocked(store, device):
    store.save_device(device)
    store.revoke_device(device.device_id)

    with pytest.raises(DeviceTrustError):
        store.save_device(device)


def test_revoked_key_reuse_blocked(store, device):
    store.save_device(device)
    store.revoke_device(device.device_id)

    with pytest.raises(DeviceTrustError):
        store.save_device(
            replace(device, device_id="station-02")
        )


def test_invalid_initial_state(store, device):
    revoked = replace(
        device,
        state=DeviceTrustState.REVOKED,
    )

    with pytest.raises(DeviceTrustError):
        store.save_device(revoked)


def test_invalid_device_type(store):
    with pytest.raises(TypeError):
        store.save_device({})


def test_invalid_schema_version(store):
    execute_sql(
        store._path,
        "UPDATE metadata SET value = ? WHERE key = ?",
        ("999", "schema_version"),
    )

    with pytest.raises(DeviceTrustError):
        DeviceTrustStore(store._path)


def test_invalid_server_identity(store):
    execute_sql(
        store._path,
        "UPDATE metadata SET value = ? WHERE key = ?",
        ("invalid", "server_id"),
    )

    with pytest.raises(DeviceTrustError):
        DeviceTrustStore(store._path)


def test_missing_server_identity(store):
    execute_sql(
        store._path,
        "DELETE FROM metadata WHERE key = ?",
        ("server_id",),
    )

    with pytest.raises(DeviceTrustError):
        DeviceTrustStore(store._path)


def test_fingerprint_mismatch(store, device):
    store.save_device(device)

    fingerprint = "0" * 64

    if fingerprint == device.key_fingerprint:
        fingerprint = "1" * 64

    execute_sql(
        store._path,
        "UPDATE trusted_devices SET key_fingerprint = ?",
        (fingerprint,),
    )

    with pytest.raises(DeviceTrustError):
        store.load_devices()


@pytest.mark.parametrize("permissions", [
    "invalid-json",
    "{}",
    "null",
    "[123]",
    '["unknown_permission"]',
    '["status_read","status_read"]',
])
def test_invalid_stored_permissions(
    store, device, permissions
):
    store.save_device(device)

    execute_sql(
        store._path,
        "UPDATE trusted_devices SET permissions = ?",
        (permissions,),
    )

    with pytest.raises(DeviceTrustError):
        store.load_devices()


def test_invalid_approval_digest(store, device):
    store.save_device(device)

    execute_sql(
        store._path,
        "UPDATE trusted_devices SET approval_digest = ?",
        ("z" * 64,),
    )

    with pytest.raises(DeviceTrustError):
        store.load_devices()


def test_device_limit(store, device, monkeypatch):
    monkeypatch.setattr(
        DeviceTrustStore, "MAX_DEVICES", 1
    )

    store.save_device(device)

    second = replace(
        device,
        device_id="station-02",
        public_key=export_public_key(
            generate_device_key()
        ),
    )

    with pytest.raises(DeviceTrustError):
        store.save_device(second)

    assert len(store.load_devices()) == 1


def test_restore_device_limit(store, device, monkeypatch):
    store.save_device(device)

    store.save_device(
        replace(
            device,
            device_id="station-02",
            public_key=export_public_key(
                generate_device_key()
            ),
        )
    )

    monkeypatch.setattr(
        DeviceTrustStore, "MAX_DEVICES", 1
    )

    with pytest.raises(DeviceTrustError):
        store.load_devices()


def test_independent_device_revocation(store, device):
    store.save_device(device)

    second = replace(
        device,
        device_id="station-02",
        public_key=export_public_key(
            generate_device_key()
        ),
    )

    store.save_device(second)

    assert store.revoke_device("station-01")

    devices = {
        item.device_id: item
        for item in store.load_devices()
    }

    assert devices["station-01"].state is (
        DeviceTrustState.REVOKED
    )

    assert devices["station-02"].state is (
        DeviceTrustState.TRUSTED
    )


def test_database_file_released(store, device):
    store.save_device(device)
    store.load_devices()
    store.revoke_device(device.device_id)

    path = store._path

    path.unlink()

    assert not path.exists()


@pytest.mark.parametrize("device_id", [
    None, 123, True, "", "unknown",
])
def test_invalid_revocation_identity(store, device_id):
    assert not store.revoke_device(device_id)
