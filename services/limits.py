from __future__ import annotations

import time
from collections import deque
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MB = 1024 * 1024
TELEGRAM_CLOUD_LIMIT_MB = 50


def effective_max_size_mb(configured_mb: int) -> int:
    """Лимит Telegram Bot API — 50 МБ. Больше поставить нельзя."""
    return max(1, min(int(configured_mb), TELEGRAM_CLOUD_LIMIT_MB))


def effective_max_size_bytes(configured_mb: int) -> int:
    return effective_max_size_mb(configured_mb) * MB


def is_admin(user_id: int, admin_ids: Iterable[int]) -> bool:
    return user_id in admin_ids


def can_download(used: int, daily_limit: int, *, is_admin: bool = False) -> bool:
    """Админы не тратят лимит. daily_limit <= 0 значит «без лимита»."""
    if is_admin or daily_limit <= 0:
        return True
    return used < daily_limit


def daily_remaining(used: int, daily_limit: int) -> int | None:
    """Сколько загрузок осталось. None — лимита нет."""
    if daily_limit <= 0:
        return None
    return max(daily_limit - used, 0)


def get_tz(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("Europe/Moscow")


def day_bounds_iso(now: datetime | None = None, tz_name: str = "Europe/Moscow") -> tuple[str, str]:
    """Начало и конец текущего дня в часовом поясе tz_name, в UTC ISO для базы."""
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    tz = get_tz(tz_name)
    local = moment.astimezone(tz)
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    return (
        start.astimezone(timezone.utc).isoformat(timespec="seconds"),
        end.astimezone(timezone.utc).isoformat(timespec="seconds"),
    )


def format_local_time(iso_text: str | None, tz_name: str = "Europe/Moscow") -> str:
    if not iso_text:
        return ""
    try:
        moment = datetime.fromisoformat(iso_text)
    except ValueError:
        return iso_text
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(get_tz(tz_name)).strftime("%d.%m %H:%M")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class AntiSpam:
    """Кулдаун на пользователя: одна ссылка раз в cooldown секунд."""

    def __init__(self, cooldown_seconds: float) -> None:
        self.cooldown = cooldown_seconds
        self._last: dict[int, float] = {}

    def check(self, user_id: int, now: float | None = None) -> bool:
        """True — можно продолжать, False — пользователь слишком быстрый."""
        if self.cooldown <= 0:
            return True
        moment = time.monotonic() if now is None else now
        last = self._last.get(user_id)
        if last is not None and moment - last < self.cooldown:
            return False
        self._last[user_id] = moment
        if len(self._last) > 10_000:
            threshold = moment - 3600
            self._last = {uid: ts for uid, ts in self._last.items() if ts >= threshold}
        return True


class RateLimiter:
    """Скользящее окно: не больше limit действий за window секунд."""

    def __init__(self, limit: int, window_seconds: float) -> None:
        self.limit = max(1, limit)
        self.window = max(1.0, window_seconds)
        self._hits: dict[int, deque[float]] = {}

    def allow(self, key: int, now: float | None = None) -> bool:
        moment = time.monotonic() if now is None else now
        bucket = self._hits.setdefault(key, deque())
        cutoff = moment - self.window
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= self.limit:
            return False
        bucket.append(moment)
        if len(self._hits) > 20_000:
            self._hits = {k: v for k, v in self._hits.items() if v and v[-1] > cutoff}
        return True
