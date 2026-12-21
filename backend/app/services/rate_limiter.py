"""Atomic login rate limiting backed by Redis (with test-only in-memory fake)."""

from __future__ import annotations

import hashlib
import threading
import time
from typing import Protocol

import redis
from redis.exceptions import RedisError

from app.core.exceptions import ServiceUnavailableError, TooManyRequestsError

# Atomic increment with bounded window TTL (prevents race leaving key without expiry).
_INCR_WITH_TTL_LUA = """
local current = redis.call('INCR', KEYS[1])
if current == 1 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
elseif redis.call('TTL', KEYS[1]) < 0 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return current
"""


def _rate_limit_key(*, email: str, client_ip: str) -> str:
    normalized = f"{email.strip().lower()}|{client_ip.strip() or 'unknown'}"
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    return f"trustlayer:login_rl:{digest}"


class LoginRateLimiter(Protocol):
    """Protocol for login failed-attempt rate limiters."""

    def check_allowed(self, *, email: str, client_ip: str) -> None: ...

    def record_failure(self, *, email: str, client_ip: str) -> int: ...

    def reset(self, *, email: str, client_ip: str) -> None: ...


class RedisLoginRateLimiter:
    """Fail-closed atomic Redis-backed login rate limiter.

    Never stores raw emails or passwords in Redis keys and never silently falls
    back to an unprotected limiter if Redis is unavailable.
    """

    def __init__(
        self,
        *,
        redis_client: redis.Redis,  # type: ignore[type-arg]
        max_attempts: int,
        window_seconds: int,
    ) -> None:
        self._redis = redis_client
        self._max_attempts = max_attempts
        self._window_seconds = window_seconds
        self._incr_script = self._redis.register_script(_INCR_WITH_TTL_LUA)

    def check_allowed(self, *, email: str, client_ip: str) -> None:
        key = _rate_limit_key(email=email, client_ip=client_ip)
        try:
            raw = self._redis.get(key)
        except RedisError as exc:
            raise ServiceUnavailableError(
                "Authentication rate limiting is temporarily unavailable."
            ) from exc
        if raw is not None and int(raw) >= self._max_attempts:
            raise TooManyRequestsError(
                "Too many failed login attempts. Please try again later."
            )

    def record_failure(self, *, email: str, client_ip: str) -> int:
        key = _rate_limit_key(email=email, client_ip=client_ip)
        try:
            count = int(self._incr_script(keys=[key], args=[self._window_seconds]))
        except RedisError as exc:
            raise ServiceUnavailableError(
                "Authentication rate limiting is temporarily unavailable."
            ) from exc
        return count

    def reset(self, *, email: str, client_ip: str) -> None:
        key = _rate_limit_key(email=email, client_ip=client_ip)
        try:
            self._redis.delete(key)
        except RedisError as exc:
            raise ServiceUnavailableError(
                "Authentication rate limiting is temporarily unavailable."
            ) from exc


class InMemoryLoginRateLimiter:
    """Thread-safe in-memory rate limiter strictly for isolated unit/integration tests."""

    def __init__(self, *, max_attempts: int = 5, window_seconds: int = 900) -> None:
        self._max_attempts = max_attempts
        self._window_seconds = window_seconds
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[int, float]] = {}

    def _prune_and_get(self, key: str, now: float) -> tuple[int, float] | None:
        entry = self._buckets.get(key)
        if entry is None:
            return None
        count, expires_at = entry
        if now >= expires_at:
            self._buckets.pop(key, None)
            return None
        return count, expires_at

    def check_allowed(self, *, email: str, client_ip: str) -> None:
        key = _rate_limit_key(email=email, client_ip=client_ip)
        now = time.monotonic()
        with self._lock:
            entry = self._prune_and_get(key, now)
            if entry is not None and entry[0] >= self._max_attempts:
                raise TooManyRequestsError(
                    "Too many failed login attempts. Please try again later."
                )

    def record_failure(self, *, email: str, client_ip: str) -> int:
        key = _rate_limit_key(email=email, client_ip=client_ip)
        now = time.monotonic()
        with self._lock:
            entry = self._prune_and_get(key, now)
            if entry is None:
                count = 1
                expires_at = now + self._window_seconds
            else:
                count = entry[0] + 1
                expires_at = entry[1]
            self._buckets[key] = (count, expires_at)
            return count

    def reset(self, *, email: str, client_ip: str) -> None:
        key = _rate_limit_key(email=email, client_ip=client_ip)
        with self._lock:
            self._buckets.pop(key, None)
