import pytest

from development_manager.core.device_approval_scope import (
    DeviceApprovalScope,
)
from development_manager.core.device_identity import (
    generate_device_key,
    export_public_key,
    public_key_fingerprint,
)
from development_manager.core.device_trust import (
    DevicePermission,
)


def make_fingerprint():
    return public_key_fingerprint(
        export_public_key(generate_device_key())
    )


def make_scope(fingerprint):
    return DeviceApprovalScope(
        request_id="a" * 32,
        device_id="station-01",
        permissions=(DevicePermission.STATUS_READ,),
        key_fingerprint=fingerprint,
    )


def test_public_key_binding():
    fingerprint = make_fingerprint()
    scope = make_scope(fingerprint)

    assert scope.key_fingerprint == fingerprint
    assert len(scope.digest) == 64


def test_key_substitution_detected():
    original = make_scope(make_fingerprint())
    modified = make_scope(make_fingerprint())

    assert original.digest != modified.digest


def test_key_removal_detected():
    original = make_scope(make_fingerprint())
    modified = make_scope(None)

    assert original.digest != modified.digest


def test_same_key_same_digest():
    fingerprint = make_fingerprint()

    assert (
        make_scope(fingerprint).digest
        == make_scope(fingerprint).digest
    )


@pytest.mark.parametrize("fingerprint", [
    "",
    123,
    True,
    "a" * 63,
    "a" * 65,
    "z" * 64,
    "A" * 64,
])
def test_invalid_fingerprint(fingerprint):
    with pytest.raises(ValueError):
        make_scope(fingerprint)
