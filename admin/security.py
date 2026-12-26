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
from services.limits import AntiSpam
from services.permissions import AdminContext
from services.storage import cleanup_stale, directory_size
from utils.formatting import human_size

router = Router(name="admin_security")


class SecurityStates(StatesGroup):
    cooldown = State()


async def edit(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    with contextlib.suppress(TelegramAPIError):
        await callback.message.edit_text(text, reply_markup=markup, disable_web_page_preview=True)


async def security_view(repo: Repo, settings: Settings) -> tuple[str, InlineKeyboardMarkup]:
    maintenance = await repo.get_bool_setting("maintenance", False)
    downloads_on = await repo.get_bool_setting("downloads_enabled", True)
    cooldown = float(await repo.get_setting("cooldown_seconds") or settings.cooldown_seconds)
    temp_size = directory_size(settings.temp_dir)
    text = (
        "🛡 <b>Защита и режимы</b>\n\n"
        f"• Режим техобслуживания: {'✅ включён (бот отвечает заглушкой)' if maintenance else 'выключен'}\n"
        f"• Новые загрузки: {'✅ включены' if downloads_on else '⏸ выключены'}\n"
        f"• Кулдаун между ссылками: {cooldown:.0f} сек\n"
        f"• Частота действий: {settings.rate_limit_count} за {settings.rate_limit_window_seconds} сек\n"
        f"• Папка temp: {human_size(temp_size)} (лимит {settings.temp_max_mb} МБ, чистка старше {settings.stale_file_seconds} сек)\n\n"
        "<b>Что уже включено всегда:</b>\n"
        "• Проверка прав на сервере для каждой кнопки и команды\n"
        "• Защита от SSRF: только http/https, без локальных и приватных адресов, проверка редиректов\n"
        "• Проверка расширения и сигнатуры файла, блок исполняемых файлов\n"
        "• Лимит размера (Telegram — 50 МБ), таймауты, лимит параллельных задач\n"
        "• Журнал подозрительных действий и ошибок"
    )
    rows = [
        [(f"🛠 Техобслуживание: {'вкл' if maintenance else 'выкл'}", "adm:sec:maint", "success")],
        [(f"⏸ Загрузки: {'вкл' if downloads_on else 'выкл'}", "adm:sec:downloads", "success")],
        [(f"⏱ Кулдаун: {cooldown:.0f} сек", "adm:sec:cooldown", "success")],
        [("🧹 Очистить temp сейчас", "adm:sec:clean", "primary")],
        [("⬅️ В панель", "adm:home")],
    ]
    return text, simple_keyboard(rows)


@router.callback_query(F.data == "adm:security", AdminFilter())
async def cb_security(callback: CallbackQuery, admin: AdminContext, repo: Repo, settings: Settings) -> None:
    if not await require_cb(callback, admin, "security"):
        return
    await callback.answer()
    text, markup = await security_view(repo, settings)
    await edit(callback, text, markup)


@router.callback_query(F.data == "adm:sec:maint", AdminFilter())
async def cb_maint(callback: CallbackQuery, admin: AdminContext, repo: Repo, settings: Settings) -> None:
    if not await require_cb(callback, admin, "security"):
        return
    current = await repo.get_bool_setting("maintenance", False)
    await repo.set_setting("maintenance", not current)
    await repo.add_event(admin.user_id, "security", f"техобслуживание: {'выкл' if current else 'вкл'}")
    await callback.answer("Сохранено")
    text, markup = await security_view(repo, settings)
    await edit(callback, text, markup)


@router.callback_query(F.data == "adm:sec:downloads", AdminFilter())
async def cb_downloads_toggle(callback: CallbackQuery, admin: AdminContext, repo: Repo, settings: Settings) -> None:
    if not await require_cb(callback, admin, "security"):
        return
    current = await repo.get_bool_setting("downloads_enabled", True)
    await repo.set_setting("downloads_enabled", not current)
    await repo.add_event(admin.user_id, "security", f"загрузки: {'выкл' if current else 'вкл'}")
    await callback.answer("Сохранено")
    text, markup = await security_view(repo, settings)
    await edit(callback, text, markup)


@router.callback_query(F.data == "adm:sec:cooldown", AdminFilter())
async def cb_cooldown(callback: CallbackQuery, admin: AdminContext, repo: Repo, state: FSMContext) -> None:
    if not await require_cb(callback, admin, "security"):
        return
    await callback.answer()
    await state.set_state(SecurityStates.cooldown)
    await edit(
        callback,
        "⏱ Пришли кулдаун между ссылками в секундах (0–3600).\n0 — без кулдауна.\n\n"
        "Новое значение начнёт действовать после перезапуска или новый AntiSpam создаётся для проверки.",
        simple_keyboard([[("✖️ Отмена", "adm:security", "danger")]]),
    )


@router.message(SecurityStates.cooldown, AdminFilter())
async def on_cooldown(message: Message, admin: AdminContext, repo: Repo, settings: Settings, state: FSMContext, antispam: AntiSpam) -> None:
    if not admin.can("security"):
        await state.clear()
        return
    raw = (message.text or "").strip()
    try:
        value = int(raw)
    except ValueError:
        await message.answer("⚠️ Нужно целое число от 0 до 3600. Попробуй ещё раз или нажми «Отмена».")
        return
    if not 0 <= value <= 3600:
        await message.answer("⚠️ Нужно целое число от 0 до 3600. Попробуй ещё раз или нажми «Отмена».")
        return
    await repo.set_setting("cooldown_seconds", value)
    antispam.cooldown = float(value)
    await repo.add_event(admin.user_id, "security", f"кулдаун = {value} сек")
    await state.clear()
    await message.answer("✅ Кулдаун сохранён и применён.")
    text, markup = await security_view(repo, settings)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data == "adm:sec:clean", AdminFilter())
async def cb_clean(callback: CallbackQuery, admin: AdminContext, repo: Repo, settings: Settings) -> None:
    if not await require_cb(callback, admin, "security"):
        return
    await callback.answer("Чищу…")
    removed = cleanup_stale(settings.temp_dir, max_age_seconds=60)
    await repo.add_event(admin.user_id, "security", f"ручная чистка temp: удалено {removed}")
    text, markup = await security_view(repo, settings)
    await edit(callback, f"🧹 Удалено старых объектов: {removed}.\n\n" + text, markup)
