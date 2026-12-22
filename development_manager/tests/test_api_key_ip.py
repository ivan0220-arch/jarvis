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

@pytest.mark.parametrize(
    "allowed_ips,expected",
    [
        ("127.0.0.1", True),
        ("192.168.1.5", False),
        (None, True),
    ],
)
def test_websocket_api_key_ip(
    tmp_path, monkeypatch, allowed_ips, expected
):
    from fastapi.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect
    from jarvis.gateway.api import server

    monkeypatch.setenv("JARVIS_AUTH_DISABLED", "0")

    store = ApiKeyStore(tmp_path / "ws_keys.sqlite3")
    raw = store.create("websocket-test", allowed_ips=allowed_ips)

    monkeypatch.setattr(server, "get_api_key_store", lambda: store)

    with TestClient(
        server.app,
        client=("127.0.0.1", 50000),
    ) as client:
        headers = {"X-API-Key": raw}

        if expected:
            with client.websocket_connect("/ws/events", headers=headers):
                pass
        else:
            with pytest.raises(WebSocketDisconnect) as exc:
                with client.websocket_connect("/ws/events", headers=headers):
                    pass

            assert exc.value.code == 1008


@pytest.mark.parametrize(
    "allowed_ips",
    [
        "",
        "   ",
        ",,,",
        "127.0.0.1,not-an-ip",
        "999.1.1.1",
    ],
)
def test_invalid_allowed_ips(tmp_path, allowed_ips):
    store = ApiKeyStore(tmp_path / "keys.sqlite3")

    with pytest.raises(ValueError):
        store.create("invalid-ips", allowed_ips=allowed_ips)

    assert store.list_keys() == []


def test_ipv6_normalization(tmp_path):
    store = ApiKeyStore(tmp_path / "keys.sqlite3")

    raw = store.create(
        "ipv6",
        allowed_ips="2001:0db8:0000:0000:0000:0000:0000:0001",
    )

    assert store.verify(raw, client_ip="2001:db8::1") is True
    assert store.verify(raw, client_ip="2001:db8::2") is False
    assert store.list_keys()[0]["allowed_ips"] == "2001:db8::1"


@pytest.mark.parametrize(
    "damaged_ips",
    ["", "127.0.0.1,invalid"],
)
def test_damaged_ip_restrictions_rejected(tmp_path, damaged_ips):
    from contextlib import closing

    store = ApiKeyStore(tmp_path / "keys.sqlite3")
    raw = store.create("damaged", allowed_ips="127.0.0.1")

    with closing(store._connect()) as conn:
        conn.execute(
            "UPDATE api_keys SET allowed_ips = ? WHERE name = ?",
            (damaged_ips, "damaged"),
        )
        conn.commit()

    assert store.verify(raw, client_ip="127.0.0.1") is False
