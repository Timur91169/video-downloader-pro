from __future__ import annotations

import contextlib
import logging

from aiogram import Router
from aiogram.types import ErrorEvent

from database.repo import Repo
from services.notifier import TechNotifier
from utils import i18n

log = logging.getLogger(__name__)


def create_errors_router() -> Router:
    router = Router(name="errors")

    @router.errors()
    async def on_error(event: ErrorEvent, repo: Repo, notifier: TechNotifier) -> bool:
        exc = event.exception
        update = event.update
        user_id: int | None = None
        message = update.message
        callback = update.callback_query
        if message is not None and message.from_user is not None:
            user_id = message.from_user.id
        elif callback is not None and callback.from_user is not None:
            user_id = callback.from_user.id

        log.exception("необработанная ошибка: %s", exc)
        with contextlib.suppress(Exception):
            await repo.add_error(user_id, None, f"{type(exc).__name__}: {exc}")
        with contextlib.suppress(Exception):
            await repo.add_event(user_id, "error", f"{type(exc).__name__}: {exc}")
        with contextlib.suppress(Exception):
            await notifier.notify("exception", f"Ошибка бота: {type(exc).__name__}: {str(exc)[:300]}")

        text = i18n.t("ru", "generic_error")
        if message is not None:
            with contextlib.suppress(Exception):
                await message.answer(text)
        elif callback is not None:
            with contextlib.suppress(Exception):
                await callback.answer(text, show_alert=True)
        return True

    return router
