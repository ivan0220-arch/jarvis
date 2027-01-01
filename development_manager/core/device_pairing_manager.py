from threading import RLock

from development_manager.core.device_pairing import (
    create_pairing_request,
    verify_pairing_token,
)

from development_manager.core.device_trust import (
    DeviceTrustError,
)


class DevicePairingManager:

    MAX_PENDING = 128

    def __init__(self):
        self._requests = {}
        self._lock = RLock()

    def _purge_expired(self):
        expired = [
            key
            for key, request in self._requests.items()
            if request.is_expired()
        ]

        for key in expired:
            del self._requests[key]

    def create(self, device_id):
        with self._lock:
            self._purge_expired()

            if len(self._requests) >= self.MAX_PENDING:
                raise DeviceTrustError(
                    "Pairing request limit exceeded"
                )

            if any(
                request.device_id == device_id
                for request in self._requests.values()
            ):
                raise DeviceTrustError(
                    "Pairing request already exists"
                )

            request, token = create_pairing_request(device_id)

            if request.request_id in self._requests:
                raise DeviceTrustError("Request identity conflict")

            self._requests[request.request_id] = request

            return request, token

    def consume(self, request_id, token, *, device_id=None):
        if type(request_id) is not str:
            raise DeviceTrustError("Invalid pairing request")

        if device_id is not None and type(device_id) is not str:
            raise DeviceTrustError("Invalid pairing request")

        with self._lock:
            self._purge_expired()

            request = self._requests.get(request_id)

            if request is None:
                raise DeviceTrustError("Invalid pairing request")

            if device_id is not None and request.device_id != device_id:
                raise DeviceTrustError("Invalid pairing request")

            if not verify_pairing_token(request, token):
                raise DeviceTrustError("Invalid pairing request")

            del self._requests[request_id]

            return request.device_id

    def pending_count(self):
        with self._lock:
            self._purge_expired()
            return len(self._requests)
