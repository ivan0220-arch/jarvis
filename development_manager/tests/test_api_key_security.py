from datetime import datetime, timezone

from jarvis.gateway.api.api_keys import ApiKeyStore


def test_revoked_key_is_rejected(tmp_path):
    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    raw = store.create("revoked")

    assert store.verify(raw) is True
    assert store.revoke("revoked") is True
    assert store.verify(raw) is False


def test_repeated_revoke_is_idempotent(tmp_path):
    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    store.create("revoke-once")

    assert store.revoke("revoke-once") is True
    assert store.revoke("revoke-once") is False
    assert store.revoke("unknown") is False


def test_revoke_during_verification(tmp_path, monkeypatch):
    from jarvis.gateway.api import api_keys

    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    raw = store.create("race")

    def revoke_before_update():
        assert store.revoke("race") is True
        return datetime.now(timezone.utc)

    monkeypatch.setattr(
        api_keys,
        "_now_utc",
        revoke_before_update,
    )

    assert store.verify(raw) is False

    record = store.list_keys()[0]

    assert record["revoked"] == 1
    assert record["last_used_at"] is None


def test_schema_migration_is_transactional(tmp_path, monkeypatch):
    import sqlite3

    class CheckedConnection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if sql.strip().upper().startswith("PRAGMA TABLE_INFO"):
                assert self.in_transaction

            return super().execute(sql, parameters)

    def checked_connect(self):
        conn = sqlite3.connect(
            self.db_path,
            factory=CheckedConnection,
        )
        conn.row_factory = sqlite3.Row
        return conn

    monkeypatch.setattr(ApiKeyStore, "_connect", checked_connect)

    store = ApiKeyStore(tmp_path / "keys.sqlite3")

    assert store.list_keys() == []


def test_concurrent_store_initialization(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = tmp_path / "keys.sqlite3"
    barrier = Barrier(8)

    def worker(index):
        barrier.wait(timeout=10)

        store = ApiKeyStore(path)
        raw = store.create(f"key-{index}")

        return store.verify(raw)

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(worker, range(8)))

    assert all(results)
    assert len(ApiKeyStore(path).list_keys()) == 8


def test_concurrent_legacy_migration(tmp_path):
    import sqlite3
    from contextlib import closing
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = tmp_path / "legacy.sqlite3"

    with closing(sqlite3.connect(path)) as conn:
        conn.execute("""
            CREATE TABLE api_keys (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                key_hash TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                last_used_at TEXT,
                revoked INTEGER NOT NULL DEFAULT 0
            )
        """)
        conn.commit()

    barrier = Barrier(8)

    def worker(_):
        barrier.wait(timeout=10)
        return ApiKeyStore(path).list_keys()

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(worker, range(8)))

    assert results == [[] for _ in range(8)]
