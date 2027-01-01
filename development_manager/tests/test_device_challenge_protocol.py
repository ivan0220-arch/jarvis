import json

import pytest

from dataclasses import replace

from development_manager.core.device_challenge import (
    DeviceChallengeManager,
)
from development_manager.core.device_identity import (
    generate_device_key,
    export_public_key,
    sign_device_message,
    public_key_fingerprint,
)
from development_manager.core.device_approval_scope import (
    DeviceApprovalScope,
)
from development_manager.core.device_trust import (
    DevicePermission,
    DeviceTrustError,
)


@pytest.fixture
def setup():
    private_key = generate_device_key()
    public_key = export_public_key(private_key)

    scope = DeviceApprovalScope(
        request_id="a" * 32,
        device_id="station-01",
        permissions=(DevicePermission.STATUS_READ,),
        key_fingerprint=public_key_fingerprint(public_key),
    )

    manager = DeviceChallengeManager(server_id="b" * 64)

    challenge = manager.create(
        scope.device_id,
        public_key,
        purpose="jarvis_device_enrollment",
        scope_digest=scope.digest,
    )

    return manager, private_key, public_key, scope, challenge


def test_protocol_version(setup):
    _, _, _, scope, challenge = setup

    payload = json.loads(challenge.message())

    assert payload["version"] == 2
    assert payload["server_id"] == "b" * 64
    assert payload["purpose"] == "jarvis_device_enrollment"
    assert payload["scope_digest"] == scope.digest


def test_server_substitution(setup):
    manager, private_key, _, scope, challenge = setup

    modified = replace(challenge, server_id="c" * 64)

    signature = sign_device_message(
        private_key, modified.message()
    )

    assert not manager.verify(
        challenge.challenge_id,
        scope.device_id,
        signature,
    )


def test_purpose_substitution(setup):
    manager, private_key, _, scope, challenge = setup

    modified = replace(
        challenge,
        purpose="jarvis_device_authentication",
        scope_digest=None,
    )

    signature = sign_device_message(
        private_key, modified.message()
    )

    assert not manager.verify(
        challenge.challenge_id,
        scope.device_id,
        signature,
    )


def test_permission_escalation(setup):
    manager, private_key, _, scope, challenge = setup

    modified_scope = replace(
        scope,
        permissions=(
            DevicePermission.STATUS_READ,
            DevicePermission.TASK_EXECUTE,
        ),
    )

    modified = replace(
        challenge,
        scope_digest=modified_scope.digest,
    )

    signature = sign_device_message(
        private_key, modified.message()
    )

    assert not manager.verify(
        challenge.challenge_id,
        scope.device_id,
        signature,
    )


def test_request_substitution(setup):
    manager, private_key, _, scope, challenge = setup

    modified_scope = replace(
        scope,
        request_id="d" * 32,
    )

    modified = replace(
        challenge,
        scope_digest=modified_scope.digest,
    )

    signature = sign_device_message(
        private_key, modified.message()
    )

    assert not manager.verify(
        challenge.challenge_id,
        scope.device_id,
        signature,
    )


@pytest.mark.parametrize("server_id", [
    "", 123, True, "a" * 63, "a" * 65, "z" * 64,
])
def test_invalid_server_identity(server_id):
    with pytest.raises(ValueError):
        DeviceChallengeManager(server_id=server_id)


@pytest.mark.parametrize("purpose", [
    None, 123, "", "unknown",
])
def test_invalid_purpose(setup, purpose):
    _, _, public_key, _, _ = setup

    manager = DeviceChallengeManager()

    with pytest.raises(DeviceTrustError):
        manager.create(
            "station-02",
            public_key,
            purpose=purpose,
        )


@pytest.mark.parametrize("digest", [
    None, "", 123, "a" * 63, "z" * 64,
])
def test_invalid_enrollment_scope(setup, digest):
    _, _, public_key, _, _ = setup

    manager = DeviceChallengeManager()

    with pytest.raises(DeviceTrustError):
        manager.create(
            "station-02",
            public_key,
            purpose="jarvis_device_enrollment",
            scope_digest=digest,
        )


def test_authentication_scope_rejected(setup):
    _, _, public_key, scope, _ = setup

    manager = DeviceChallengeManager()

    with pytest.raises(DeviceTrustError):
        manager.create(
            "station-02",
            public_key,
            scope_digest=scope.digest,
        )


def test_valid_signature_after_tampering(setup):
    manager, private_key, _, scope, challenge = setup

    modified = replace(challenge, server_id="f" * 64)

    wrong_signature = sign_device_message(
        private_key, modified.message()
    )

    assert not manager.verify(
        challenge.challenge_id,
        scope.device_id,
        wrong_signature,
    )

    valid_signature = sign_device_message(
        private_key, challenge.message()
    )

    assert manager.verify(
        challenge.challenge_id,
        scope.device_id,
        valid_signature,
    )


def test_duplicate_permissions_rejected(setup):
    _, _, _, scope, _ = setup

    with pytest.raises(ValueError):
        replace(
            scope,
            permissions=(
                DevicePermission.STATUS_READ,
                DevicePermission.STATUS_READ,
            ),
        )
