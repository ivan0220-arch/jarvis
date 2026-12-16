import pytest
from fastapi.testclient import TestClient

from jarvis.gateway.api.rate_limit import RateLimiter


def test_limiter_allows_under_limit():
    rl = RateLimiter(max_attempts=3, window_seconds=60, block_seconds=60)
    for _ in range(3):
        allowed, _ = rl.check("ip")
        assert allowed is True
        rl.record_failure("ip")
    allowed, retry = rl.check("ip")
    assert allowed is False
    assert retry > 0


def test_limiter_reset_on_success():
    rl = RateLimiter(max_attempts=2, window_seconds=60, block_seconds=60)
    rl.record_failure("ip")
    rl.record_failure("ip")
    allowed, _ = rl.check("ip")
    assert allowed is False
    rl.record_success("ip")
    allowed, _ = rl.check("ip")
    assert allowed is True


def test_limiter_block_expires(monkeypatch):
    import jarvis.gateway.api.rate_limit as rl_mod
    fake = [0.0]
    monkeypatch.setattr(rl_mod.time, "monotonic", lambda: fake[0])

    rl = RateLimiter(max_attempts=1, window_seconds=60, block_seconds=10)
    rl.record_failure("ip")
    allowed, _ = rl.check("ip")
    assert allowed is False

    fake[0] = 15.0
    allowed, _ = rl.check("ip")
    assert allowed is True


@pytest.fixture
def client_auth(monkeypatch):
    monkeypatch.setenv("JARVIS_PASSWORD", "test_pwd")
    from jarvis.gateway.api.server import app, login_limiter
    login_limiter.reset()
    with TestClient(app) as c:
        yield c


def test_login_rate_limited(client_auth):
    for _ in range(5):
        r = client_auth.post("/api/auth/login", json={"password": "wrong"})
        assert r.status_code == 401
    r = client_auth.post("/api/auth/login", json={"password": "wrong"})
    assert r.status_code == 429
    assert "Retry-After" in r.headers


def test_login_success_resets_counter(client_auth):
    for _ in range(4):
        client_auth.post("/api/auth/login", json={"password": "wrong"})

    r = client_auth.post("/api/auth/login", json={"password": "test_pwd"})
    assert r.status_code == 200

    for _ in range(5):
        r = client_auth.post("/api/auth/login", json={"password": "wrong"})
        assert r.status_code == 401
    r = client_auth.post("/api/auth/login", json={"password": "wrong"})
    assert r.status_code == 429