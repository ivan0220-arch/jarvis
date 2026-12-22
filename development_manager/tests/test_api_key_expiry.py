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

def test_key_expires_at_exact_deadline(tmp_path, monkeypatch):
    from jarvis.gateway.api import api_keys

    fake = [datetime(2026, 12, 22, tzinfo=timezone.utc)]

    monkeypatch.setattr(
        api_keys,
        "_now_utc",
        lambda: fake[0],
    )

    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    raw = store.create("boundary", ttl_days=1)

    fake[0] += timedelta(days=1, microseconds=-1)

    assert store.verify(raw) is True

    fake[0] += timedelta(microseconds=1)

    assert store.verify(raw) is False


@pytest.mark.parametrize(
    "ttl_days",
    [True, 1.5, "1", 10**20],
)
def test_invalid_ttl_values(tmp_path, ttl_days):
    store = ApiKeyStore(tmp_path / "keys.sqlite3")

    with pytest.raises(ValueError):
        store.create("invalid-ttl", ttl_days=ttl_days)

    assert store.list_keys() == []
