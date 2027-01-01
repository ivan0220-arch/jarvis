import pytest

from development_manager.core.device_pairing import (
    create_pairing_request,
    verify_pairing_token,
)

from development_manager.core.device_pairing_manager import (
    DevicePairingManager,
)

from development_manager.core.device_trust import (
    DeviceTrustError,
)


def test_pairing_token():
    request, token = create_pairing_request("station")

    assert verify_pairing_token(request, token)
    assert token not in repr(request)
    assert request.expires_at - request.created_at == pytest.approx(300, rel=0, abs=1e-8)


def test_unique_tokens():
    first, token1 = create_pairing_request("station")
    second, token2 = create_pairing_request("station")

    assert first.request_id != second.request_id
    assert token1 != token2
    assert not verify_pairing_token(first, token2)


@pytest.mark.parametrize("device_id", [
    "", None, 123, True, "bad id", "a" * 129,
])
def test_invalid_device_identity(device_id):
    with pytest.raises(ValueError):
        create_pairing_request(device_id)


@pytest.mark.parametrize("token", [
    None, 123, True, "", "invalid", "a" * 43,
])
def test_invalid_token(token):
    request, _ = create_pairing_request("station")

    assert not verify_pairing_token(request, token)


def test_token_expiration(monkeypatch):
    from development_manager.core import device_pairing

    request, token = create_pairing_request("station")

    monkeypatch.setattr(
        device_pairing.time,
        "monotonic",
        lambda: request.expires_at,
    )

    assert request.is_expired()
    assert not verify_pairing_token(request, token)


def test_pairing_consumption():
    manager = DevicePairingManager()
    request, token = manager.create("station")

    assert manager.pending_count() == 1
    assert manager.consume(request.request_id, token) == "station"
    assert manager.pending_count() == 0

    with pytest.raises(DeviceTrustError):
        manager.consume(request.request_id, token)


def test_duplicate_pending_request():
    manager = DevicePairingManager()
    manager.create("station")

    with pytest.raises(DeviceTrustError):
        manager.create("station")


def test_wrong_token_preserves_request():
    manager = DevicePairingManager()
    request, token = manager.create("station")

    with pytest.raises(DeviceTrustError):
        manager.consume(request.request_id, "invalid")

    assert manager.pending_count() == 1
    assert manager.consume(request.request_id, token) == "station"


def test_pending_limit():
    manager = DevicePairingManager()

    for i in range(manager.MAX_PENDING):
        manager.create(f"node{i}")

    with pytest.raises(DeviceTrustError):
        manager.create("overflow")

    assert manager.pending_count() == manager.MAX_PENDING


def test_expired_request_removed(monkeypatch):
    from development_manager.core import device_pairing

    manager = DevicePairingManager()
    request, token = manager.create("station")

    monkeypatch.setattr(
        device_pairing.time,
        "monotonic",
        lambda: request.expires_at,
    )

    assert manager.pending_count() == 0

    with pytest.raises(DeviceTrustError):
        manager.consume(request.request_id, token)

    manager.create("station")
    assert manager.pending_count() == 1


def test_concurrent_token_consumption():
    from concurrent.futures import ThreadPoolExecutor

    manager = DevicePairingManager()
    request, token = manager.create("station")

    def consume(_):
        try:
            manager.consume(request.request_id, token)
            return True
        except DeviceTrustError:
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(consume, range(100)))

    assert results.count(True) == 1
    assert results.count(False) == 99
    assert manager.pending_count() == 0


def test_wrong_device_preserves_token():
    manager = DevicePairingManager()
    request, token = manager.create("station-01")

    with pytest.raises(DeviceTrustError):
        manager.consume(
            request.request_id,
            token,
            device_id="station-02",
        )

    assert manager.pending_count() == 1

    assert manager.consume(
        request.request_id,
        token,
        device_id="station-01",
    ) == "station-01"

    assert manager.pending_count() == 0


@pytest.mark.parametrize("device_id", [
    123, True, "", "wrong-device",
])
def test_invalid_device_preserves_token(device_id):
    manager = DevicePairingManager()
    request, token = manager.create("station")

    with pytest.raises(DeviceTrustError):
        manager.consume(
            request.request_id,
            token,
            device_id=device_id,
        )

    assert manager.pending_count() == 1
