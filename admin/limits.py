from __future__ import annotations

import contextlib

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from admin.guard import AdminFilter, require_cb, simple_keyboard
from config import Settings
from database.repo import Repo
from downloader import Downloader
from services.limits import TELEGRAM_CLOUD_LIMIT_MB, effective_max_size_mb
from services.permissions import AdminContext

router = Router(name="admin_limits")


class LimitStates(StatesGroup):
    value = State()


# ключ кнопки: (название настройки, подпись, минимум, максимум, подсказка)
LIMITS: dict[str, tuple[str, str, int, int, str]] = {
    "daily": ("daily_limit", "📊 Дневной лимит загрузок (0 — без лимита)", 0, 1000, "целое число от 0 до 1000"),
    "size": ("max_file_size_mb", f"💾 Максимальный размер файла, МБ (1–{TELEGRAM_CLOUD_LIMIT_MB})", 1, TELEGRAM_CLOUD_LIMIT_MB, "целое число от 1 до 50"),
    "tasks_user": ("max_tasks_per_user", "👤 Параллельных задач на пользователя (1–10)", 1, 10, "целое число от 1 до 10"),
    "global": ("max_global_tasks", "🌐 Параллельных задач всего (1–50)", 1, 50, "целое число от 1 до 50"),
    "timeout": ("download_timeout_seconds", "⏱ Таймаут загрузки, секунд (30–3600)", 30, 3600, "целое число от 30 до 3600"),
}


async def edit(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    with contextlib.suppress(TelegramAPIError):
        await callback.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)


async def limits_view(repo: Repo, settings: Settings) -> tuple[str, InlineKeyboardMarkup]:
    daily = await repo.get_int_setting("daily_limit", settings.daily_limit)
    size_mb = effective_max_size_mb(await repo.get_int_setting("max_file_size_mb", settings.max_file_size_mb))
    per_user = await repo.get_int_setting("max_tasks_per_user", settings.max_tasks_per_user)
    global_tasks = await repo.get_int_setting("max_global_tasks", settings.max_global_tasks)
    timeout = await repo.get_int_setting("download_timeout_seconds", settings.download_timeout_seconds)
    text = (
        "⚙️ <b>Лимиты</b>\n\n"
        f"• Дневной лимит: {daily if daily > 0 else 'без лимита'}\n"
        f"• Максимальный размер файла: {size_mb} МБ\n"
        f"• Задач на пользователя: {per_user}\n"
        f"• Задач всего: {global_tasks}\n"
        f"• Таймаут загрузки: {timeout} сек\n\n"
        "ℹ️ Telegram Bot API принимает файлы до 50 МБ, поэтому размер можно только уменьшить.\n"
        "Новые лимиты применяются сразу, без перезапуска."
    )
    rows = [
        [(f"📊 Дневной лимит: {daily if daily > 0 else 'нет'}", "adm:lim:daily", "success")],
        [(f"💾 Размер файла: {size_mb} МБ", "adm:lim:size", "success")],
        [(f"👤 Задач на пользователя: {per_user}", "adm:lim:tasks_user", "success")],
        [(f"🌐 Задач всего: {global_tasks}", "adm:lim:global", "success")],
        [(f"⏱ Таймаут: {timeout} сек", "adm:lim:timeout", "success")],
        [("⬅️ В панель", "adm:home")],
    ]
    return text, simple_keyboard(rows)


@router.callback_query(F.data == "adm:limits", AdminFilter())
async def cb_limits(callback: CallbackQuery, admin: AdminContext, repo: Repo, settings: Settings) -> None:
    if not await require_cb(callback, admin, "limits"):
        return
    await callback.answer()
    text, markup = await limits_view(repo, settings)
    await edit(callback, text, markup)


@router.callback_query(F.data.startswith("adm:lim:"), AdminFilter())
async def cb_limit_edit(callback: CallbackQuery, admin: AdminContext, repo: Repo, settings: Settings, state: FSMContext) -> None:
    if not await require_cb(callback, admin, "limits"):
        return
    key = (callback.data or "").split(":")[2]
    if key not in LIMITS:
        await callback.answer()
        return
    await callback.answer()
    await state.set_state(LimitStates.value)
    await state.update_data(limit_key=key)
    _name, label, low, high, hint = LIMITS[key]
    await edit(
        callback,
        f"✏️ {label}\n\nПришли новое значение: {hint}.",
        simple_keyboard([[("✖️ Отмена", "adm:limits", "danger")]]),
    )


@router.message(LimitStates.value, AdminFilter())
async def on_limit_value(message: Message, admin: AdminContext, repo: Repo, settings: Settings, state: FSMContext, downloader: Downloader) -> None:
    if not admin.can("limits"):
        await state.clear()
        return
    data = await state.get_data()
    key = data.get("limit_key")
    if key not in LIMITS:
        await state.clear()
        return
    raw = (message.text or "").strip()
    _name, _label, low, high, hint = LIMITS[key]
    try:
        value = int(raw)
    except ValueError:
        await message.answer(f"⚠️ Нужно число: {hint}. Попробуй ещё раз или нажми «Отмена».")
        return
    if not low <= value <= high:
        await message.answer(f"⚠️ Нужно {hint}. Попробуй ещё раз или нажми «Отмена».")
        return
    setting_key = LIMITS[key][0]
    await repo.set_setting(setting_key, value)
    await repo.add_event(admin.user_id, "limits", f"{setting_key} = {value}")
    if key == "tasks_user":
        downloader.apply_limits(per_user_limit=value)
    elif key == "global":
        downloader.apply_limits(global_limit=value)
    elif key == "timeout":
        downloader.apply_limits(download_timeout=value)
    await state.clear()
    await message.answer("✅ Лимит сохранён и применён.")
    text, markup = await limits_view(repo, settings)
    await message.answer(text, reply_markup=markup)
