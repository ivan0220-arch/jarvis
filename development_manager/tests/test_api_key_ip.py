import pytest

from jarvis.gateway.api.api_keys import ApiKeyStore


def test_key_without_ips_works_from_anywhere(tmp_path):
    """#200: без allowed_ips ключ работает с любого IP."""
    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    raw = store.create("anywhere")

    assert store.verify(raw, client_ip="1.2.3.4") is True
    assert store.verify(raw, client_ip="127.0.0.1") is True
    assert store.verify(raw, client_ip=None) is True


def test_key_with_ips_allows_listed(tmp_path):
    """Ключ с allowed_ips работает с разрешённого IP."""
    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    raw = store.create("local", allowed_ips="127.0.0.1,192.168.1.5")

    assert store.verify(raw, client_ip="127.0.0.1") is True
    assert store.verify(raw, client_ip="192.168.1.5") is True


def test_key_with_ips_rejects_other(tmp_path):
    """Ключ с allowed_ips отклоняет чужие IP."""
    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    raw = store.create("local", allowed_ips="127.0.0.1")

    assert store.verify(raw, client_ip="1.2.3.4") is False
    assert store.verify(raw, client_ip="10.0.0.1") is False


def test_key_with_ips_rejects_unknown_ip(tmp_path):
    """Ключ с allowed_ips отклоняет запрос без client_ip."""
    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    raw = store.create("local", allowed_ips="127.0.0.1")

    assert store.verify(raw, client_ip=None) is False


def test_list_keys_shows_allowed_ips(tmp_path):
    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    store.create("a", allowed_ips="127.0.0.1")
    store.create("b")

    keys = {k["name"]: k for k in store.list_keys()}
    assert keys["a"]["allowed_ips"] == "127.0.0.1"
    assert keys["b"]["allowed_ips"] is None


def test_ips_normalized(tmp_path):
    """Пробелы и пустые элементы в allowed_ips нормализуются."""
    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    raw = store.create("multi", allowed_ips=" 127.0.0.1 , 192.168.1.5 , ")

    assert store.verify(raw, client_ip="127.0.0.1") is True
    assert store.verify(raw, client_ip="192.168.1.5") is True
    assert store.verify(raw, client_ip="1.2.3.4") is False