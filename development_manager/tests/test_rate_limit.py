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

def test_limiter_ip_isolation():
    rl = RateLimiter(max_attempts=1)

    rl.record_failure("ip-1")

    assert rl.check("ip-1")[0] is False
    assert rl.check("ip-2") == (True, 0)


def test_limiter_window_boundary(monkeypatch):
    import jarvis.gateway.api.rate_limit as rl_mod

    fake = [0.0]
    monkeypatch.setattr(rl_mod.time, "monotonic", lambda: fake[0])

    rl = RateLimiter(max_attempts=1, window_seconds=60)

    rl.record_failure("ip")

    fake[0] = 60.0

    assert rl.check("ip") == (True, 0)


def test_limiter_retry_after_exact(monkeypatch):
    import jarvis.gateway.api.rate_limit as rl_mod

    monkeypatch.setattr(rl_mod.time, "monotonic", lambda: 0.0)

    rl = RateLimiter(max_attempts=1, block_seconds=10)

    rl.record_failure("ip")

    assert rl.check("ip") == (False, 10)
    assert rl.check("ip") == (False, 10)


def test_limiter_check_does_not_allocate():
    rl = RateLimiter()

    for i in range(100):
        assert rl.check(f"ip-{i}") == (True, 0)

    assert len(rl._attempts) == 0


def test_limiter_removes_expired_entries(monkeypatch):
    import jarvis.gateway.api.rate_limit as rl_mod

    fake = [0.0]
    monkeypatch.setattr(rl_mod.time, "monotonic", lambda: fake[0])

    rl = RateLimiter(
        max_attempts=2,
        window_seconds=60,
        block_seconds=10,
    )

    rl.record_failure("stale")

    rl.record_failure("blocked")
    rl.record_failure("blocked")

    assert rl.check("blocked")[0] is False

    fake[0] = 65.0
    rl.record_failure("active")

    fake[0] = 70.0
    rl.check("fresh")

    assert "stale" not in rl._attempts
    assert "blocked" not in rl._blocked_until
    assert "active" in rl._attempts


def test_limiter_bounded_failure_history():
    rl = RateLimiter(max_attempts=3)

    for _ in range(1000):
        rl.record_failure("ip")

    assert len(rl._attempts["ip"]) <= 3
    assert rl.check("ip")[0] is False


def test_limiter_max_keys():
    rl = RateLimiter(max_attempts=2, max_keys=2)

    rl.record_failure("ip-1")
    rl.record_failure("ip-1")
    assert rl.check("ip-1")[0] is False

    rl.record_failure("ip-2")

    allowed, retry = rl.check("ip-3")
    assert allowed is False
    assert retry > 0

    rl.record_failure("ip-3")

    assert len(rl._attempts) + len(rl._blocked_until) <= 2
    assert rl.check("ip-1")[0] is False
    assert rl.check("ip-2")[0] is True


def test_limiter_capacity_recovers(monkeypatch):
    import jarvis.gateway.api.rate_limit as rl_mod

    fake = [0.0]
    monkeypatch.setattr(rl_mod.time, "monotonic", lambda: fake[0])

    rl = RateLimiter(max_keys=1, window_seconds=60)

    rl.record_failure("old")

    assert rl.check("new")[0] is False

    fake[0] = 60.0

    assert rl.check("new") == (True, 0)

    rl.record_failure("new")

    assert "old" not in rl._attempts
    assert "new" in rl._attempts


def test_limiter_does_not_store_blocked_failures():
    rl = RateLimiter(max_attempts=1)

    rl.record_failure("ip")
    assert rl.check("ip")[0] is False

    for _ in range(100):
        rl.record_failure("ip")

    assert "ip" not in rl._attempts


def test_limiter_invalid_capacity():
    with pytest.raises(ValueError):
        RateLimiter(max_keys=0)


def test_limiter_concurrent_capacity():
    from concurrent.futures import ThreadPoolExecutor

    rl = RateLimiter(max_keys=10)

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(
            rl.record_failure,
            [f"ip-{i}" for i in range(100)],
        ))

    assert len(rl._attempts) + len(rl._blocked_until) == 10


def test_limiter_atomic_concurrent_attempts():
    from concurrent.futures import ThreadPoolExecutor

    rl = RateLimiter(max_attempts=3)
    calls = []

    def verify():
        calls.append(True)
        return False

    def attempt(_):
        return rl.attempt("ip", verify)

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(attempt, range(50)))

    assert len(calls) == 3
    assert sum(allowed for allowed, _, _ in results) == 3
    assert all(not authenticated for _, _, authenticated in results)

    assert all(
        retry > 0
        for allowed, retry, _ in results
        if not allowed
    )


def test_limiter_atomic_success_resets():
    rl = RateLimiter(max_attempts=2)

    assert rl.attempt("ip", lambda: False) == (True, 0, False)
    assert rl.attempt("ip", lambda: True) == (True, 0, True)
    assert rl.attempt("ip", lambda: False) == (True, 0, False)
    assert rl.attempt("ip", lambda: False) == (True, 0, False)

    allowed, retry, authenticated = rl.attempt("ip", lambda: True)

    assert allowed is False
    assert retry > 0
    assert authenticated is False


def test_limiter_skips_unnecessary_cleanup():
    class CountingDict(dict):
        scans = 0

        def items(self):
            self.scans += 1
            return super().items()

    rl = RateLimiter(window_seconds=600)
    rl.record_failure("ip-1")

    tracked = CountingDict(rl._attempts)
    rl._attempts = tracked

    for _ in range(100):
        rl.check("probe")

    assert tracked.scans == 0


def test_limiter_caches_capacity_retry():
    class CountingDict(dict):
        scans = 0

        def values(self):
            self.scans += 1
            return super().values()

    rl = RateLimiter(max_keys=1, window_seconds=600)
    rl.record_failure("ip-1")

    tracked = CountingDict(rl._attempts)
    rl._attempts = tracked

    assert rl.check("probe")[0] is False

    tracked.scans = 0

    for _ in range(100):
        assert rl.check("probe")[0] is False

    assert tracked.scans == 0


def test_limiter_retry_cache_invalidation(monkeypatch):
    import jarvis.gateway.api.rate_limit as rl_mod

    fake = [0.0]
    monkeypatch.setattr(rl_mod.time, "monotonic", lambda: fake[0])

    rl = RateLimiter(
        max_keys=1,
        max_attempts=2,
        window_seconds=60,
    )

    rl.record_failure("old")
    assert rl.check("new") == (False, 60)

    fake[0] = 10.0
    rl.record_failure("old")
    assert rl.check("new") == (False, 60)

    fake[0] = 60.0
    assert rl.check("new") == (False, 10)

    fake[0] = 70.0
    assert rl.check("new") == (True, 0)


def test_limiter_consume_window(monkeypatch):
    import jarvis.gateway.api.rate_limit as rl_mod

    fake = [0.0]
    monkeypatch.setattr(rl_mod.time, "monotonic", lambda: fake[0])

    rl = RateLimiter(
        max_attempts=2,
        window_seconds=60,
        block_seconds=10,
    )

    assert rl.consume("user") == (True, 0)
    assert rl.consume("user") == (True, 0)
    assert rl.consume("user") == (False, 10)

    fake[0] = 10.0

    assert rl.consume("user") == (True, 0)


def test_limiter_consume_concurrent():
    from concurrent.futures import ThreadPoolExecutor

    rl = RateLimiter(max_attempts=3)

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(
            lambda _: rl.consume("user"),
            range(50),
        ))

    assert sum(allowed for allowed, _ in results) == 3
