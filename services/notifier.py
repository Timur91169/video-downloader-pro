from __future__ import annotations

import logging
import time

from aiogram import Bot

log = logging.getLogger(__name__)


async def notify_owner(bot: Bot, owner_id: int, text: str) -> None:
    """Шлёт уведомление владельцу. Ошибки не роняют бота."""
    try:
        await bot.send_message(owner_id, text[:4000], parse_mode=None)
    except Exception as exc:  # noqa: BLE001
        log.debug("не удалось уведомить владельца %s: %s", owner_id, exc)


class TechNotifier:
    """Уведомления владельцу о технических проблемах с ограничением частоты."""

    def __init__(self, bot: Bot, owner_id: int, cooldown_seconds: float = 30.0) -> None:
        self.bot = bot
        self.owner_id = owner_id
        self.cooldown = cooldown_seconds
        self._last: dict[str, float] = {}

    async def notify(self, kind: str, text: str, *, now: float | None = None) -> bool:
        moment = time.monotonic() if now is None else now
        last = self._last.get(kind)
        if last is not None and moment - last < self.cooldown:
            return False
        self._last[kind] = moment
        await notify_owner(self.bot, self.owner_id, f"⚠️ {text}")
        return True


def new_user_text(
    *,
    user_id: int,
    username: str | None,
    first_name: str | None,
    created_at: str,
    total_users: int,
) -> str:
    username_text = f"@{username}" if username else "нет"
    name = first_name or "без имени"
    return (
        "🆕 <b>Новый пользователь</b>\n\n"
        f"🆔 ID: <code>{user_id}</code>\n"
        f"👤 Username: {username_text}\n"
        f"📝 Имя: {name}\n"
        f"📅 Регистрация: {created_at}\n"
        f"👥 Всего пользователей: {total_users}"
    )
