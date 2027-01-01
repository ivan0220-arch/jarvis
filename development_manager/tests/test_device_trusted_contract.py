import pytest

from dataclasses import replace

from development_manager.core.trusted_device import (
    TrustedDevice,
)
from development_manager.core.device_identity import (
    generate_device_key,
    export_public_key,
    public_key_fingerprint,
)
from development_manager.core.device_trust import (
    DevicePermission,
    DeviceTrustState,
)


@pytest.fixture
def device():
    return TrustedDevice(
        device_id="station-01",
        public_key=export_public_key(generate_device_key()),
        permissions=(DevicePermission.STATUS_READ,),
        approval_digest="a" * 64,
    )


def test_trusted_device(device):
    assert device.state is DeviceTrustState.TRUSTED
    assert device.device_id == "station-01"
    assert len(device.public_key) == 32


def test_key_fingerprint(device):
    assert device.key_fingerprint == (
        public_key_fingerprint(device.public_key)
    )


@pytest.mark.parametrize("permission", list(DevicePermission))
def test_permission_isolation(device, permission):
    assert device.allows(permission) == (
        permission is DevicePermission.STATUS_READ
    )


@pytest.mark.parametrize("state", [
    DeviceTrustState.PENDING,
    DeviceTrustState.REVOKED,
])
def test_untrusted_device_blocked(device, state):
    modified = replace(
        device,
        state=state,
        permissions=tuple(DevicePermission),
    )

    assert not any(
        modified.allows(permission)
        for permission in DevicePermission
    )


def test_empty_permissions(device):
    modified = replace(device, permissions=())

    assert not any(
        modified.allows(permission)
        for permission in DevicePermission
    )


def test_all_permissions(device):
    modified = replace(
        device,
        permissions=tuple(DevicePermission),
    )

    assert all(
        modified.allows(permission)
        for permission in DevicePermission
    )


@pytest.mark.parametrize("permission", [
    None, 123, True, "", "status_read",
])
def test_invalid_permission_type(device, permission):
    assert not device.allows(permission)


@pytest.mark.parametrize("device_id", [
    None, 123, True, "", "invalid id", "x" * 129,
])
def test_invalid_device_identity(device, device_id):
    with pytest.raises(ValueError):
        replace(device, device_id=device_id)


@pytest.mark.parametrize("public_key", [
    None, 123, "", b"", b"x" * 31, b"x" * 33,
])
def test_invalid_public_key(device, public_key):
    with pytest.raises(ValueError):
        replace(device, public_key=public_key)


@pytest.mark.parametrize("permissions", [
    None,
    "status_read",
    ["status_read"],
    (None,),
    ("status_read",),
    (
        DevicePermission.STATUS_READ,
        DevicePermission.STATUS_READ,
    ),
])
def test_invalid_permissions(device, permissions):
    with pytest.raises(ValueError):
        replace(device, permissions=permissions)


@pytest.mark.parametrize("digest", [
    None, 123, True, "", "a" * 63, "a" * 65, "z" * 64,
])
def test_invalid_approval_digest(device, digest):
    with pytest.raises(ValueError):
        replace(device, approval_digest=digest)


@pytest.mark.parametrize("state", [
    None, 123, "trusted", "revoked",
])
def test_invalid_trust_state(device, state):
    with pytest.raises(ValueError):
        replace(device, state=state)


def test_immutable_device(device):
    from dataclasses import FrozenInstanceError

    with pytest.raises(FrozenInstanceError):
        device.permissions = tuple(DevicePermission)

    with pytest.raises(FrozenInstanceError):
        device.public_key = b"x" * 32

    with pytest.raises(FrozenInstanceError):
        device.state = DeviceTrustState.REVOKED
