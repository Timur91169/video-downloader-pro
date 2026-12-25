from __future__ import annotations

import time
from collections import OrderedDict
from typing import Generic, TypeVar

T = TypeVar("T")


class TTLCache(Generic[T]):
    """Простой кэш в памяти: ограничение по числу записей и времени жизни."""

    def __init__(self, ttl_seconds: float = 600.0, max_items: int = 200) -> None:
        self.ttl = ttl_seconds
        self.max_items = max_items
        self._data: OrderedDict[str, tuple[float, T]] = OrderedDict()

    def get(self, key: str, now: float | None = None) -> T | None:
        moment = time.monotonic() if now is None else now
        entry = self._data.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if expires_at <= moment:
            self._data.pop(key, None)
            return None
        self._data.move_to_end(key)
        return value

    def set(self, key: str, value: T, now: float | None = None) -> None:
        moment = time.monotonic() if now is None else now
        self._data[key] = (moment + self.ttl, value)
        self._data.move_to_end(key)
        while len(self._data) > self.max_items:
            self._data.popitem(last=False)

    def clear(self) -> None:
        self._data.clear()

    def __len__(self) -> int:
        return len(self._data)
