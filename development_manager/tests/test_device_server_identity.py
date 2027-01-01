import pytest

from development_manager.core.trusted_device_registry import (
    TrustedDeviceRegistry,
)
from development_manager.core.device_authentication import (
    DeviceAuthenticationManager,
)


def test_configured_server_identity():
    registry = TrustedDeviceRegistry(
        server_id="a" * 64,
    )

    assert registry.server_id == "a" * 64


def test_generated_server_identity():
    registry = TrustedDeviceRegistry()

    assert len(registry.server_id) == 64
    assert registry.server_id == registry.server_id


def test_independent_server_identities():
    first = TrustedDeviceRegistry()
    second = TrustedDeviceRegistry()

    assert first.server_id != second.server_id


def test_matching_server_identity():
    registry = TrustedDeviceRegistry(
        server_id="a" * 64,
    )

    manager = DeviceAuthenticationManager(
        registry,
        server_id=registry.server_id,
    )

    assert manager is not None


def test_mismatched_server_identity():
    registry = TrustedDeviceRegistry(
        server_id="a" * 64,
    )

    with pytest.raises(
        ValueError,
        match="Server identity mismatch",
    ):
        DeviceAuthenticationManager(
            registry,
            server_id="b" * 64,
        )


def test_generated_identity_reused():
    registry = TrustedDeviceRegistry()

    manager = DeviceAuthenticationManager(
        registry,
        server_id=registry.server_id,
    )

    assert manager is not None


def test_server_identity_read_only():
    registry = TrustedDeviceRegistry(
        server_id="a" * 64,
    )

    with pytest.raises(AttributeError):
        registry.server_id = "b" * 64
