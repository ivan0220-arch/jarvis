from __future__ import annotations

import time
from collections import defaultdict, deque
from threading import Lock


class RateLimiter:
    """In-memory rate limiter: N попыток за window_seconds, затем блок на block_seconds."""

    def __init__(
        self,
        max_attempts: int = 5,
        window_seconds: int = 60,
        block_seconds: int = 300,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if window_seconds < 1:
            raise ValueError("window_seconds must be >= 1")
        if block_seconds < 1:
            raise ValueError("block_seconds must be >= 1")

        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self.block_seconds = block_seconds

        self._attempts: dict[str, deque[float]] = defaultdict(deque)
        self._blocked_until: dict[str, float] = {}
        self._lock = Lock()

    def check(self, key: str) -> tuple[bool, int]:
        """Возвращает (allowed, retry_after_seconds)."""
        now = time.monotonic()
        with self._lock:
            blocked_until = self._blocked_until.get(key)
            if blocked_until and now < blocked_until:
                return False, int(blocked_until - now) + 1

            q = self._attempts[key]
            while q and now - q[0] > self.window_seconds:
                q.popleft()

            if len(q) >= self.max_attempts:
                self._blocked_until[key] = now + self.block_seconds
                q.clear()
                return False, self.block_seconds

            return True, 0

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._attempts[key].append(now)

    def record_success(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)
            self._blocked_until.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._attempts.clear()
            self._blocked_until.clear()