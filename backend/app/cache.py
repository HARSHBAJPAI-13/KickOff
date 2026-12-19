"""Tiny in-memory TTL cache with request sharing and stale fallback."""
import asyncio
import time
from typing import Any, Awaitable, Callable


class TTLCache:
    def __init__(self) -> None:
        self._store: dict[str, tuple[float, Any]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def get(self, key: str, allow_stale: bool = False) -> Any | None:
        item = self._store.get(key)
        if not item:
            return None
        expires_at, value = item
        if expires_at < time.time() and not allow_stale:
            return None
        return value

    def set(self, key: str, value: Any, ttl: int) -> None:
        self._store[key] = (time.time() + ttl, value)

    async def get_or_fetch(
        self, key: str, ttl: int, fetcher: Callable[[], Awaitable[Any]]
    ) -> Any:
        cached = self.get(key)
        if cached is not None:
            return cached

        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            cached = self.get(key)
            if cached is not None:
                return cached
            try:
                value = await fetcher()
            except Exception:
                stale = self.get(key, allow_stale=True)
                if stale is not None:
                    return stale
                raise
            self.set(key, value, ttl)
            return value

    def clear(self) -> None:
        self._store.clear()


cache = TTLCache()