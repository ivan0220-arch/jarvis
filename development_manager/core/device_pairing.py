import re
import time
import secrets
import hashlib

from dataclasses import dataclass, field


PAIRING_TTL_SECONDS = 300


@dataclass(frozen=True, slots=True)
class DevicePairingRequest:
    request_id: str
    device_id: str
    token_digest: str = field(repr=False)
    created_at: float
    expires_at: float

    def is_expired(self):
        return time.monotonic() >= self.expires_at


def create_pairing_request(device_id):

    if (
        type(device_id) is not str
        or not re.fullmatch(
            r"[A-Za-z0-9_.:-]{1,128}", device_id
        )
    ):
        raise ValueError("Invalid device identity")

    token = secrets.token_urlsafe(32)
    now = time.monotonic()

    request = DevicePairingRequest(
        request_id=secrets.token_hex(16),
        device_id=device_id,
        token_digest=hashlib.sha256(
            token.encode("ascii")
        ).hexdigest(),
        created_at=now,
        expires_at=now + PAIRING_TTL_SECONDS,
    )

    return request, token


def verify_pairing_token(request, token):

    if type(request) is not DevicePairingRequest:
        return False

    if type(token) is not str:
        return False

    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return False

    if request.is_expired():
        return False

    digest = hashlib.sha256(
        token.encode("ascii")
    ).hexdigest()

    return secrets.compare_digest(
        request.token_digest, digest
    )
