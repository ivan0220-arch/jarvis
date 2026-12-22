from __future__ import annotations

import math
import time
from collections import deque
from collections.abc import Callable
from threading import RLock


class RateLimiter:
    """In-memory rate limiter with bounded storage."""

    def __init__(
        self,
        max_attempts: int = 5,
        window_seconds: int = 60,
        block_seconds: int = 300,
        max_keys: int = 10_000,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if window_seconds < 1:
            raise ValueError("window_seconds must be >= 1")
        if block_seconds < 1:
            raise ValueError("block_seconds must be >= 1")
        if (
            isinstance(max_keys, bool)
            or not isinstance(max_keys, int)
            or max_keys < 1
        ):
            raise ValueError("max_keys must be a positive integer")

        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self.block_seconds = block_seconds
        self.max_keys = max_keys

        self._attempts: dict[str, deque[float]] = {}
        self._blocked_until: dict[str, float] = {}
        self._lock = RLock()

        self._next_cleanup_at = math.inf
        self._capacity_retry_at: float | None = None

    def _cleanup_expired(self, now: float) -> None:
        if now < self._next_cleanup_at:
            return

        next_cleanup = math.inf

        for key, deadline in list(self._blocked_until.items()):
            if now >= deadline:
                self._blocked_until.pop(key, None)
            else:
                next_cleanup = min(next_cleanup, deadline)

        for key, q in list(self._attempts.items()):
            while q and now - q[0] >= self.window_seconds:
                q.popleft()

            if not q:
                self._attempts.pop(key, None)
            else:
                next_cleanup = min(
                    next_cleanup,
                    q[0] + self.window_seconds,
                )

        self._next_cleanup_at = next_cleanup
        self._capacity_retry_at = None

    def _capacity_reached(self) -> bool:
        return (
            len(self._attempts) + len(self._blocked_until)
            >= self.max_keys
        )

    def _capacity_retry_after(self, now: float) -> int:
        if self._capacity_retry_at is None:
            deadlines = list(self._blocked_until.values())

            deadlines.extend(
                q[-1] + self.window_seconds
                for q in self._attempts.values()
                if q
            )

            self._capacity_retry_at = min(
                deadlines,
                default=now + 1,
            )

        return max(
            1,
            math.ceil(self._capacity_retry_at - now),
        )

    def check(self, key: str) -> tuple[bool, int]:
        with self._lock:
            now = time.monotonic()

            self._cleanup_expired(now)

            blocked_until = self._blocked_until.get(key)

            if blocked_until is not None and now < blocked_until:
                return False, math.ceil(blocked_until - now)

            q = self._attempts.get(key)

            if q is not None and len(q) >= self.max_attempts:
                deadline = now + self.block_seconds

                self._blocked_until[key] = deadline
                self._attempts.pop(key, None)

                self._next_cleanup_at = min(
                    self._next_cleanup_at,
                    deadline,
                )
                self._capacity_retry_at = None

                return False, self.block_seconds

            if q is None and self._capacity_reached():
                return False, self._capacity_retry_after(now)

            return True, 0

    def record_failure(self, key: str) -> None:
        with self._lock:
            now = time.monotonic()

            self._cleanup_expired(now)

            if key in self._blocked_until:
                return

            q = self._attempts.get(key)

            if q is None:
                if self._capacity_reached():
                    return

                q = deque(maxlen=self.max_attempts)
                self._attempts[key] = q

            q.append(now)

            self._next_cleanup_at = min(
                self._next_cleanup_at,
                now + self.window_seconds,
            )
            self._capacity_retry_at = None

    def attempt(
        self,
        key: str,
        verify: Callable[[], bool],
    ) -> tuple[bool, int, bool]:
        with self._lock:
            allowed, retry = self.check(key)

            if not allowed:
                return False, retry, False

            authenticated = bool(verify())

            if authenticated:
                self.record_success(key)
            else:
                self.record_failure(key)

            return True, 0, authenticated

    def consume(self, key: str) -> tuple[bool, int]:
        with self._lock:
            allowed, retry = self.check(key)

            if allowed:
                self.record_failure(key)

            return allowed, retry

    def record_success(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)
            self._blocked_until.pop(key, None)
            self._capacity_retry_at = None

    def reset(self) -> None:
        with self._lock:
            self._attempts.clear()
            self._blocked_until.clear()
            self._next_cleanup_at = math.inf
            self._capacity_retry_at = None
