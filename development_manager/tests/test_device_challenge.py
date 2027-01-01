import pytest

from development_manager.core.device_challenge import (
    DeviceChallengeManager,
)
from development_manager.core.device_identity import (
    generate_device_key,
    export_public_key,
    sign_device_message,
)
from development_manager.core.device_trust import (
    DeviceTrustError,
)


@pytest.fixture
def identity():
    private_key = generate_device_key()
    return private_key, export_public_key(private_key)


def test_challenge_response(identity):
    private_key, public_key = identity
    manager = DeviceChallengeManager()

    challenge = manager.create("station", public_key)
    signature = sign_device_message(
        private_key, challenge.message()
    )

    assert len(challenge.nonce) == 32
    assert challenge.expires_at - challenge.created_at == 60
    assert manager.pending_count() == 1

    assert manager.verify(
        challenge.challenge_id, "station", signature
    )

    assert manager.pending_count() == 0

    assert not manager.verify(
        challenge.challenge_id, "station", signature
    )


def test_unique_challenges(identity):
    _, public_key = identity
    manager = DeviceChallengeManager()

    first = manager.create("station-01", public_key)
    second = manager.create("station-02", public_key)

    assert first.challenge_id != second.challenge_id
    assert first.nonce != second.nonce
    assert first.message() != second.message()


def test_duplicate_challenge(identity):
    _, public_key = identity
    manager = DeviceChallengeManager()

    manager.create("station", public_key)

    with pytest.raises(DeviceTrustError):
        manager.create("station", public_key)


def test_foreign_key(identity):
    private_key, public_key = identity
    manager = DeviceChallengeManager()

    challenge = manager.create("station", public_key)

    foreign_signature = sign_device_message(
        generate_device_key(), challenge.message()
    )

    assert not manager.verify(
        challenge.challenge_id,
        "station",
        foreign_signature,
    )

    assert manager.pending_count() == 1

    signature = sign_device_message(
        private_key, challenge.message()
    )

    assert manager.verify(
        challenge.challenge_id, "station", signature
    )


def test_foreign_device(identity):
    private_key, public_key = identity
    manager = DeviceChallengeManager()

    challenge = manager.create("station", public_key)
    signature = sign_device_message(
        private_key, challenge.message()
    )

    assert not manager.verify(
        challenge.challenge_id, "foreign", signature
    )

    assert manager.pending_count() == 1

    assert manager.verify(
        challenge.challenge_id, "station", signature
    )


def test_expired_challenge(identity, monkeypatch):
    from development_manager.core import device_challenge

    private_key, public_key = identity
    manager = DeviceChallengeManager()

    challenge = manager.create("station", public_key)
    signature = sign_device_message(
        private_key, challenge.message()
    )

    monkeypatch.setattr(
        device_challenge.time,
        "monotonic",
        lambda: challenge.expires_at,
    )

    assert not manager.verify(
        challenge.challenge_id, "station", signature
    )

    assert manager.pending_count() == 0

    manager.create("station", public_key)
    assert manager.pending_count() == 1


def test_challenge_limit(identity):
    _, public_key = identity
    manager = DeviceChallengeManager()

    for i in range(manager.MAX_PENDING):
        manager.create(f"station-{i}", public_key)

    with pytest.raises(DeviceTrustError):
        manager.create("overflow", public_key)

    assert manager.pending_count() == manager.MAX_PENDING


@pytest.mark.parametrize("device_id", [
    None, 123, True, "", "invalid id", "x" * 129,
])
def test_invalid_device(identity, device_id):
    _, public_key = identity
    manager = DeviceChallengeManager()

    with pytest.raises(DeviceTrustError):
        manager.create(device_id, public_key)


@pytest.mark.parametrize("signature", [
    None, 123, "", b"", b"x" * 63, b"x" * 64,
])
def test_invalid_signature(identity, signature):
    _, public_key = identity
    manager = DeviceChallengeManager()

    challenge = manager.create("station", public_key)

    assert not manager.verify(
        challenge.challenge_id, "station", signature
    )

    assert manager.pending_count() == 1


def test_concurrent_challenge_verification(identity):
    from concurrent.futures import ThreadPoolExecutor

    private_key, public_key = identity
    manager = DeviceChallengeManager()

    challenge = manager.create("station", public_key)
    signature = sign_device_message(
        private_key, challenge.message()
    )

    def verify(_):
        return manager.verify(
            challenge.challenge_id,
            "station",
            signature,
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(verify, range(100)))

    assert results.count(True) == 1
    assert results.count(False) == 99
    assert manager.pending_count() == 0


def test_signature_from_another_challenge(identity):
    private_key, public_key = identity
    manager = DeviceChallengeManager()

    first = manager.create("station-01", public_key)
    second = manager.create("station-02", public_key)

    signature = sign_device_message(
        private_key, first.message()
    )

    assert not manager.verify(
        second.challenge_id,
        "station-02",
        signature,
    )

    assert manager.pending_count() == 2
