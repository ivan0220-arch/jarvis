from datetime import datetime, timedelta, timezone

import pytest

from jarvis.gateway.api.api_keys import ApiKeyStore


def test_ttl_key_works_immediately(tmp_path):
    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    raw = store.create("short", ttl_days=1)
    assert store.verify(raw) is True


def test_ttl_key_expired(tmp_path):
    """#199: ключ с истёкшим сроком не проходит verify."""
    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    raw = store.create("expired", ttl_days=1)

    # Переписываем expires_at в прошлое
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    with store._connect() as conn:
        conn.execute(
            "UPDATE api_keys SET expires_at = ? WHERE name = ?",
            (past, "expired"),
        )
        conn.commit()

    assert store.verify(raw) is False


def test_ttl_none_is_unlimited(tmp_path):
    """ttl_days=None — ключ без срока действия."""
    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    raw = store.create("forever", ttl_days=None)
    assert store.verify(raw) is True

    keys = store.list_keys()
    assert keys[0]["expires_at"] is None


def test_list_keys_shows_expires_at(tmp_path):
    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    store.create("a", ttl_days=30)
    store.create("b", ttl_days=None)

    keys = {k["name"]: k for k in store.list_keys()}
    assert keys["a"]["expires_at"] is not None
    assert keys["b"]["expires_at"] is None


def test_ttl_zero_raises(tmp_path):
    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    with pytest.raises(ValueError):
        store.create("bad", ttl_days=0)