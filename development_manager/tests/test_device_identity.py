import hashlib

import pytest

from development_manager.core.device_identity import (
    generate_device_key,
    export_public_key,
    load_public_key,
    public_key_fingerprint,
    sign_device_message,
    verify_device_signature,
)


def test_device_key_generation():
    private_key = generate_device_key()
    public_key = export_public_key(private_key)

    assert type(public_key) is bytes
    assert len(public_key) == 32
    assert load_public_key(public_key) is not None


def test_unique_device_keys():
    first = export_public_key(generate_device_key())
    second = export_public_key(generate_device_key())

    assert first != second


def test_public_key_fingerprint():
    public_key = export_public_key(generate_device_key())

    assert public_key_fingerprint(public_key) == (
        hashlib.sha256(public_key).hexdigest()
    )


def test_valid_signature():
    private_key = generate_device_key()
    public_key = export_public_key(private_key)
    message = b"JARVIS device authentication"

    signature = sign_device_message(private_key, message)

    assert len(signature) == 64
    assert verify_device_signature(
        public_key, message, signature
    )


def test_modified_message():
    private_key = generate_device_key()
    public_key = export_public_key(private_key)
    signature = sign_device_message(private_key, b"original")

    assert not verify_device_signature(
        public_key, b"modified", signature
    )


def test_foreign_public_key():
    private_key = generate_device_key()
    foreign_key = export_public_key(generate_device_key())

    signature = sign_device_message(private_key, b"challenge")

    assert not verify_device_signature(
        foreign_key, b"challenge", signature
    )


def test_modified_signature():
    private_key = generate_device_key()
    public_key = export_public_key(private_key)

    signature = sign_device_message(private_key, b"challenge")
    modified = bytes([signature[0] ^ 1]) + signature[1:]

    assert not verify_device_signature(
        public_key, b"challenge", modified
    )


@pytest.mark.parametrize("public_key", [
    None, 123, "", b"", b"x" * 31, b"x" * 33,
])
def test_invalid_public_key(public_key):
    with pytest.raises(ValueError):
        load_public_key(public_key)

    assert not verify_device_signature(
        public_key, b"challenge", b"x" * 64
    )


@pytest.mark.parametrize("message", [
    None, 123, "challenge", b"", b"x" * 4097,
])
def test_invalid_message(message):
    private_key = generate_device_key()
    public_key = export_public_key(private_key)

    with pytest.raises(ValueError):
        sign_device_message(private_key, message)

    assert not verify_device_signature(
        public_key, message, b"x" * 64
    )


@pytest.mark.parametrize("signature", [
    None, 123, "", b"", b"x" * 63, b"x" * 65,
])
def test_invalid_signature(signature):
    public_key = export_public_key(generate_device_key())

    assert not verify_device_signature(
        public_key, b"challenge", signature
    )


@pytest.mark.parametrize("private_key", [
    None, 123, b"x" * 32,
])
def test_invalid_private_key(private_key):
    with pytest.raises(TypeError):
        export_public_key(private_key)

    with pytest.raises(TypeError):
        sign_device_message(private_key, b"challenge")


def test_maximum_message_size():
    private_key = generate_device_key()
    public_key = export_public_key(private_key)

    message = b"x" * 4096
    signature = sign_device_message(private_key, message)

    assert verify_device_signature(
        public_key, message, signature
    )
