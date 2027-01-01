import json
import re

from development_manager.core.trusted_device import (
    TrustedDevice,
)
from development_manager.core.device_trust import (
    DevicePermission,
    DeviceTrustState,
)
import secrets
import sqlite3

from pathlib import Path
from contextlib import contextmanager

from development_manager.core.device_trust import (
    DeviceTrustError,
)


class DeviceTrustStore:

    SCHEMA_VERSION = 1

    def __init__(self, path, *, create=False):
        if type(create) is not bool:
            raise TypeError("Invalid create flag")

        self._path = Path(path).resolve()

        if create:
            self._path.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            with self._path.open("xb"):
                pass

            self._initialize()

        elif not self._path.is_file():
            raise DeviceTrustError(
                "Device trust database missing"
            )

        self._validate()

    @contextmanager
    def _connect(self):
        uri = self._path.as_uri() + "?mode=rw"

        connection = sqlite3.connect(
            uri,
            uri=True,
            timeout=5.0,
        )

        try:
            connection.execute(
                "PRAGMA foreign_keys = ON"
            )

            connection.execute(
                "PRAGMA synchronous = FULL"
            )

            with connection:
                yield connection

        finally:
            connection.close()

    def _initialize(self):
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")

            connection.execute("""
                CREATE TABLE metadata (
                    key TEXT PRIMARY KEY NOT NULL,
                    value TEXT NOT NULL
                )
            """)

            connection.execute("""
                CREATE TABLE trusted_devices (
                    device_id TEXT PRIMARY KEY NOT NULL,
                    public_key BLOB NOT NULL UNIQUE,
                    key_fingerprint TEXT NOT NULL UNIQUE,
                    permissions TEXT NOT NULL,
                    approval_digest TEXT NOT NULL,
                    state TEXT NOT NULL
                        CHECK (state IN ('trusted', 'revoked')),
                    CHECK (length(public_key) = 32),
                    CHECK (length(key_fingerprint) = 64),
                    CHECK (length(approval_digest) = 64)
                )
            """)

            connection.executemany(
                "INSERT INTO metadata VALUES (?, ?)",
                (
                    ("schema_version", str(self.SCHEMA_VERSION)),
                    ("server_id", secrets.token_hex(32)),
                ),
            )

    def _validate(self):
        with self._connect() as connection:
            result = connection.execute(
                "PRAGMA integrity_check"
            ).fetchall()

            if result != [("ok",)]:
                raise DeviceTrustError(
                    "Device trust database corrupted"
                )

            metadata = dict(
                connection.execute(
                    "SELECT key, value FROM metadata"
                ).fetchall()
            )

            if set(metadata) != {
                "schema_version", "server_id"
            }:
                raise DeviceTrustError(
                    "Invalid database metadata"
                )

            if metadata["schema_version"] != str(
                self.SCHEMA_VERSION
            ):
                raise DeviceTrustError(
                    "Unsupported trust database version"
                )

            if not re.fullmatch(
                r"[a-f0-9]{64}",
                metadata["server_id"],
            ):
                raise DeviceTrustError(
                    "Invalid stored server identity"
                )

            connection.execute("""
                SELECT
                    device_id,
                    public_key,
                    key_fingerprint,
                    permissions,
                    approval_digest,
                    state
                FROM trusted_devices
                LIMIT 0
            """)

    @property
    def server_id(self):
        with self._connect() as connection:
            row = connection.execute(
                "SELECT value FROM metadata WHERE key = ?",
                ("server_id",),
            ).fetchone()

            if row is None or not re.fullmatch(
                r"[a-f0-9]{64}", row[0]
            ):
                raise DeviceTrustError(
                    "Invalid stored server identity"
                )

            return row[0]


    MAX_DEVICES = 1024

    def save_device(self, device):
        if type(device) is not TrustedDevice:
            raise TypeError("Invalid trusted device")

        if device.state is not DeviceTrustState.TRUSTED:
            raise DeviceTrustError(
                "Invalid initial trust state"
            )

        permissions = json.dumps(
            sorted(
                permission.value
                for permission in device.permissions
            ),
            separators=(",", ":"),
        )

        try:
            with self._connect() as connection:
                connection.execute("BEGIN IMMEDIATE")

                count = connection.execute(
                    "SELECT COUNT(*) FROM trusted_devices"
                ).fetchone()[0]

                if count >= self.MAX_DEVICES:
                    raise DeviceTrustError(
                        "Trusted device limit exceeded"
                    )

                connection.execute("""
                    INSERT INTO trusted_devices (
                        device_id,
                        public_key,
                        key_fingerprint,
                        permissions,
                        approval_digest,
                        state
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (
                    device.device_id,
                    device.public_key,
                    device.key_fingerprint,
                    permissions,
                    device.approval_digest,
                    device.state.value,
                ))

        except sqlite3.IntegrityError as exc:
            raise DeviceTrustError(
                "Trusted device identity conflict"
            ) from exc

    @staticmethod
    def _decode_device(row):
        (
            device_id,
            public_key,
            fingerprint,
            permissions,
            approval_digest,
            state,
        ) = row

        try:
            values = json.loads(permissions)

            if type(values) is not list:
                raise ValueError("Invalid permissions")

            if any(type(value) is not str for value in values):
                raise ValueError("Invalid permission value")

            trust_state = DeviceTrustState(state)

            if trust_state not in (
                DeviceTrustState.TRUSTED,
                DeviceTrustState.REVOKED,
            ):
                raise ValueError("Invalid trust state")

            device = TrustedDevice(
                device_id=device_id,
                public_key=public_key,
                permissions=tuple(
                    DevicePermission(value)
                    for value in values
                ),
                approval_digest=approval_digest,
                state=trust_state,
            )

            if device.key_fingerprint != fingerprint:
                raise ValueError("Stored key fingerprint mismatch")

            return device

        except (ValueError, TypeError, DeviceTrustError) as exc:
            raise DeviceTrustError(
                "Invalid stored trusted device"
            ) from exc

    def load_devices(self):
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT
                    device_id,
                    public_key,
                    key_fingerprint,
                    permissions,
                    approval_digest,
                    state
                FROM trusted_devices
                ORDER BY device_id
                LIMIT ?
            """, (self.MAX_DEVICES + 1,)).fetchall()

        if len(rows) > self.MAX_DEVICES:
            raise DeviceTrustError(
                "Trusted device limit exceeded"
            )

        devices = tuple(
            self._decode_device(row)
            for row in rows
        )

        if len({d.device_id for d in devices}) != len(devices):
            raise DeviceTrustError(
                "Duplicate stored device identity"
            )

        if len({d.public_key for d in devices}) != len(devices):
            raise DeviceTrustError(
                "Duplicate stored device key"
            )

        return devices

    def revoke_device(self, device_id):
        if type(device_id) is not str:
            return False

        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")

            result = connection.execute("""
                UPDATE trusted_devices
                SET state = ?
                WHERE device_id = ?
                AND state IN (?, ?)
            """, (
                DeviceTrustState.REVOKED.value,
                device_id,
                DeviceTrustState.TRUSTED.value,
                DeviceTrustState.REVOKED.value,
            ))

            return result.rowcount == 1
