import hashlib

from cryptography.exceptions import InvalidSignature

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
)


def generate_device_key():
    return Ed25519PrivateKey.generate()


def export_public_key(private_key):
    if not isinstance(private_key, Ed25519PrivateKey):
        raise TypeError("Invalid private key")

    return private_key.public_key().public_bytes(
        Encoding.Raw,
        PublicFormat.Raw,
    )


def load_public_key(public_key):
    if type(public_key) is not bytes or len(public_key) != 32:
        raise ValueError("Invalid public key")

    return Ed25519PublicKey.from_public_bytes(public_key)


def public_key_fingerprint(public_key):
    load_public_key(public_key)

    return hashlib.sha256(public_key).hexdigest()


def sign_device_message(private_key, message):
    if not isinstance(private_key, Ed25519PrivateKey):
        raise TypeError("Invalid private key")

    if type(message) is not bytes or not 1 <= len(message) <= 4096:
        raise ValueError("Invalid message")

    return private_key.sign(message)


def verify_device_signature(public_key, message, signature):
    if type(message) is not bytes or not 1 <= len(message) <= 4096:
        return False

    if type(signature) is not bytes or len(signature) != 64:
        return False

    try:
        key = load_public_key(public_key)
        key.verify(signature, message)

        return True

    except (InvalidSignature, ValueError, TypeError):
        return False
