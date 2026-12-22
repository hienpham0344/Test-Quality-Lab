"""Bounded provider cooldown shared between workers, with a process-local fallback."""

import hashlib
import math
import time
import uuid
from threading import Lock
from typing import cast

from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

_lock = Lock()
_expiries: dict[str, float] = {}


class ProviderCooldown:
    def __init__(self, url: str) -> None:
        self.redis = None
        if url:
            try:
                self.redis = Redis.from_url(
                    url, socket_connect_timeout=0.2, socket_timeout=0.2, retry=Retry(NoBackoff(), 0)
                )
            except (ValueError, RedisError, OSError):
                pass

    @staticmethod
    def key(credential_id: uuid.UUID, provider: str, model: str) -> str:
        digest = hashlib.sha256(f"{credential_id}:{provider}:{model}".encode()).hexdigest()
        return f"tql:generation:cooldown:{digest}"

    def remaining(self, key: str) -> float:
        with _lock:
            local = max(0.0, _expiries.get(key, 0) - time.monotonic())
            if not local:
                _expiries.pop(key, None)
        if local:
            return local
        if self.redis is not None:
            try:
                return max(0.0, cast(int, self.redis.pttl(key)) / 1000)
            except (RedisError, OSError, ValueError):
                pass
        return 0.0

    def pause(self, key: str, retry_after: float | None) -> int:
        """Return a retry floor covering both local and shared cooldowns."""
        seconds = 60 if retry_after is None else math.ceil(min(86400, max(1, retry_after)))
        now = time.monotonic()
        with _lock:
            for old in [k for k, end in _expiries.items() if end <= now]:
                del _expiries[old]
            _expiries[key] = max(_expiries.get(key, 0), now + seconds)
            seconds = math.ceil(_expiries[key] - now)
        if self.redis is not None:
            try:
                # Extend an existing pause, never shorten a concurrently observed one.
                ttl_ms = self.redis.eval(
                    "if redis.call('pttl',KEYS[1]) < tonumber(ARGV[1])*1000 then "
                    "redis.call('set',KEYS[1],'1','EX',ARGV[1]) end "
                    "return redis.call('pttl',KEYS[1])",
                    1,
                    key,
                    str(seconds),
                )
                seconds = max(seconds, math.ceil(cast(int, ttl_ms) / 1000))
            except (RedisError, OSError, ValueError):
                pass
        return seconds
