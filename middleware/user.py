"""Middleware доступа: пользователь, бан, техработы, рейт-лимит, подписка."""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from config import Settings
from database.repo import Repo
from services.limits import AntiSpam, RateLimiter, is_admin
from services.notifier import new_user_text, notify_owner
from services.permissions import AdminContext, resolve_admin
from services.subscription import missing_channels
from utils import i18n
from utils.links import extract_urls

log = logging.getLogger(__name__)

# Что можно делать без подписки: меню, настройки, помощь, сама проверка подписки.
FREE_COMMANDS = ("start", "help", "about", "support", "menu", "admin", "stats")
DOWNLOAD_CALLBACK_PREFIXES = ("q:", "qa:", "pl:", "dlr:")


def _command_of(message: Message) -> str | None:
    text = message.text or ""
    if not text.startswith("/"):
        return None
    return text[1:].split(" ", 1)[0].split("@", 1)[0].lower()


class UserAccessMiddleware(BaseMiddleware):
    def __init__(self, settings: Settings, antispam: AntiSpam, limiter: RateLimiter) -> None:
        self.settings = settings
        self.antispam = antispam
        self.limiter = limiter

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user is None or user.is_bot:
            return None
        repo: Repo = data["repo"]
        bot = data["bot"]
        settings: Settings = data["settings"]

        is_new = await repo.upsert_user(
            user_id=user.id,
            username=user.username,
            first_name=user.first_name,
            language_code=user.language_code,
        )
        lang = "ru"
        prefs = None
        with contextlib.suppress(Exception):
            prefs = await repo.get_prefs(user.id)
            lang = prefs.language
        data["lang"] = lang
        data["prefs"] = prefs

        if is_new and await repo.get_bool_setting("notify_new_users", True):
            total = await repo.count_users()
            created_at = await _created_at(repo, user.id)
            custom = (await repo.get_setting("new_user_notify_text") or "").strip()
            if custom:
                try:
                    text = custom.format(
                        user_id=user.id,
                        username=user.username or "",
                        first_name=user.first_name or "",
                        created_at=created_at,
                        total_users=total,
                    )
                except Exception:  # noqa: BLE001
                    text = new_user_text(
                        user_id=user.id,
                        username=user.username,
                        first_name=user.first_name,
                        created_at=created_at,
                        total_users=total,
                    )
            else:
                text = new_user_text(
                    user_id=user.id,
                    username=user.username,
                    first_name=user.first_name,
                    created_at=created_at,
                    total_users=total,
                )
            # username/имя могут содержать HTML-символы — шлём без разметки
            plain = text.replace("<b>", "").replace("</b>", "").replace("<code>", "").replace("</code>", "")
            await notify_owner(bot, settings.owner_id, plain)

        admin_ctx: AdminContext | None = await resolve_admin(repo, settings.owner_id, user.id)
        data["admin"] = admin_ctx
        admin_ids = set(settings.admin_ids) | {settings.owner_id}
        is_admin_user = is_admin(user.id, admin_ids) or admin_ctx is not None

        if await repo.is_banned(user.id):
            await _deny(event, i18n.t(lang, "banned"))
            return None

        in_maintenance = await repo.get_bool_setting("maintenance", False)
        if in_maintenance and not is_admin_user:
            await _deny(event, i18n.t(lang, "maintenance"))
            return None

        if not is_admin_user and not await self._rate_ok(event, user.id, lang):
            return None

        if not is_admin_user and await repo.get_bool_setting("subscription_enabled", False):
            needs_check = False
            if isinstance(event, Message):
                needs_check = bool(extract_urls(event.text)) and _command_of(event) is None
            elif isinstance(event, CallbackQuery):
                needs_check = (event.data or "").startswith(DOWNLOAD_CALLBACK_PREFIXES)
            if needs_check:
                channels = await repo.list_channels()
                if channels:
                    missing = await missing_channels(bot, user.id, channels)
                    if missing:
                        await _deny_subscription(event, repo, lang, missing)
                        return None

        return await handler(event, data)

    async def _rate_ok(self, event: TelegramObject, user_id: int, lang: str) -> bool:
        if isinstance(event, Message):
            command = _command_of(event)
            if extract_urls(event.text):
                if not self.antispam.check(user_id) or not self.limiter.allow(user_id):
                    await event.answer(i18n.t(lang, "too_fast"))
                    return False
            elif command is not None and command not in FREE_COMMANDS and not self.limiter.allow(user_id):
                await event.answer(i18n.t(lang, "too_fast"))
                return False
        elif isinstance(event, CallbackQuery) and not self.limiter.allow(user_id):
            await event.answer(i18n.t(lang, "too_fast"), show_alert=True)
            return False
        return True


async def _created_at(repo: Repo, user_id: int) -> str:
    user = await repo.get_user(user_id)
    return str(user.get("created_at")) if user else ""


async def _deny(event: TelegramObject, text: str) -> None:
    if isinstance(event, Message):
        with contextlib.suppress(Exception):
            await event.answer(text)
    elif isinstance(event, CallbackQuery):
        with contextlib.suppress(Exception):
            await event.answer(text, show_alert=True)


async def _deny_subscription(event: TelegramObject, repo: Repo, lang: str, missing: list[dict]) -> None:
    channels = await repo.list_channels()
    message = await repo.get_setting("subscription_text", "") or ""
    lines = []
    for ch in channels:
        chat_id = str(ch.get("chat_id") or "")
        title = ch.get("title") or chat_id
        if chat_id.startswith("@"):
            lines.append(f'• <a href="https://t.me/{chat_id.lstrip("@")}">{title}</a>')
        else:
            lines.append(f"• {title}")
    text = i18n.t(lang, "sub_required", channels="\n".join(lines), message=message)

    from keyboards.user import subscription_keyboard

    markup = subscription_keyboard(lang, missing if missing else channels)
    if isinstance(event, Message):
        with contextlib.suppress(Exception):
            await event.answer(text, reply_markup=markup, disable_web_page_preview=True)
    elif isinstance(event, CallbackQuery):
        with contextlib.suppress(Exception):
            await event.answer(i18n.t(lang, "sub_check_missing_cb"), show_alert=True)
        if isinstance(event.message, Message):
            with contextlib.suppress(Exception):
                await event.message.answer(text, reply_markup=markup, disable_web_page_preview=True)
