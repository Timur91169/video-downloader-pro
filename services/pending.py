from __future__ import annotations

import secrets
import time
from dataclasses import dataclass

from services.ytdlp import MediaInfo


@dataclass
class PendingItem:
    token: str
    user_id: int
    chat_id: int
    url: str
    info: MediaInfo
    created_at: float


class PendingStore:
    """Короткие токены для кнопок под карточкой видео (callback_data <= 64 байт)."""

    def __init__(self, ttl_seconds: float = 3600.0, max_items: int = 500) -> None:
        self.ttl = ttl_seconds
        self.max_items = max_items
        self._items: dict[str, PendingItem] = {}

    def add(self, *, user_id: int, chat_id: int, url: str, info: MediaInfo) -> PendingItem:
        self._prune()
        token = secrets.token_urlsafe(6)
        while token in self._items:
            token = secrets.token_urlsafe(6)
        item = PendingItem(
            token=token,
            user_id=user_id,
            chat_id=chat_id,
            url=url,
            info=info,
            created_at=time.monotonic(),
        )
        self._items[token] = item
        return item

    def get(self, token: str) -> PendingItem | None:
        self._prune()
        return self._items.get(token)

    def pop(self, token: str) -> PendingItem | None:
        self._prune()
        return self._items.pop(token, None)

    def _prune(self) -> None:
        now = time.monotonic()
        expired = [token for token, item in self._items.items() if now - item.created_at > self.ttl]
        for token in expired:
            self._items.pop(token, None)
        while len(self._items) > self.max_items:
            oldest = min(self._items, key=lambda token: self._items[token].created_at)
            self._items.pop(oldest, None)
