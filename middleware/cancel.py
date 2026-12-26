"""Отмена ввода в любом состоянии: текст «Отмена», «cancel» или /cancel."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject

from keyboards.user import main_menu
from utils import i18n

CANCEL_WORDS = {"отмена", "cancel", "✖️ отмена", "✖️ cancel"}
# Кнопки «Отмена» в админке: после нажатия состояние ввода тоже нужно сбросить.
CANCEL_CALLBACKS = frozenset(
    {
        "adm:limits",
        "adm:security",
        "adm:sub",
        "adm:support",
        "adm:opts",
        "adm:admins",
        "adm:cookies",
        "adm:bc",
        "adm:bc:new",
    }
)
CANCEL_CALLBACK_PREFIXES = ("adm:users:",)


def is_cancel_text(text: str | None) -> bool:
    if not text:
        return False
    value = text.strip().lower()
    command = value.split(" ", 1)[0]
    if command == "/cancel" or command.startswith("/cancel@"):
        return True
    return value in CANCEL_WORDS


def is_cancel_callback(data: str | None) -> bool:
    if not data:
        return False
    return data in CANCEL_CALLBACKS or data.startswith(CANCEL_CALLBACK_PREFIXES)


class InputCancelMiddleware(BaseMiddleware):
    """Перехватывает отмену до обработчиков форм и сбрасывает состояние."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        state = data.get("state")
        if state is None:
            return await handler(event, data)
        text = getattr(event, "text", None)
        if is_cancel_text(text):
            await state.clear()
            lang = data.get("lang") or "ru"
            await event.answer("✖️ Действие отменено. Возвращаю в главное меню.")
            await event.answer(i18n.t(lang, "menu_title"), reply_markup=main_menu(lang))
            return None
        if is_cancel_callback(getattr(event, "data", None)):
            await state.clear()
        return await handler(event, data)
