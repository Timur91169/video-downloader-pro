"""Обязательная подписка: разбор канала, проверка подписки и прав бота."""

from __future__ import annotations

import logging
import re

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

log = logging.getLogger(__name__)

MEMBER_STATUSES = {"member", "administrator", "creator"}


class ChannelError(Exception):
    """Канал нельзя добавить: понятная причина в тексте."""


def normalize_channel(raw: str) -> str:
    """Принимает @name, name, ссылку t.me/name, t.me/name/123 или -100… id."""
    value = (raw or "").strip()
    if not value:
        raise ChannelError("Пустое значение.")
    if value.startswith(("https://", "http://")):
        value = value.split("://", 1)[1]
    if value.lower().startswith(("t.me/", "telegram.me/")):
        value = value.split("/", 1)[1]
        value = value.split("/", 1)[0]
        value = "@" + value
    elif value.lower().startswith(("t.me", "telegram.me")):
        raise ChannelError("Пришли ссылку на канал или @username.")
    if value.startswith("@"):
        name = value[1:]
        if not re.fullmatch(r"[A-Za-z0-9_]{4,64}", name):
            raise ChannelError("Некорректное имя канала.")
        return "@" + name
    if re.fullmatch(r"-100\d{5,}", value) or re.fullmatch(r"-?\d{5,}", value):
        return value
    if re.fullmatch(r"[A-Za-z0-9_]{4,64}", value):
        return "@" + value
    raise ChannelError("Не понял канал. Пришли @username, ссылку t.me/… или ID вида -100…")


async def verify_channel(bot: Bot, raw: str) -> tuple[str, str]:
    """Проверяет, что бот видит канал и является в нём администратором.

    Возвращает (chat_id для хранения, название). Бросает ChannelError с понятным текстом.
    """
    chat_id = normalize_channel(raw)
    try:
        chat = await bot.get_chat(chat_id)
    except TelegramAPIError as exc:
        raise ChannelError(
            "Не получилось найти канал. Проверь ссылку и добавь бота в администраторы канала."
        ) from exc
    try:
        member = await bot.get_chat_member(chat.id, bot.id)
    except TelegramAPIError as exc:
        raise ChannelError("Бот не может проверить себя в канале. Добавь бота администратором.") from exc
    status = getattr(member, "status", None)
    status_value = getattr(status, "value", status)
    if status_value not in {"administrator", "creator"}:
        raise ChannelError(
            "Бот не администратор канала. Добавь бота в администраторы (можно без прав), потом повтори."
        )
    stored = str(chat.id) if chat.username is None else f"@{chat.username}"
    return stored, chat.title or stored


async def is_subscribed(bot: Bot, user_id: int, chat_id: str) -> bool:
    try:
        member = await bot.get_chat_member(chat_id, user_id)
    except TelegramAPIError as exc:
        log.warning("не удалось проверить подписку %s в %s: %s", user_id, chat_id, exc)
        return False
    status = getattr(member, "status", None)
    status_value = getattr(status, "value", status)
    if status_value in MEMBER_STATUSES:
        return True
    if status_value == "restricted":
        return bool(getattr(member, "is_member", False))
    return False


async def missing_channels(bot: Bot, user_id: int, channels: list[dict]) -> list[dict]:
    missing: list[dict] = []
    for channel in channels:
        if not await is_subscribed(bot, user_id, str(channel["chat_id"])):
            missing.append(channel)
    return missing


async def channel_link(chat_id: str, title: str | None) -> str:
    return f"https://t.me/{chat_id.lstrip('@')}" if chat_id.startswith("@") else (title or chat_id)
