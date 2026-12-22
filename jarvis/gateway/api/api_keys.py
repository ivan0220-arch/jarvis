from __future__ import annotations

import hashlib
from ipaddress import ip_address
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path


DB_PATH = Path("development_manager/storage/data/api_keys.sqlite3")
KEY_PREFIX = "jvs_"


def _hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_ip(value: str) -> str:
    if not isinstance(value, str) or "%" in value:
        raise ValueError("Invalid IP address")

    return str(ip_address(value.strip()))


def _parse_ips(raw: str | None) -> list[str]:
    if raw is None:
        return []

    if not isinstance(raw, str):
        raise ValueError("allowed_ips must be a string or None")

    ips = [
        _normalize_ip(ip)
        for ip in raw.split(",")
        if ip.strip()
    ]

    if not ips:
        raise ValueError("allowed_ips must not be empty")

    return ips


class ApiKeyStore:
    def __init__(self, db_path: Path | str = DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")

            conn.execute("""
                CREATE TABLE IF NOT EXISTS api_keys (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    key_hash TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    last_used_at TEXT,
                    revoked INTEGER NOT NULL DEFAULT 0,
                    expires_at TEXT,
                    allowed_ips TEXT
                )
            """)

            cols = {
                row["name"]
                for row in conn.execute(
                    "PRAGMA table_info(api_keys)"
                ).fetchall()
            }

            if "expires_at" not in cols:
                conn.execute(
                    "ALTER TABLE api_keys ADD COLUMN expires_at TEXT"
                )

            if "allowed_ips" not in cols:
                conn.execute(
                    "ALTER TABLE api_keys ADD COLUMN allowed_ips TEXT"
                )

            conn.commit()

    def create(
        self,
        name: str,
        ttl_days: int | None = None,
        allowed_ips: str | None = None,
    ) -> str:
        """Создать новый ключ.

        - ttl_days: None — бессрочный, N — действует N дней
        - allowed_ips: None — с любого IP, "1.2.3.4,5.6.7.8" — только с этих
        """
        if ttl_days is not None:
            if (
                isinstance(ttl_days, bool)
                or not isinstance(ttl_days, int)
                or ttl_days < 1
            ):
                raise ValueError(
                    "ttl_days must be a positive integer or None"
                )

        raw = KEY_PREFIX + secrets.token_urlsafe(32)
        key_hash = _hash_key(raw)
        now = _now_utc()
        created_at = now.isoformat()

        expires_at = None
        if ttl_days is not None:
            try:
                expires_at = (now + timedelta(days=ttl_days)).isoformat()
            except OverflowError:
                raise ValueError(
                    "ttl_days exceeds supported date range"
                ) from None

        normalized_ips = None
        if allowed_ips is not None:
            normalized_ips = ",".join(_parse_ips(allowed_ips))

        with closing(self._connect()) as conn:
            conn.execute(
                "INSERT INTO api_keys "
                "(name, key_hash, created_at, expires_at, allowed_ips) "
                "VALUES (?, ?, ?, ?, ?)",
                (name, key_hash, created_at, expires_at, normalized_ips),
            )
            conn.commit()

        return raw

    def verify(self, raw_key: str, client_ip: str | None = None) -> bool:
        if not raw_key or not raw_key.startswith(KEY_PREFIX):
            return False

        key_hash = _hash_key(raw_key)

        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT id, expires_at, allowed_ips FROM api_keys "
                "WHERE key_hash = ? AND revoked = 0",
                (key_hash,),
            ).fetchone()

            if row is None:
                return False

            expires_at = row["expires_at"]
            if expires_at is not None:
                try:
                    expires_dt = datetime.fromisoformat(expires_at)
                    if expires_dt.tzinfo is None:
                        expires_dt = expires_dt.replace(tzinfo=timezone.utc)
                    if _now_utc() >= expires_dt:
                        return False
                except ValueError:
                    return False

            allowed_raw = row["allowed_ips"]
            if allowed_raw is not None:
                if client_ip is None:
                    return False

                try:
                    ips = _parse_ips(allowed_raw)
                    normalized_client = _normalize_ip(client_ip)
                except ValueError:
                    return False

                if normalized_client not in ips:
                    return False

            cursor = conn.execute(
                "UPDATE api_keys SET last_used_at = ? "
                "WHERE id = ? AND revoked = 0",
                (_now_utc().isoformat(), row["id"]),
            )
            conn.commit()

            return cursor.rowcount == 1

    def list_keys(self) -> list[dict]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT id, name, created_at, last_used_at, "
                "revoked, expires_at, allowed_ips "
                "FROM api_keys ORDER BY id"
            ).fetchall()
        return [dict(row) for row in rows]

    def revoke(self, name: str) -> bool:
        with closing(self._connect()) as conn:
            cursor = conn.execute(
                "UPDATE api_keys SET revoked = 1 "
                "WHERE name = ? AND revoked = 0",
                (name,),
            )
            conn.commit()
            return cursor.rowcount > 0


_store: ApiKeyStore | None = None


def get_api_key_store() -> ApiKeyStore:
    global _store
    if _store is None:
        _store = ApiKeyStore()
    return _store